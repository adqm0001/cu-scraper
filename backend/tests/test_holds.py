import asyncio

import poller
from cu_scraper import GradesOnHold

USER = {"username": "jdoe", "password": "pw", "email": "j@example.com", "is_test": False, "grade_emails_enabled": True}


async def raise_hold(*args, **kwargs):
    raise GradesOnHold()


def test_refresh_reports_hold(client, monkeypatch, as_user, async_mock):
    as_user("7")
    monkeypatch.setattr("server.get_user_credentials", async_mock(USER))
    monkeypatch.setattr("server.info", raise_hold)

    response = client.post("/grades/check", headers={"Authorization": "Bearer x"})

    assert response.status_code == 409
    assert response.json()["detail"] == "grades on hold"


def test_register_reports_hold(client, monkeypatch):
    monkeypatch.setattr("server.db_register", raise_hold)

    response = client.post("/register", json={"username": "jdoe", "password": "pw", "email": "j@example.com"})

    assert response.status_code == 409
    assert response.json()["detail"] == "grades on hold"


def test_password_update_still_works_with_hold(client, monkeypatch, as_user, async_mock):
    as_user("7")
    saved = []

    async def save(user_id, password):
        saved.append((user_id, password))

    monkeypatch.setattr("server.get_user_credentials", async_mock(USER))
    monkeypatch.setattr("server.info", raise_hold)
    monkeypatch.setattr("server.db_update_password", save)

    response = client.patch("/users/me/password", headers={"Authorization": "Bearer x"}, json={"password": "newpw"})

    assert response.status_code == 200
    assert saved == [("7", "newpw")]


def test_poller_skips_user_on_hold(monkeypatch):
    called = []

    async def track(*args, **kwargs):
        called.append(args)

    monkeypatch.setattr(poller, "info", raise_hold)
    monkeypatch.setattr(poller, "check_changes", track)
    monkeypatch.setattr(poller, "update_last_checked", track)

    asyncio.run(poller.scrape_user({"user_id": 7, "username": "jdoe", "password": "pw", "email": "j@example.com"}, asyncio.Semaphore(1)))

    assert called == []
