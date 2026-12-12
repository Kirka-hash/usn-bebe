from datetime import datetime, timezone
from io import BytesIO

import pytest
from openpyxl import Workbook

from backend.api.auth import CodeRequestCooldown, EmailCodeAuth
from backend.integrations.usn.archive import load_archive
from backend.integrations.usn.client import MockUSNClient
from backend.judging.invitations import ReviewInvitation
from backend.notifications.service import NotificationDeliveryError, SmtpNotificationService
from backend.notifications.service import BrevoNotificationService, GmailNotificationService, ResendNotificationService


def test_mixed_schedule_and_local_storage(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Тайминг"
    sheet.append(["ГРАНД-ФИНАЛ"])
    sheet.append(["12.12.2026"])
    sheet.append(["Турнир по классической управленческой борьбе"])
    sheet.append(["09:00–09:30", 1])
    sheet.append(["Турнир по быстрой управленческой борьбе"])
    sheet.append(["09:30–09:45", 2])
    data = BytesIO()
    workbook.save(data)
    data.seek(0)
    comp, entries = load_archive(data, sheet.title, "", 9, 3)
    assert [(game.panel_size, game.reserve) for game in comp.games] == [(9, 3), (5, 1)]
    assert not entries and not comp.availability_blocks
    database = tmp_path / "store.sqlite3"
    store = MockUSNClient()
    store.enable_storage(database)
    store.add_archive(comp, entries)
    now = datetime.now(timezone.utc)
    store.save_invitations([ReviewInvitation("invite", "game", "block", "app", "JUDGE_1", now, now)])
    store.save_approved_panel(comp.id, "[]")
    restarted = MockUSNClient()
    restarted.enable_storage(database)
    assert restarted.get_competition(comp.id) == comp
    assert restarted.review_invitations["invite"].confirmed_at == now
    assert restarted.approved_panels[comp.id] == "[]"


def test_smtp_login_delivery_failure_and_retry(monkeypatch):
    import smtplib

    sent = []

    class FakeSMTP:
        fail = True

        def __init__(self, host, port, timeout):
            assert (host, port) == ("smtp.example.test", 587)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def starttls(self, *, context):
            assert context.check_hostname

        def login(self, user, password):
            assert (user, password) == ("demo", "test")

        def send_message(self, message):
            if self.fail:
                raise smtplib.SMTPException("test failure")
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    auth = EmailCodeAuth(SmtpNotificationService("smtp.example.test", 587, "sender@example.test", "demo", "test", "starttls"))
    with pytest.raises(NotificationDeliveryError):
        auth.request_code("first@example.test")
    FakeSMTP.fail = False
    auth.request_code(" First@example.test ")
    assert sent[0]["To"] == "first@example.test"
    code = sent[0].get_body().get_content().split()[-1]
    with pytest.raises(CodeRequestCooldown):
        auth.request_code("first@example.test")
    assert auth.verify("first@example.test", code)
    assert auth.verify("first@example.test", code) is None


def test_resend_code_delivery(monkeypatch):
    import httpx

    def send(url, *, headers, json, timeout):
        assert url == "https://api.resend.com/emails"
        assert headers["Authorization"] == "Bearer test-key"
        assert json["from"] == "login@example.test"
        assert json["to"] == ["tester@example.test"]
        response = httpx.Response(200, request=httpx.Request("POST", url))
        assert auth.verify("tester@example.test", json["text"].split()[-1])
        return response

    monkeypatch.setattr(httpx, "post", send)
    auth = EmailCodeAuth(ResendNotificationService("test-key", "login@example.test"))
    auth.request_code("tester@example.test")


def test_brevo_code_delivery(monkeypatch):
    import httpx

    sent = []

    def send(url, *, headers, json, timeout):
        assert url == "https://api.brevo.com/v3/smtp/email"
        assert headers == {"api-key": "test-key"}
        assert json["sender"]["email"] == "verified@example.test"
        assert json["to"] == [{"email": "tester@example.test"}]
        sent.append(json)
        return httpx.Response(201, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", send)
    auth = EmailCodeAuth(BrevoNotificationService("test-key", "verified@example.test"))
    auth.request_code("tester@example.test")
    assert auth.verify("tester@example.test", sent[0]["textContent"].split()[-1])


def test_gmail_code_delivery_and_token_reuse(monkeypatch):
    import base64
    from email import policy
    from email.parser import BytesParser

    import httpx

    sent = []
    refreshes = []

    def post(url, *, timeout, data=None, headers=None, json=None):
        request = httpx.Request("POST", url)
        if url == "https://oauth2.googleapis.com/token":
            assert data["refresh_token"] == "refresh"
            refreshes.append(data)
            return httpx.Response(200, json={"access_token": "temporary", "expires_in": 3600}, request=request)
        assert url == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
        assert headers == {"Authorization": "Bearer temporary"}
        message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(json["raw"]))
        sent.append(message)
        return httpx.Response(200, request=request)

    monkeypatch.setattr(httpx, "post", post)
    auth = EmailCodeAuth(GmailNotificationService(client_id="client", client_secret="secret", refresh_token="refresh"))
    for recipient in ("first@example.test", "second@example.test"):
        auth.request_code(recipient)
        assert sent[-1]["To"] == recipient
        assert auth.verify(recipient, sent[-1].get_content().split()[-1])
    assert len(refreshes) == 1


def test_organizer_login_trims_edges_only():
    from backend.api.auth import OrganizerAuth

    mail = "org@example.test"
    auth = OrganizerAuth(mail, "  correct password  ")
    assert auth.login(" " + mail, " correct password ")
    assert auth.login(mail, "correct password")
    assert auth.login(mail, "correctpassword") is None
    assert auth.login(mail, "incorrect") is None
    assert OrganizerAuth(mail, "  ").login(mail, "  ") is None
