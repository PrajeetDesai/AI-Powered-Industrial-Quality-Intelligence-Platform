"""Answers of the API are kept while the data is the same, and only then."""
import sqlite3

from fastapi.testclient import TestClient

from backend.api.answers import Answers
from backend.core.config import DB_PATH


def test_answers_are_kept_until_the_data_changes(client):
    asked = []

    async def calculate(scope, receive, send):
        asked.append(scope["path"])
        n = str(len(asked)).encode()
        await send({"type": "http.response.start", "status": 404 if "none" in scope["path"] else 200, "headers": [(b"n", n)]})
        await send({"type": "http.response.body", "body": n[:1], "more_body": True})
        await send({"type": "http.response.body", "body": n[1:]})
    web = TestClient(Answers(calculate))

    def get(path):
        r = web.get(path)
        assert r.headers["n"] == r.text
        return int(r.text)
    assert [get(p) for p in ("/api/models", "/api/models", "/api/models?target=a", "/api/models", "/api/models?target=a")] == [1, 1, 2, 1, 2]
    assert [get(p) for p in ("/api/predictions/live", "/api/predictions/live", "/api/batches/none", "/api/batches/none")] == [3, 4, 5, 6]  # one has the time in it, the other is an error
    assert int(web.post("/api/batches").text) == 7
    with sqlite3.connect(DB_PATH) as other_program:
        other_program.execute("INSERT INTO settings (key, value) VALUES ('test_answers', '{}')")
        assert get("/api/models") == 1  # not written yet
    assert [get("/api/models"), get("/api/models")] == [8, 8]


def test_pages_see_every_change_at_once(client):
    def names():
        return [b["batch_id"] for b in client.get("/api/batches").json()["items"]]
    assert names() == names() == []
    for n in range(1, 4):
        client.post("/api/batches", json={"batch_id": f"N-{n}"})
        assert len(names()) == client.get("/api/settings").json()["batches"]["production"] == n
    client.delete("/api/batches/N-2")
    assert sorted(names()) == ["N-1", "N-3"] and client.get("/api/batches/N-2").status_code == 404
    client.put("/api/settings/view", json={"demo_mode": True})
    assert names() == [] and client.get("/api/settings").json()["demo_mode"]
    client.put("/api/settings/view", json={"demo_mode": False})
