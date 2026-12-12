from datetime import datetime

from backend.registration.models import ScheduledGame
from fastapi.testclient import TestClient

from backend.api import routes
from backend.api.auth import EmailCodeAuth, OrganizerAuth
from backend.config import settings
from backend.integrations.usn.client import MockUSNClient
from backend.judging.review import REVIEW_ID, SCENARIO, review_state
from backend.main import app
from backend.notifications.service import LogNotificationService
from backend.registration.service import RegistrationService


def test_review_tournament_from_live_registration_to_resolved_deficit(monkeypatch):
    from dataclasses import replace
    from backend import config

    store = MockUSNClient(review_demo=True)
    notifier = LogNotificationService()
    monkeypatch.setattr(config, "settings", replace(settings, review_demo=True, usn_mode="mock"))
    monkeypatch.setattr(routes, "usn", store)
    monkeypatch.setattr(routes, "registration", RegistrationService(store))
    monkeypatch.setattr(routes, "auth", EmailCodeAuth(notifier))
    organizer = OrganizerAuth("organizer@example.test", "review-test")
    monkeypatch.setattr(routes, "organizer_auth", organizer)
    headers = {"Authorization": f"Bearer {organizer.login('organizer@example.test', 'review-test')}"}
    url = f"/api/organizer/competitions/{REVIEW_ID}"
    with TestClient(app) as client:
        before = client.get(f"{url}/review", headers=headers).json()
        assert len(before["plans"]) == 28
        assert [(i["game_id"], i["needed"], i["reserve_needed"]) for i in before["issues"]] == [("d28", 2, 1)]
        assert before["judges"]["JUDGE_001"] == "review-1"
        assert before["plans"][0]["end"] == SCENARIO["games"][0]["end"]
        final_balance = next(row for row in before["registration_balance"] if row["block_id"] == SCENARIO["deficit_block"])
        assert final_balance["colleges"]["hiring"]["strong"] > 3
        assert final_balance["colleges"]["sending"] == {"strong": 2, "needed": 3}
        assert len(client.get(f"{url}/applications", headers=headers).json()) == 44
        for role in ("player", "voter"):
            email = f"live-{role}@example.test"
            client.post("/api/auth/request-code", json={"email": email})
            code = notifier.sent[-1][2].split()[-1]
            session = client.post("/api/auth/verify", json={"email": email, "code": code}).json()
            response = client.post("/api/applications", headers={"Authorization": f"Bearer {session['token']}"},
                json={"competition_id": REVIEW_ID, "role": role,
                      "profile": {"user_id": session["user_id"], "email": email, "first_name": "Антон",
                                  "last_name": "Примеров", "country": "Россия", "city": "Дубна"},
                      "availability_block_ids": ["b1"] if role == "voter" else [],
                      "consents": {"rules": True, "pd": True, "media": True}})
            assert response.status_code == 200
            assert any(row["id"] == response.json()["id"]
                       for row in client.get(f"{url}/applications", headers=headers).json())
        final_block = SCENARIO["deficit_block"]
        suggestions = before["issues"][0]["suggestions"]
        candidate_ids = [item["id"] for item in suggestions]
        sent_url = f"{url}/review/d28/invitations"
        assert client.post(sent_url, json={"candidate_ids": candidate_ids}).status_code == 401
        assert client.post(sent_url, headers=headers, json={"candidate_ids": ["review-1"]}).status_code == 409
        assert client.post(f"{url}/review/d28/apply", headers=headers).status_code == 404
        sent = client.post(sent_url, headers=headers, json={"candidate_ids": candidate_ids})
        assert sent.status_code == 200
        pending = sent.json()
        assert {item["application_id"] for item in pending["invitations"]} == set(candidate_ids)
        [issue] = pending["issues"]
        assert issue["pending_count"] == len(candidate_ids)
        assert (issue["needed"], issue["reserve_needed"]) == (2, 1)
        assert pending["plans"][-1] == before["plans"][-1]
        assert all(final_block not in store.get_application(app_id).availability_block_ids for app_id in candidate_ids)
        assert client.get(f"{url}/review", headers=headers).json() == pending
        assert client.post(sent_url, headers=headers, json={"candidate_ids": candidate_ids}).json() == pending

        for index, invitation in enumerate(pending["invitations"]):
            confirm_url = f'{url}/review/invitations/{invitation["id"]}/confirm'
            assert client.post(confirm_url).status_code == 401
            confirmed = client.post(confirm_url, headers=headers)
            assert confirmed.status_code == 200
            result = confirmed.json()
            assert client.post(confirm_url, headers=headers).json() == result
            remaining = pending["invitations"][index + 1:]
            assert all(final_block not in store.get_application(item["application_id"]).availability_block_ids
                       for item in remaining)
            if remaining:
                [issue] = result["issues"]
                assert issue["pending_count"] == len(remaining)
            assert store.get_application(invitation["application_id"]).availability_block_ids.count(final_block) == 1

        assert not result["issues"]
        assert all(p["complete"] and p["proposal"]["reserve"] for p in result["plans"])
        assert all(item["confirmed_at"] for item in result["invitations"])

        approval = f"{url}/review/approve"
        assert client.post(approval, headers=headers, json={"revision": before["revision"]}).status_code == 409
        assert client.post(approval, headers=headers, json={"revision": result["revision"]}).json() == {"approved": True}
        assert client.get(f"{url}/review", headers=headers).json()["approved"]
        assert len(client.get(f"{url}/review/approved", headers=headers).json()["plans"]) == 28


        removed = before["issues"][0]["suggestions"][-1]["id"]
        without_reserve = [
            entry.model_copy(update={"availability_block_ids": [
                block for block in entry.availability_block_ids if block != final_block
            ]}) if entry.id == removed else entry
            for entry in store.list_applications(REVIEW_ID)
        ]
        [issue] = review_state(store.get_competition(REVIEW_ID), without_reserve)["issues"]
        assert (issue["game_id"], issue["needed"], issue["reserve_needed"]) == ("d28", 0, 1)

def test_reserve_is_busy_in_overlapping_game_and_free_at_the_end():
    games = [
        {"id": "first", "title": "Первый", "start": "2030-03-21T06:00:00Z", "end": "2030-03-21T07:00:00Z", "block_id": "b1"},
        {"id": "overlap", "title": "Параллельный", "start": "2030-03-21T06:30:00Z", "end": "2030-03-21T07:00:00Z", "block_id": "b2"},
        {"id": "after", "title": "Следующий", "start": "2030-03-21T07:00:00Z", "end": "2030-03-21T08:00:00Z", "block_id": "b1"},
    ]
    store = MockUSNClient(review_demo=True)
    judges = store.list_applications(REVIEW_ID)[:19]
    entries = [
        entry.model_copy(update={"availability_block_ids": ["b1"] if index < 10 else ["b2"]})
        for index, entry in enumerate(judges)
    ]
    original = store.get_competition(REVIEW_ID)
    blocks = [
        block.model_copy(update={"start": datetime.fromisoformat(games[0]["start"]),
                                 "end": datetime.fromisoformat(games[-1]["end"])})
        for block in original.availability_blocks[:2]
    ]
    competition = original.model_copy(update={
        "id": "other-competition", "review_demo": False,
        "games": [ScheduledGame.model_validate(game) for game in games],
        "availability_blocks": blocks,
    })
    state = review_state(competition, entries)
    first, overlap, after = [row["proposal"] for row in state["plans"]]

    assert first.reserve and first.complete
    assert overlap.complete and overlap.reserve_missing == 1
    first_ids = {person.judge_id for person in first.assignments} | set(first.reserve)
    overlap_ids = {person.judge_id for person in overlap.assignments} | set(overlap.reserve)
    assert first_ids.isdisjoint(overlap_ids)
    assert set(first.reserve) == set(after.reserve)
    [issue] = state["issues"]
    assert issue["game_id"] == "overlap" and not issue["can_resolve"]
    assert {person["label"] for person in issue["suggestions"]}.isdisjoint(first_ids)
