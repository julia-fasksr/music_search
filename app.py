"""Веб-интерфейс сервиса подбора музыки. Логика подбора находится в пакете musicselector."""
import json
import secrets
import threading
from datetime import datetime
from functools import wraps
from pathlib import Path
from urllib.parse import quote

from flask import Flask, abort, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from musicselector.abstract import Event
from musicselector.dictionary import GENRES as GENRE_PATTERNS
from musicselector.model import Artist, Tag, Track, TrackTag
from musicselector.processor import SelectionProcessor
from musicselector.providers import (CatalogDbProvider, ConfigurationProvider, LlmProvider,
                                     MessageSourceProvider)

PAGE_SIZE = 8
GENRES = list(GENRE_PATTERNS)
LANGUAGES = {"рус.": "Русский", "англ.": "Английский", "—": "Без слов"}


def make_track(data, track_id=0):
    """Собирает Track: жанр, язык, описание и аудиохарактеристики хранятся как TrackTag."""
    tags = [TrackTag(Tag(name=data["genre"], category="жанр")),
            TrackTag(Tag(name=data["language"], category="язык")),
            TrackTag(Tag(name="энергичность", category="энергичность"), data["energy"]),
            TrackTag(Tag(name="позитивность", category="позитивность"), data["valence"])]
    tags += [TrackTag(Tag(name=word.strip(), category="описание"))
             for word in data["mood"].split(",") if word.strip()]
    return Track(id=track_id, title=data["title"], artist=Artist(name=data["artist"]),
                 tempo=int(data["tempo"]), tags=tags)


def view(track):
    """Представление Track для шаблонов."""
    by = {}
    for item in track.tags:
        by.setdefault(item.tag.category, []).append(item)
    first = lambda c: by[c][0]
    return {"id": track.id, "title": track.title, "artist": track.artist.name, "tempo": track.tempo,
            "genre": first("жанр").tag.name, "language": first("язык").tag.name,
            "energy": first("энергичность").weight, "valence": first("позитивность").weight,
            "mood": ", ".join(t.tag.name for t in by.get("описание", []))}


def create_app(db_path=None, admin_password=None):
    config = ConfigurationProvider(database=db_path, adminPassword=admin_password)
    catalog_db = CatalogDbProvider(config.configurations["database"])
    if not catalog_db.GetTracks():
        for item in json.loads(Path(__file__).with_name("tracks.json").read_text("utf-8")):
            catalog_db.AddTrack(make_track(item))
    messages = MessageSourceProvider()
    processor = SelectionProcessor(LlmProvider(catalog_db.GetTags), catalog_db, messages, config)
    lock = threading.Lock()
    admin_hash = generate_password_hash(config.configurations["adminPassword"])

    app = Flask(__name__)
    app.secret_key = config.configurations["secretKey"] or secrets.token_hex(32)

    def user_id():
        return catalog_db.GetUser(session["owner"])

    def process(event):
        """Один цикл: событие -> SelectionProcessor -> ответ пользователю."""
        with lock:
            messages.sendRequest(event)
            for item in messages.Poll():
                processor.Iteration(item)
            return messages.showPlaylist(event.userId)

    @app.before_request
    def protect():
        session.setdefault("owner", secrets.token_hex(16))
        session.setdefault("csrf", secrets.token_hex(16))
        if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
            abort(400)

    @app.context_processor
    def common():
        return {"is_admin": session.get("role") == "admin", "csrf": session.get("csrf"),
                "error": request.args.get("error"), "genres": GENRES, "languages": LANGUAGES,
                "listen": lambda t: "https://music.yandex.ru/search?text="
                                    + quote(f"{t['artist']} {t['title']}")}

    def admin_only(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if session.get("role") != "admin":
                return redirect(url_for("index", _anchor="login"))
            return view(*args, **kwargs)
        return wrapper

    def fail(message, endpoint="index", **kwargs):
        return redirect(url_for(endpoint, error=message, _anchor="error", **kwargs))

    def own_request(request_id):
        return catalog_db.GetRequest(request_id, user_id())

    def run_search(text, clarified=False):
        answer = process(Event("request", user_id(), text=text, clarified=clarified))
        kind, request_id = answer.split(":")
        return redirect(url_for("index", q=int(request_id), _anchor="clarify" if kind == "clarify" else None))

    @app.get("/")
    def index():
        found = own_request(request.args.get("q", type=int))
        parsed, tracks, names = None, [], ""
        if found:
            tags = {}
            for item in found.tags:
                tags.setdefault(item.tag.category, []).append(item.tag.name)
            one = lambda c: tags.get(c, [None])[0]
            parsed = {"query_language": "русский" if any("а" <= c <= "я" for c in found.text.lower()) else "английский",
                      "genre": one("жанр"), "artist": one("исполнитель"), "track_language": one("язык"),
                      "moods": tags.get("настроение", [])}
            names = ", ".join(parsed["moods"])
            tracks = [view(r.track) for r in found.recommendations]
        return render_template("index.html", query=found, parsed=parsed, tracks=tracks,
                               playlist=bool(found and found.tags), mood_names=names,
                               rated=request.args.get("rated"))

    @app.post("/search")
    def search():
        text = request.form.get("query", "").strip()[:500]
        if not text:
            return fail("Запрос не введён. Опишите настроение или ситуацию и нажмите «Подобрать».")
        return run_search(text)

    @app.post("/clarify/<int:query_id>")
    def clarify(query_id):
        found = own_request(query_id) or abort(404)
        answer = request.form.get("answer", "").strip()[:500]
        if not answer:
            return fail("Введите ответ на уточняющий вопрос.", q=query_id)
        return run_search(f"{found.text}. {answer}"[:1000], clarified=True)

    @app.post("/rate/<int:query_id>")
    def rate(query_id):
        found = own_request(query_id)
        if not found or not found.recommendations:
            abort(404)
        rating = request.form.get("rating", type=int)
        if rating not in range(1, 6):
            return fail("Выберите оценку от 1 до 5.", q=query_id)
        process(Event("rating", user_id(), requestId=query_id, rating=rating))
        catalog_db.SaveComment(query_id, request.form.get("comment", "").strip()[:300])
        return redirect(url_for("index", q=query_id, rated=1))

    @app.get("/history")
    def history():
        return render_template("history.html", rows=catalog_db.GetHistory(user_id()))

    @app.post("/history/repeat")
    def repeat():
        found = own_request(request.form.get("id", type=int))
        if not found:
            return fail("Выберите запись в истории.", "history")
        return run_search(found.text)

    @app.post("/history/clear")
    def clear_history():
        # записи скрываются у пользователя, но остаются в статистике
        catalog_db.ClearHistory(user_id())
        return redirect(url_for("history"))

    @app.post("/login")
    def login():
        name, password = request.form.get("login", ""), request.form.get("password", "")
        if name != "admin" or not check_password_hash(admin_hash, password):
            return fail("Неверный логин или пароль.")
        session.update(role="admin", login=name)
        return redirect(url_for("catalog"))

    @app.post("/logout")
    def logout():
        session.pop("role", None)
        session.pop("login", None)
        return redirect(url_for("index"))

    @app.get("/catalog")
    @admin_only
    def catalog():
        all_tracks = [view(t) for t in catalog_db.GetTracks()]
        total = len(all_tracks)
        pages = max(1, -(-total // PAGE_SIZE))
        page = min(max(request.args.get("page", 1, type=int), 1), pages)
        edit_id = request.args.get("edit", type=int)
        edit = next((t for t in all_tracks if t["id"] == edit_id), None)
        return render_template("catalog.html", tracks=all_tracks[(page - 1) * PAGE_SIZE:page * PAGE_SIZE],
                               total=total, page=page, pages=pages, edit=edit)
    @app.post("/catalog/save")
    @admin_only
    def save_track():
        form = request.form
        data = {k: form.get(k, "").strip() for k in ("title", "artist", "genre", "language", "mood")}
        data.update(tempo=form.get("tempo", type=float), energy=form.get("energy", type=float),
                    valence=form.get("valence", type=float), id=form.get("id", type=int))
        if (not data["title"] or not data["artist"] or data["genre"] not in GENRES
                or data["language"] not in LANGUAGES
                or data["tempo"] is None or not 20 <= data["tempo"] <= 300
                or any(data[k] is None or not 0 <= data[k] <= 1 for k in ("energy", "valence"))):
            return fail("Проверьте поля: темп от 20 до 300, энергичность и позитивность от 0 до 1.", "catalog")
        catalog_db.AddTrack(make_track(data, data["id"] or 0))
        return redirect(url_for("catalog"))

    @app.post("/catalog/delete/<int:track_id>")
    @admin_only
    def delete_track(track_id):
        catalog_db.DeleteTrack(track_id)
        return redirect(url_for("catalog"))

    @app.get("/stats")
    @admin_only
    def stats():
        queries, clarified, ratings = catalog_db.GetStatistics()
        rated = len(ratings)
        return render_template(
            "stats.html", queries=queries, rated=rated,
            average=sum(ratings) / rated if rated else None,
            clarified=round(100 * clarified / queries) if queries else 0,
            bars=[(r, round(100 * ratings.count(r) / rated) if rated else 0) for r in range(5, 0, -1)],
            now=datetime.now().strftime("%d.%m.%Y %H:%M"))

    return app


if __name__ == "__main__":
    import os
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)))
