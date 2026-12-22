import pytest
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    import app.services.database as database

    test_db = tmp_path / "test_reviews.db"

    monkeypatch.setattr(database, "DB_PATH", test_db)

    database.init_db()


def register_and_get_key(username="api-test-user"):
    response = client.post("/users", json={"username": username})
    assert response.status_code == 200
    return response.json()["api_key"]


def test_root():
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Intelligent Code Reviewer" in response.text


def test_review_requires_code():
    response = client.post(
        "/review",
        headers={
            "X-API-Key": register_and_get_key(),
        },
        json={
            "language": "python",
        },
    )

    assert response.status_code == 422


def test_review_rejects_empty_code():
    response = client.post(
        "/review",
        headers={
            "X-API-Key": register_and_get_key(),
        },
        json={
            "code": "",
            "language": "python",
        },
    )

    assert response.status_code == 422


def test_review_rejects_unsupported_language():
    response = client.post(
        "/review",
        headers={
            "X-API-Key": register_and_get_key(),
        },
        json={
            "code": "fn main() {}",
            "language": "rust",
        },
    )

    assert response.status_code == 422
    assert "Unsupported language" in response.json()["detail"]


def test_review_history_requires_api_key():
    response = client.get("/reviews")

    assert response.status_code == 401


def test_review_history_accepts_valid_api_key():
    response = client.get(
        "/reviews",
        headers={
            "X-API-Key": register_and_get_key(),
        },
    )

    assert response.status_code == 200
    assert "reviews" in response.json()


def test_review_history_rejects_invalid_api_key():
    response = client.get(
        "/reviews",
        headers={
            "X-API-Key": "invalid-key",
        },
    )

    assert response.status_code == 401


def test_review_history_isolated_between_users(tmp_path, monkeypatch):
    import app.services.database as database

    test_db = tmp_path / "test_reviews.db"

    monkeypatch.setattr(database, "DB_PATH", test_db)

    database.init_db()

    user_a = database.create_user(
        username="api-user-a",
        api_key="api-key-a",
    )

    user_b = database.create_user(
        username="api-user-b",
        api_key="api-key-b",
    )

    database.save_review(
        user_id=user_a,
        language="python",
        code="print('A')",
        quality_rating=9.0,
        summary="Review A",
    )

    database.save_review(
        user_id=user_b,
        language="python",
        code="print('B')",
        quality_rating=7.0,
        summary="Review B",
    )

    response_a = client.get(
        "/reviews",
        headers={
            "X-API-Key": "api-key-a",
        },
    )

    response_b = client.get(
        "/reviews",
        headers={
            "X-API-Key": "api-key-b",
        },
    )

    assert response_a.status_code == 200
    assert response_b.status_code == 200

    reviews_a = response_a.json()["reviews"]
    reviews_b = response_b.json()["reviews"]

    assert len(reviews_a) == 1
    assert reviews_a[0]["summary"] == "Review A"

    assert len(reviews_b) == 1
    assert reviews_b[0]["summary"] == "Review B"


def test_register_user():
    response = client.post(
        "/users",
        json={
            "username": "new-user",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["username"] == "new-user"
    assert "api_key" in data
    assert len(data["api_key"]) > 20


def test_registered_user_can_access_history():
    response = client.post(
        "/users",
        json={
            "username": "history-user",
        },
    )

    assert response.status_code == 200

    api_key = response.json()["api_key"]

    history_response = client.get(
        "/reviews",
        headers={
            "X-API-Key": api_key,
        },
    )

    assert history_response.status_code == 200
    assert history_response.json()["reviews"] == []

def test_progress_requires_api_key():
    response = client.get("/progress")

    assert response.status_code == 401


def test_new_user_has_empty_progress():
    response = client.post(
        "/users",
        json={
            "username": "progress-new-user",
        },
    )

    assert response.status_code == 200

    api_key = response.json()["api_key"]

    progress_response = client.get(
        "/progress",
        headers={
            "X-API-Key": api_key,
        },
    )

    assert progress_response.status_code == 200

    progress = progress_response.json()

    assert progress["total_reviews"] == 0
    assert progress["average_quality"] is None
    assert progress["best_quality"] is None
    assert progress["latest_quality"] is None
    assert progress["improvement"] is None

def test_progress_tracks_user_reviews():
    import app.services.database as database

    user_response = client.post(
        "/users",
        json={
            "username": "progress-data-user",
        },
    )

    assert user_response.status_code == 200

    api_key = user_response.json()["api_key"]

    user = database.get_user_by_api_key(api_key)

    assert user is not None

    database.save_review(
        user_id=user["id"],
        language="python",
        code="print('first')",
        quality_rating=6.0,
        summary="First review",
    )

    database.save_review(
        user_id=user["id"],
        language="python",
        code="print('second')",
        quality_rating=8.0,
        summary="Second review",
    )

    database.save_review(
        user_id=user["id"],
        language="python",
        code="print('third')",
        quality_rating=9.0,
        summary="Third review",
    )

    response = client.get(
        "/progress",
        headers={
            "X-API-Key": api_key,
        },
    )

    assert response.status_code == 200

    progress = response.json()

    assert progress["total_reviews"] == 3
    assert progress["average_quality"] == 7.7
    assert progress["best_quality"] == 9.0
    assert progress["latest_quality"] == 9.0
    assert progress["improvement"] == 3.0

def test_health_reports_rule_based_without_groq_key(monkeypatch):
    monkeypatch.setattr("app.main.GROQ_API_KEY", None)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "engine": "rule-based",
        "groq_configured": False,
    }


def test_health_reports_groq_when_configured(monkeypatch):
    monkeypatch.setattr("app.main.GROQ_API_KEY", "test-key-not-real")

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["engine"] == "groq"
    assert response.json()["groq_configured"] is True
    assert "test-key-not-real" not in response.text


def test_review_works_without_groq_key(monkeypatch):
    monkeypatch.setattr("app.main.GROQ_API_KEY", None)
    api_key = register_and_get_key("rule-based-user")

    response = client.post(
        "/review",
        headers={"X-API-Key": api_key},
        json={
            "language": "python",
            "code": (
                "def get_user(user_id):\n"
                "    query = \"SELECT * FROM users WHERE id = \" + user_id\n"
                "    return execute(query)"
            ),
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["engine"] == "rule-based"
    assert data["quality_rating"] < 10.0
    assert any(
        finding["category"] == "security" for finding in data["findings"]
    )

    history = client.get("/reviews", headers={"X-API-Key": api_key})
    assert len(history.json()["reviews"]) == 1

    progress = client.get("/progress", headers={"X-API-Key": api_key})
    assert progress.json()["total_reviews"] == 1


def test_review_falls_back_when_groq_fails(monkeypatch):
    monkeypatch.setattr("app.main.GROQ_API_KEY", "test-key-not-real")

    class BrokenReviewer:
        def __init__(self, api_key):
            pass

        def review(self, code, language, historical_rules):
            raise RuntimeError("provider unavailable")

    monkeypatch.setattr("app.main.CodeReviewer", BrokenReviewer)
    api_key = register_and_get_key("fallback-user")

    response = client.post(
        "/review",
        headers={"X-API-Key": api_key},
        json={"language": "python", "code": "print('hello')"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["engine"] == "rule-based"
    assert "Groq enrichment was unavailable" in data["summary"]
    assert "provider unavailable" not in response.text


def test_duplicate_username_returns_409_without_internals():
    first = client.post("/users", json={"username": "duplicate-user"})
    assert first.status_code == 200

    second = client.post("/users", json={"username": "duplicate-user"})

    assert second.status_code == 409
    assert "UNIQUE" not in second.text
    assert "sqlite" not in second.text.lower()


def test_review_rejects_whitespace_only_code():
    response = client.post(
        "/review",
        headers={"X-API-Key": register_and_get_key()},
        json={"code": "   \n\t  ", "language": "python"},
    )

    assert response.status_code == 422


def test_review_rejects_oversized_code():
    response = client.post(
        "/review",
        headers={"X-API-Key": register_and_get_key()},
        json={"code": "x = 1\n" * 5000, "language": "python"},
    )

    assert response.status_code == 422


def test_former_default_key_no_longer_authenticates():
    response = client.get(
        "/reviews",
        headers={"X-API-Key": "dev-" + "default-key"},
    )

    assert response.status_code == 401
