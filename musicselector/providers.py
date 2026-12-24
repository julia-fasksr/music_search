"""Пакет Providers."""
import os
import re
import sqlite3
from collections import deque
from contextlib import closing
from datetime import datetime

from .abstract import Event, IAiProvider, ICatalogProvider, IMessageController
from .dictionary import GENRES, LABELS, LANGUAGES, MOODS
from .model import Artist, Recommendation, Request, RequestTag, Tag, Track, TrackTag


class ConfigurationProvider:
    def __init__(self, **overrides):
        self.configurations = {
            "database": os.environ.get("DATABASE", "selector.db"),
            "adminPassword": os.environ.get("ADMIN_PASSWORD", "admin"),
            "secretKey": os.environ.get("SECRET_KEY", ""),
            "tracksCount": "5",
        }
        self.configurations.update({k: v for k, v in overrides.items() if v})


def _normalize(text):
    return text.lower().replace("ё", "е")


class LlmProvider(IAiProvider):
    """Разбор запроса.

    В MVP языковая модель не подключена: характеристики выделяются по словарям.
    baseUrl, token и model заданы в проектной модели и пока не используются.
    """

    def __init__(self, knownTags, baseUrl="", token="", model=""):
        self._baseUrl, self._token, self._model = baseUrl, token, model
        self._knownTags = knownTags

    def ExtractTags(self, text):
        low = _normalize(text)
        found = []
        for stem in MOODS:
            match = re.search(rf"\b{stem}", low)
            if match and not re.search(r"\b(не|без)\s+(\w+\s+)?$", low[: match.start()]):
                found.append(("настроение", LABELS[stem]))
        genre = next((g for g, rx in GENRES.items() if re.search(rx, low)), None)
        if genre:
            found.append(("жанр", genre))
        language = next((name for name, rx in LANGUAGES.items() if re.search(rx, low)), None)
        if language:
            found.append(("язык", language))
        artists = sorted((t.name for t in self._knownTags() if t.category == "исполнитель"),
                         key=len, reverse=True)
        artist = next((a for a in artists
                       if re.search(rf"(?<!\w){re.escape(_normalize(a))}(?!\w)", low)), None)
        if artist:
            found.append(("исполнитель", artist))
        return [RequestTag(Tag(name=name, category=category)) for category, name in found]


SCHEMA = """
CREATE TABLE IF NOT EXISTS user(
  id INTEGER PRIMARY KEY, session_key TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  email TEXT NOT NULL DEFAULT '', registered_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS artist(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, country TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS track(
  id INTEGER PRIMARY KEY, artist_id INTEGER NOT NULL REFERENCES artist(id), title TEXT NOT NULL,
  duration INTEGER NOT NULL DEFAULT 0, year INTEGER, tempo INTEGER,
  external_id TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS tag(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, UNIQUE(name, category));
CREATE TABLE IF NOT EXISTS track_tag(
  id INTEGER PRIMARY KEY, track_id INTEGER NOT NULL REFERENCES track(id),
  tag_id INTEGER NOT NULL REFERENCES tag(id), weight REAL NOT NULL);
CREATE TABLE IF NOT EXISTS request(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES user(id), text TEXT NOT NULL,
  created_at TEXT NOT NULL, tracks_count INTEGER NOT NULL, comment TEXT NOT NULL DEFAULT '',
  clarified INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS request_tag(
  id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES request(id),
  tag_id INTEGER NOT NULL REFERENCES tag(id), weight REAL NOT NULL);
CREATE TABLE IF NOT EXISTS recommendation(
  id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES request(id),
  track_id INTEGER NOT NULL REFERENCES track(id), position INTEGER NOT NULL,
  score REAL NOT NULL, rating INTEGER CHECK(rating BETWEEN 1 AND 5));
"""


class CatalogDbProvider(ICatalogProvider):
    def __init__(self, connectionString):
        self._connectionString = connectionString
        with self._db() as con:
            con.executescript(SCHEMA)

    class _Session:
        def __init__(self, path):
            self.con = sqlite3.connect(path)
            self.con.row_factory = sqlite3.Row
            self.con.execute("PRAGMA foreign_keys = ON")

        def __enter__(self):
            self.con.__enter__()
            return self.con

        def __exit__(self, *error):
            with closing(self.con):
                return self.con.__exit__(*error)

    def _db(self):
        return self._Session(self._connectionString)

    def _rows(self, sql, *args):
        with self._db() as con:
            return con.execute(sql, args).fetchall()

    @staticmethod
    def _tag_id(con, tag):
        con.execute("INSERT OR IGNORE INTO tag(name, category) VALUES(?, ?)", (tag.name, tag.category))
        return con.execute("SELECT id FROM tag WHERE name = ? AND category = ?",
                           (tag.name, tag.category)).fetchone()[0]

    # ---------- операции интерфейса ICatalogProvider ----------
    def GetTags(self):
        tags = [Tag(r["id"], r["name"], r["category"]) for r in self._rows("SELECT * FROM tag")]
        tags += [Tag(0, r["name"], "исполнитель") for r in self._rows(
            "SELECT DISTINCT a.name FROM artist a JOIN track t ON t.artist_id = a.id WHERE t.active = 1")]
        return tags

    def FindTracks(self, tags, count):
        wanted = {}
        for item in tags:
            wanted.setdefault(item.tag.category, []).append(item.tag.name)
        moods = [stem for stem in MOODS if LABELS[stem] in wanted.get("настроение", [])]
        found = [Recommendation(track=t, score=self._score(t, moods))
                 for t in self.GetTracks() if self._fits(t, wanted)]
        found.sort(key=lambda r: (-r.score, r.track.title))
        return found[:count]

    @staticmethod
    def _fits(track, wanted):
        own = {(t.tag.category, t.tag.name) for t in track.tags}
        if "исполнитель" in wanted and track.artist.name not in wanted["исполнитель"]:
            return False
        if "язык" in wanted and not any(("язык", v) in own for v in wanted["язык"]):
            return False
        if "жанр" in wanted:
            wider = {"Рок": ["Рок", "Поп-рок"], "Классика": ["Классика", "Неоклассика"]}
            return any(("жанр", g) in own for v in wanted["жанр"] for g in wider.get(v, [v]))
        return True

    @staticmethod
    def _score(track, moods):
        if not moods:
            return 0.5
        weights = {t.tag.category: t.weight for t in track.tags}
        targets = [MOODS[m] for m in moods]
        energy, valence, tempo = (sum(t[i] for t in targets) / len(targets) for i in range(3))
        audio = 1 - (abs(weights.get("энергичность", 0.5) - energy)
                     + abs(weights.get("позитивность", 0.5) - valence)
                     + min(abs((track.tempo or 100) - tempo) / 100, 1)) / 3
        words = {w for t in targets for w in t[3].split()}
        description = _normalize(" ".join(t.tag.name for t in track.tags if t.tag.category == "описание"))
        overlap = sum(w in description for w in words)
        return round(0.7 * audio + 0.3 * min(overlap / 3, 1), 3)

    def SaveRequest(self, request):
        request.createdAt = request.createdAt or datetime.now()
        with self._db() as con:
            request.id = con.execute(
                "INSERT INTO request(user_id, text, created_at, tracks_count, clarified) VALUES(?, ?, ?, ?, ?)",
                (request.userId, request.text, request.createdAt.isoformat(" ", "seconds"),
                 request.tracksCount, int(request.clarified))).lastrowid
            for item in request.tags:
                item.id = con.execute("INSERT INTO request_tag(request_id, tag_id, weight) VALUES(?, ?, ?)",
                                      (request.id, self._tag_id(con, item.tag), item.weight)).lastrowid
            for r in request.recommendations:
                r.id = con.execute(
                    "INSERT INTO recommendation(request_id, track_id, position, score) VALUES(?, ?, ?, ?)",
                    (request.id, r.track.id, r.position, r.score)).lastrowid
        return request

    def SaveRating(self, recommendationId, rating):
        if rating not in range(1, 6):
            return False
        with self._db() as con:
            return con.execute("UPDATE recommendation SET rating = ? WHERE id = ?",
                               (rating, recommendationId)).rowcount == 1

    def AddTrack(self, track):
        with self._db() as con:
            con.execute("INSERT OR IGNORE INTO artist(name) VALUES(?)", (track.artist.name,))
            track.artist.id = con.execute("SELECT id FROM artist WHERE name = ?",
                                          (track.artist.name,)).fetchone()[0]
            values = (track.artist.id, track.title, track.tempo)
            if track.id:
                con.execute("UPDATE track SET artist_id = ?, title = ?, tempo = ? WHERE id = ?",
                            (*values, track.id))
                con.execute("DELETE FROM track_tag WHERE track_id = ?", (track.id,))
            else:
                track.id = con.execute("INSERT INTO track(artist_id, title, tempo) VALUES(?, ?, ?)",
                                       values).lastrowid
            for item in track.tags:
                con.execute("INSERT INTO track_tag(track_id, tag_id, weight) VALUES(?, ?, ?)",
                            (track.id, self._tag_id(con, item.tag), item.weight))
        return track

    # ---------- операции для окон интерфейса (дополнение к проектной модели) ----------
    def GetTracks(self):
        tags = {}
        for r in self._rows("SELECT tt.*, g.name, g.category FROM track_tag tt JOIN tag g ON g.id = tt.tag_id"):
            tags.setdefault(r["track_id"], []).append(
                TrackTag(Tag(r["tag_id"], r["name"], r["category"]), r["weight"], r["id"]))
        return [Track(id=r["id"], title=r["title"], tempo=r["tempo"], tags=tags.get(r["id"], []),
                      artist=Artist(r["artist_id"], r["name"], r["country"]))
                for r in self._rows("SELECT t.*, a.name, a.country FROM track t "
                                    "JOIN artist a ON a.id = t.artist_id WHERE t.active = 1 ORDER BY t.id")]

    def DeleteTrack(self, trackId):
        with self._db() as con:
            con.execute("UPDATE track SET active = 0 WHERE id = ?", (trackId,))

    def GetUser(self, sessionKey):
        with self._db() as con:
            con.execute("INSERT OR IGNORE INTO user(session_key, name, registered_at) VALUES(?, 'Гость', ?)",
                        (sessionKey, datetime.now().isoformat(" ", "seconds")))
            return con.execute("SELECT id FROM user WHERE session_key = ?", (sessionKey,)).fetchone()[0]

    def GetRequest(self, requestId, userId):
        rows = self._rows("SELECT * FROM request WHERE id = ? AND user_id = ? AND hidden = 0",
                          requestId, userId)
        if not rows:
            return None
        row = rows[0]
        request = Request(id=row["id"], text=row["text"], tracksCount=row["tracks_count"],
                          createdAt=datetime.fromisoformat(row["created_at"]),
                          clarified=bool(row["clarified"]))
        request.userId = userId
        request.tags = [RequestTag(Tag(r["tag_id"], r["name"], r["category"]), r["weight"], r["id"])
                        for r in self._rows("SELECT rt.*, g.name, g.category FROM request_tag rt "
                                            "JOIN tag g ON g.id = rt.tag_id WHERE rt.request_id = ? "
                                            "ORDER BY rt.id", requestId)]
        # удалённые из каталога треки остаются в старых подборках
        tracks = {r["id"]: r for r in self._rows("SELECT t.*, a.name, a.country FROM track t "
                                                 "JOIN artist a ON a.id = t.artist_id")}
        for r in self._rows("SELECT * FROM recommendation WHERE request_id = ? ORDER BY position", requestId):
            t = tracks[r["track_id"]]
            tags = [TrackTag(Tag(x["tag_id"], x["name"], x["category"]), x["weight"], x["id"])
                    for x in self._rows("SELECT tt.*, g.name, g.category FROM track_tag tt "
                                        "JOIN tag g ON g.id = tt.tag_id WHERE tt.track_id = ?", t["id"])]
            track = Track(id=t["id"], title=t["title"], tempo=t["tempo"], tags=tags,
                          artist=Artist(t["artist_id"], t["name"], t["country"]))
            request.recommendations.append(
                Recommendation(track, r["position"], r["score"], r["id"], r["rating"]))
        return request

    def SaveComment(self, requestId, comment):
        with self._db() as con:
            con.execute("UPDATE request SET comment = ? WHERE id = ?", (comment, requestId))

    def GetHistory(self, userId):
        return self._rows(
            "SELECT q.id, q.text, q.created_at, MAX(r.rating) AS rating, COUNT(r.id) AS total "
            "FROM request q LEFT JOIN recommendation r ON r.request_id = q.id "
            "WHERE q.user_id = ? AND q.hidden = 0 GROUP BY q.id ORDER BY q.id DESC", userId)

    def ClearHistory(self, userId):
        with self._db() as con:
            con.execute("UPDATE request SET hidden = 1 WHERE user_id = ?", (userId,))

    def GetStatistics(self):
        queries, clarified = self._rows("SELECT COUNT(*), COALESCE(SUM(clarified), 0) FROM request")[0]
        ratings = [r[0] for r in self._rows(
            "SELECT MAX(rating) FROM recommendation WHERE rating IS NOT NULL GROUP BY request_id")]
        return queries, clarified, ratings


class MessageSourceProvider(IMessageController):
    """Интерфейс сервиса: веб-страницы кладут события в очередь и забирают ответ."""

    def __init__(self, baseUrl="", token=""):
        self._baseUrl, self._token = baseUrl, token
        self._events = deque()
        self._outbox = {}

    def sendRequest(self, event):
        self._events.append(event)

    def Poll(self):
        while self._events:
            yield self._events.popleft()

    def SendMessage(self, userId, text):
        self._outbox[userId] = text
        return True

    def showPlaylist(self, userId):
        return self._outbox.pop(userId, "")
