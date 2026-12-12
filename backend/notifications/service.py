"""Доставка кода входа через SMTP и локальный тестовый канал."""
from __future__ import annotations

import logging
import base64
import os
import smtplib
import ssl
from collections import deque
from email.message import EmailMessage
from threading import Lock
from time import monotonic
from typing import Protocol

import httpx

log = logging.getLogger("notifications")


class NotificationService(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


class NotificationDeliveryError(Exception):
    pass


class UnavailableNotificationService:
    def send(self, to: str, subject: str, body: str) -> None:
        raise NotificationDeliveryError("Почтовый сервер не настроен")


class GmailNotificationService:
    def __init__(self, *, client_id: str, client_secret: str, refresh_token: str):
        if not all((client_id, client_secret, refresh_token)):
            raise ValueError("Для Gmail нужны client_id, client_secret и refresh_token")
        self._refresh_data = {
            "client_id": client_id, "client_secret": client_secret,
            "refresh_token": refresh_token, "grant_type": "refresh_token",
        }
        self._lock = Lock()
        self._token = ""
        self._expires = 0.0

    def _access_token(self) -> str:
        with self._lock:
            if self._expires <= monotonic():
                response = httpx.post("https://oauth2.googleapis.com/token", data=self._refresh_data, timeout=8)
                response.raise_for_status()
                data = response.json()
                self._token = data["access_token"]
                self._expires = monotonic() + max(0, int(data["expires_in"]) - 60)
            return self._token

    def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        try:
            token = self._access_token()
            response = httpx.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                headers={"Authorization": f"Bearer {token}"},
                json={"raw": base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")},
                timeout=8,
            )
            if response.status_code == 401:
                with self._lock:
                    if self._token == token:
                        self._expires = 0
            response.raise_for_status()
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise NotificationDeliveryError("Ошибка доставки") from exc


class ResendNotificationService:
    def __init__(self, api_key: str, sender: str):
        if not sender:
            raise ValueError("Для Resend задайте USN_RESEND_FROM")
        self.api_key = api_key
        self.sender = sender

    def send(self, to: str, subject: str, body: str) -> None:
        try:
            response = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"from": self.sender, "to": [to], "subject": subject, "text": body},
                timeout=8,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise NotificationDeliveryError("Ошибка доставки") from exc


class BrevoNotificationService:
    def __init__(self, api_key: str, sender: str):
        if not sender:
            raise ValueError("Для Brevo задайте USN_BREVO_FROM")
        self.api_key = api_key
        self.sender = sender

    def send(self, to: str, subject: str, body: str) -> None:
        try:
            response = httpx.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": self.api_key},
                json={
                    "sender": {"email": self.sender, "name": "USN"},
                    "to": [{"email": to}],
                    "subject": subject,
                    "textContent": body,
                },
                timeout=8,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise NotificationDeliveryError("Ошибка доставки") from exc


class SmtpNotificationService:
    def __init__(self, host: str, port: int, sender: str, user: str, password: str, tls: str):
        if not sender or tls not in {"starttls", "implicit"} or bool(user) != bool(password):
            raise ValueError("Проверьте USN_SMTP_FROM, USN_SMTP_TLS и пару логин/пароль SMTP")
        self.host, self.port, self.sender = host, port, sender
        self.user, self.password, self.tls = user, password, tls

    def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        context = ssl.create_default_context()
        try:
            server = (smtplib.SMTP_SSL(self.host, self.port, timeout=8, context=context)
                      if self.tls == "implicit" else smtplib.SMTP(self.host, self.port, timeout=8))
            with server:
                if self.tls == "starttls":
                    server.starttls(context=context)
                if self.user:
                    server.login(self.user, self.password)
                server.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise NotificationDeliveryError("Ошибка доставки") from exc


class LogNotificationService:
    """ЗАГЛУШКА: пишет сообщения в лог вместо отправки."""

    def __init__(self):
        self.sent: deque[tuple[str, str, str]] = deque(maxlen=100)

    def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))
        if os.getenv("USN_MODE", "mock") in {"mock", "http"}:
            log.warning("DEMO email to %s: %s — %s", to, subject, body)
        else:
            log.info("notify %s: %s", to, subject)
