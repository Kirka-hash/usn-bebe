from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.api import routes
from backend.api.auth import OrganizerAuth
from backend.integrations.usn.client import MockUSNClient
from backend.main import app


def book(schedule=False, answers=False, ratings=False):
    wb = Workbook()
    wb.remove(wb.active)
    if schedule:
        sheet = wb.create_sheet("Игры")
        sheet.append(["12.12.2026"])
        sheet.append(["Турнир по классической борьбе"])
        sheet.append(["09:00-09:30", 1])
        sheet.append(["Турнир по быстрой борьбе"])
        sheet.append(["09:15-09:30", 2])
    if answers:
        sheet = wb.create_sheet("Ответы")
        sheet.append(["Фамилия Имя", "Прошу зарегистрировать меня в качестве судьи 12.12.2026"])
        for i in range(18):
            sheet.append([f"JUDGE_{i:03}", "09:00-10:00 Групповой этап"])
        sheet.append(["JUDGE_100", "Не участвую 12.12.2026"])
    if ratings:
        sheet = wb.create_sheet("Оценки ОС")
        sheet.append(["Судья"])
        for i in range(18):
            sheet.append([f"JUDGE_{i:03}", 3, 2, 2, 3])
    output = BytesIO()
    wb.save(output)
    return ("test.xlsx", output.getvalue())


@pytest.fixture
def client(monkeypatch):
    auth = OrganizerAuth("org@example.test", "archive-test")
    monkeypatch.setattr(routes, "organizer_auth", auth)
    monkeypatch.setattr(routes, "usn", MockUSNClient())
    with TestClient(app) as c:
        c.headers["Authorization"] = "Bearer " + auth.login("org@example.test", "archive-test")
        yield c


@pytest.mark.parametrize("separate,ratings", [(False, True), (True, False), (True, True)])
def test_archive_upload(client, separate, ratings):
    files = {"file": book(True, not separate, ratings and not separate)}
    if separate:
        files["answers_file"] = book(answers=True, ratings=ratings)
    response = client.post("/api/organizer/archives", files=files,
                           params={"schedule": "Игры", "answers": "Ответы" if ratings else ""})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["warnings"] == ([] if ratings else ["Оценок судей нет, подбор без учета баллов"])
    state = client.get("/api/organizer/competitions/" + data["competition_id"] + "/review").json()
    panels = [p["proposal"] for p in state["plans"]]
    assert [(len(p["assignments"]), len(p["reserve"])) for p in panels] == [(9, 3), (5, 1)]
    ids = [j for p in panels for j in p["reserve"] + [a["judge_id"] for a in p["assignments"]]]
    assert len(set(ids)) == 18 and "JUDGE_100" not in ids
    assert all((a["score"] is not None) == ratings for p in panels for a in p["assignments"])


@pytest.mark.parametrize("field", ["file", "answers_file"])
def test_upload_limit(client, field):
    files = {"file": book(True), field: ("big.xlsx", b"x" * (8 * 1024 * 1024 + 1))}
    assert client.post("/api/organizer/archives", files=files).status_code == 413
