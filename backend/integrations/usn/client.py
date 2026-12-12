"""Контракт USN и локальное хранение заявок и профилей для прототипа."""
from __future__ import annotations

import json
from pathlib import Path
from threading import RLock
from typing import Protocol

from backend.judging.invitations import ReviewInvitation
from backend.registration.models import Application, Competition, Profile, Role
from backend.integrations.usn.storage import LocalStorage
from pydantic import TypeAdapter

invitation_adapter = TypeAdapter(ReviewInvitation)


class USNClient(Protocol):
    def list_competitions(self) -> list[Competition]: ...
    def get_competition(self, competition_id: str) -> Competition: ...
    def list_applications(self, competition_id: str) -> list[Application]: ...
    def get_application(self, application_id: str) -> Application | None: ...
    def save_application(self, app: Application) -> Application: ...
    def get_profile(self, user_id: str) -> Profile | None: ...
    def save_profile(self, profile: Profile) -> Profile: ...
    def list_players(self, search: str = "") -> list[Profile]: ...


class LocalApplicationStore:
    """Хранит состояние кабинета с опциональным сохранением в SQLite."""

    def __init__(self):
        self.review_lock = RLock()
        self.review_invitations: dict[str, ReviewInvitation] = {}
        self._applications: dict[str, Application] = {}
        self._profiles: dict[str, Profile] = {}
        self.archives: dict[str, Competition] = {}
        self.approved_panels: dict[str, str] = {}
        self.storage: LocalStorage | None = None

    def enable_storage(self, path: Path) -> None:
        self.storage = LocalStorage(path)
        self._applications.update({key: Application.model_validate_json(value)
                                   for key, value in self.storage.read("application").items()})
        self._profiles.update({key: Profile.model_validate_json(value)
                               for key, value in self.storage.read("profile").items()})
        self.archives.update({key: Competition.model_validate_json(value)
                              for key, value in self.storage.read("archive").items()})
        self.review_invitations.update({key: invitation_adapter.validate_json(value)
                                         for key, value in self.storage.read("invitation").items()})
        self.approved_panels.update(self.storage.read("approved"))

    def save_approved_panel(self, competition_id: str, body: str) -> None:
        with self.review_lock:
            if self.storage is not None:
                self.storage.save(("approved", competition_id, body))
            self.approved_panels[competition_id] = body

    def save_invitations(self, invitations: list[ReviewInvitation], application: Application | None = None) -> None:
        with self.review_lock:
            records = [("invitation", item.id, invitation_adapter.dump_json(item).decode()) for item in invitations]
            if application is not None:
                records.append(("application", application.id, application.model_dump_json()))
            if self.storage is not None:
                self.storage.save(*records)
            self.review_invitations.update({item.id: item for item in invitations})
            if application is not None:
                self._applications[application.id] = application

    def add_archive(self, competition: Competition, applications: list[Application]) -> None:
        with self.review_lock:
            previous = self.archives.get(competition.id)
            if previous is not None and (previous.availability_blocks or not competition.availability_blocks):
                raise ValueError("Архив с таким листом расписания уже загружен.")
            if self.storage is not None:
                self.storage.save(("archive", competition.id, competition.model_dump_json()),
                                  *(("application", app.id, app.model_dump_json()) for app in applications))
            self._applications.update({app.id: app for app in applications})
            self.archives[competition.id] = competition

    def list_applications(self, competition_id: str) -> list[Application]:
        with self.review_lock:
            return [a for a in self._applications.values() if a.competition_id == competition_id]

    def list_external_applications(self, competition_id: str) -> list[Application]:
        return []

    def get_application(self, application_id: str) -> Application | None:
        return self._applications.get(application_id)

    def save_application(self, app: Application) -> Application:
        with self.review_lock:
            if self.storage is not None:
                self.storage.save(("application", app.id, app.model_dump_json()),
                                  ("profile", app.profile.user_id, app.profile.model_dump_json()))
            self._applications[app.id] = app
            self._profiles[app.profile.user_id] = app.profile
        return app

    def get_profile(self, user_id: str) -> Profile | None:
        return self._profiles.get(user_id)

    def save_profile(self, profile: Profile) -> Profile:
        with self.review_lock:
            if self.storage is not None:
                self.storage.save(("profile", profile.user_id, profile.model_dump_json()))
            self._profiles[profile.user_id] = profile
        return profile

    def list_players(self, search: str = "") -> list[Profile]:
        with self.review_lock:
            ids = {a.profile.user_id for a in self._applications.values()
                   if a.role == Role.PLAYER and a.status.value != "withdrawn"}
            query = search.strip().lower()
            return [p for uid, p in self._profiles.items() if uid in ids
                    and query in f"{p.last_name} {p.first_name} {p.city}".lower()]


class MockUSNClient(LocalApplicationStore):
    """In-memory имитация API USN. Данные — data/sample/competition_demo.json (синтетика)."""

    def __init__(self, sample_path: Path | None = None, *, review_demo: bool = False):
        path = sample_path or Path(__file__).resolve().parents[3] / "data" / "sample" / "competition_demo.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        self._competitions = {c["id"]: Competition(**c) for c in raw["competitions"]}
        super().__init__()
        if sample_path is None and review_demo:
            from backend.judging.review import REVIEW_ID, seed_review

            self._competitions[REVIEW_ID] = seed_review(self, self._competitions[REVIEW_ID])

    def list_competitions(self) -> list[Competition]:
        return [*self._competitions.values(), *self.archives.values()]

    def get_competition(self, competition_id: str) -> Competition:
        if competition_id in self.archives:
            return self.archives[competition_id]
        return self._competitions[competition_id]
