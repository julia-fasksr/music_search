import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app  # noqa: E402


class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = create_app(str(Path(self.tmp.name) / "t.db"), "secret").test_client()
        page = self.client.get("/").get_data(as_text=True)
        self.csrf = re.search(r'name="csrf" value="(\w+)"', page)[1]

    def tearDown(self):
        self.tmp.cleanup()

    def post(self, url, **data):
        return self.client.post(url, data={"csrf": self.csrf, **data}, follow_redirects=True)

    def text(self, response):
        return response.get_data(as_text=True)

    def test_search_shows_tracks(self):
        page = self.text(self.post("/search", query="Спокойная музыка для дождливого вечера"))
        self.assertIn("Найдено треков: 5", page)

    def test_explicit_features_are_respected(self):
        page = self.text(self.post("/search", query="грустный рок на русском"))
        self.assertIn("Кукушка", page)
        self.assertNotIn("Nuvole Bianche", page)

    def test_empty_query(self):
        self.assertIn("Запрос не введён", self.text(self.post("/search", query="  ")))

    def test_vague_query_asks_to_clarify(self):
        response = self.client.post("/search", data={"csrf": self.csrf, "query": "что-нибудь"})
        self.assertTrue(response.location.endswith("#clarify"))

    def test_rating_and_history(self):
        self.post("/search", query="весёлая музыка на утро")
        self.assertIn("оценка сохранена", self.text(self.post("/rate/1", rating="5")))
        self.assertIn("весёлая музыка на утро", self.text(self.client.get("/history")))
        self.assertIn("История пуста", self.text(self.post("/history/clear")))

    def test_admin_requires_login(self):
        self.assertIn("#login", self.client.get("/catalog").location)
        self.assertIn("#login", self.client.get("/stats").location)
        self.assertIn("Неверный логин", self.text(self.post("/login", login="admin", password="x")))

    def test_admin_adds_track(self):
        self.post("/login", login="admin", password="secret")
        self.post("/catalog/save", title="Тест", artist="Автор", genre="Джаз", language="—",
                  mood="тихая", tempo="70", energy="0.2", valence="0.3")
        self.assertIn("Тест", self.text(self.client.get("/catalog?page=99")))

    def test_post_without_csrf_is_rejected(self):
        self.assertEqual(self.client.post("/search", data={"query": "джаз"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
