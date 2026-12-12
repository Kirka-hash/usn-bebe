"""Одноразовые коды входа участников и сессии организатора."""
from __future__ import annotations

import secrets
import uuid
import re
from dataclasses import dataclass
from threading import Lock
from time import monotonic

from backend.notifications.service import NotificationService


EMAIL_PATTERN = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~\-]+@[A-Za-z0-9.-]+\.[A-Za-z0-9-]+")


class CodeRequestCooldown(Exception):
    pass


@dataclass
class LoginCode:
    value: str
    requested_at: float
    expires_at: float
    attempts: int = 0


class EmailCodeAuth:
    def __init__(self, notifier: NotificationService):
        self.notifier = notifier
        self._codes: dict[str, LoginCode] = {}
        self._sessions: dict[str, str] = {}
        self._code_lock = Lock()

    def request_code(self, email: str) -> None:
        email = email.strip().lower()
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            raise ValueError("Invalid email")
        now = monotonic()
        with self._code_lock:
            self._codes = {key: value for key, value in self._codes.items() if value.expires_at > now}
            current = self._codes.get(email)
            if current and now - current.requested_at < 60:
                raise CodeRequestCooldown
            code = LoginCode(f"{secrets.randbelow(10**6):06d}", now, now + 600)
            self._codes[email] = code
        try:
            self.notifier.send(email, "Код входа USN", f"Ваш код: {code.value}")
        except Exception:
            with self._code_lock:
                if self._codes.get(email) is code:
                    if current is None:
                        self._codes.pop(email, None)
                    else:
                        self._codes[email] = current
            raise

    def verify(self, email: str, code: str) -> str | None:
        email = email.strip().lower()
        with self._code_lock:
            pending = self._codes.get(email)
            if not pending or pending.expires_at <= monotonic() or pending.attempts >= 5:
                return None
            if not secrets.compare_digest(pending.value.encode(), code.strip().encode()):
                pending.attempts += 1
                return None
            del self._codes[email]
        return self.start_session(email)

    def start_session(self, email: str) -> str:
        token = secrets.token_urlsafe(24)
        self._sessions[token] = email.lower()
        return token

    def user_email(self, token: str) -> str | None:
        return self._sessions.get(token)

    def logout(self, token: str) -> None:
        self._sessions.pop(token, None)

    @staticmethod
    def user_id(email: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"usn-email:{email.strip().lower()}"))


class OrganizerAuth:
    """Отдельные сессии организатора для прототипа."""

    def __init__(self, email: str, password: str):
        self.email = email.strip().lower()
        self._password = password.strip().encode()
        self._sessions: set[str] = set()

    def login(self, email: str, password: str) -> str | None:
        if not self._password or email.strip().lower() != self.email:
            return None
        if not secrets.compare_digest(password.strip().encode(), self._password):
            return None
        token = secrets.token_urlsafe(32)
        self._sessions.add(token)
        return token

    def accepts(self, token: str) -> bool:
        return token in self._sessions

    def logout(self, token: str) -> None:
        self._sessions.discard(token)
