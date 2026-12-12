"""Чтение каталога, расписания и заявок USN по HTTP."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, time, timezone
import json
from pathlib import Path
from typing import Any

import httpx

from backend.registration.models import (
    Application, ApplicationStatus, AvailabilityBlock, Competition, CompetitionFormat, Profile, Role, ScheduledGame,
)
from backend.judging.collegia import Collegium

from .client import LocalApplicationStore


class USNReadError(Exception):
    """Стенд не ответил или вернул данные, которые нельзя преобразовать."""


FORMATS = {"classic": CompetitionFormat.CLASSIC, "quick": CompetitionFormat.EXPRESS, "team": CompetitionFormat.TEAM}
STATUSES = {"pending": ApplicationStatus.RECEIVED, "approved": ApplicationStatus.CONFIRMED,
            "rejected": ApplicationStatus.REJECTED, "withdrawn": ApplicationStatus.WITHDRAWN}
RATING_KEYS = {college.value for college in Collegium}


def _items(payload: Any) -> list[dict]:
    if isinstance(payload, dict):
        payload = payload.get("results", payload.get("items"))
    if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
        raise ValueError("Expected a list of objects")
    return payload


def _day(item: dict) -> date:
    return date.fromisoformat(item["date"])


def _instant(value: str, day: date) -> datetime:
    return datetime.combine(day, time.fromisoformat(value), tzinfo=timezone.utc)


def _competition(item: dict) -> Competition:
    format_code = item["competition_type"]
    days = _items(item["days"])
    return Competition(
        id=str(item["id"]),
        title=item["name"],
        format=FORMATS[format_code],
        open_roles={role: item[f"{role.value}_entry_open"] for role in Role},
        deadlines={},
        days=sorted({_day(day) for day in days}),
    )


def _schedule(item: dict) -> list[ScheduledGame]:
    games = []
    for day in _items(item["days"]):
        for entry in _items(day["schedule_items"]):
            game = entry["game"]
            if game is None:
                continue
            kind = FORMATS.get(game.get("competition_type") or entry.get("competition_type"))
            games.append(ScheduledGame(
                id=str(game["id"]),
                start=_instant(entry["start_time"], _day(day)),
                end=_instant(entry["end_time"], _day(day)),
                title=entry.get("round_name") or entry.get("tournament_stage"),
                panel_size=game.get("panel_size") if game.get("panel_size") is not None
                else (5 if kind == CompetitionFormat.EXPRESS else 9 if kind else None),
                reserve=game.get("reserve_size"),
            ))
    return sorted(games, key=lambda game: game.start)


def _slot(item: dict, games: list[ScheduledGame]) -> AvailabilityBlock:
    day = date.fromisoformat(item["slot_day"])
    start = _instant(item["start_time"], day)
    end = _instant(item["end_time"], day)
    if end <= start:
        raise ValueError("Invalid time slot interval")
    titles = dict.fromkeys(game.title for game in games if game.title and
                           game.start < end and (game.start >= start or (game.end and game.end > start)))
    return AvailabilityBlock(
        id=str(item["id"]), start=start, end=end,
        title=item.get("title") or ", ".join(titles) or "Блок доступности",
        max_voters=item.get("max_voters"), assigned=item.get("assigned"), available=item.get("available"),
    )


class HttpUSNClient(LocalApplicationStore):
    def __init__(self, base_url: str, user: str, password: str, *, transport: httpx.BaseTransport | None = None,
                 ratings_path: Path | None = None, classic_reserve: int = 3, express_reserve: int = 1):
        super().__init__()
        if not base_url or bool(user) != bool(password):
            raise ValueError("Для USN_MODE=http задайте USN_API_URL и, при необходимости, пару логин/пароль API")
        url = httpx.URL(base_url)
        if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
            raise ValueError("USN_API_URL должен быть HTTPS-адресом API без логина, пароля и параметров")
        self._http_options = {
            "base_url": base_url.rstrip("/") + "/", "auth": (user, password) if user else None,
            "timeout": httpx.Timeout(15.0, connect=5.0), "transport": transport,
        }
        if min(classic_reserve, express_reserve) < 0:
            raise ValueError("Размер резерва не может быть отрицательным")
        self._classic_reserve = classic_reserve
        self._express_reserve = express_reserve
        self._ratings = {}
        if ratings_path is not None:
            data = json.loads(ratings_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("USN_RATINGS_PATH: ожидается JSON-объект с ID и оценками судей")
            for user_id, scores in data.items():
                if not user_id.isdecimal() or not isinstance(scores, dict) or any(
                    key not in RATING_KEYS or type(value) not in (int, float) or not 1 <= value <= 3
                    for key, value in scores.items()
                ):
                    raise ValueError("USN_RATINGS_PATH: ожидаются ID судей и оценки от 1 до 3 по коллегиям")
                self._ratings[user_id] = scores

    @staticmethod
    def _get(http: httpx.Client, path: str, *, params: dict | None = None, missing_id: str | None = None):
        try:
            try:
                response = http.get(path, params=params)
            except httpx.TimeoutException:
                response = http.get(path, params=params)
            if response.status_code == 404 and missing_id is not None:
                raise KeyError(missing_id)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise USNReadError("Не удалось получить данные тестового стенда USN") from error

    def _catalog(self, http: httpx.Client) -> Iterator[dict]:
        page = 1
        count = 0
        try:
            while True:
                payload = self._get(http, "competitions/", params={"page": page})
                rows = _items(payload)
                yield from rows
                count += len(rows)
                if not rows or not isinstance(payload, dict) or count >= payload["total_count"]:
                    return
                if payload["page"] != page:
                    raise ValueError("Unexpected catalog page")
                page += 1
        except (KeyError, ValueError, TypeError) as error:
            raise USNReadError("Стенд USN вернул неожиданный формат списка соревнований") from error

    def list_competitions(self) -> list[Competition]:
        with httpx.Client(**self._http_options) as http:
            try:
                catalog = [_competition(item) for item in self._catalog(http)]
                return [*catalog, *self.archives.values()]
            except (KeyError, ValueError, TypeError) as error:
                raise USNReadError("Стенд USN вернул неожиданный формат списка соревнований") from error

    def list_external_applications(self, competition_id: str) -> list[Application]:
        if not competition_id.isascii() or not competition_id.isdecimal():
            return []
        with httpx.Client(**self._http_options) as http:
            payload = self._get(http, "applications/list/", params={"competition_id": competition_id})
        try:
            entries = []
            for item in _items(payload):
                if str(item["competition_id"]) != competition_id:
                    continue
                user_id = str(item["user_id"])
                created = datetime.fromisoformat(item["created_at"])
                slots = item.get("time_slot_ids")
                if slots is None:
                    slots = [item["time_slot_id"]] if item.get("time_slot_id") is not None else []
                entries.append(Application(
                    id="usn-" + str(item["id"]), competition_id=competition_id, role=Role(item["role"]),
                    profile=Profile(user_id="usn-" + user_id, email="", last_name=f"Участник USN №{user_id}"),
                    judge_scores=self._ratings.get(user_id, {}) if item["role"] == Role.VOTER else {},
                    status=STATUSES[item["status"]], availability_block_ids=list(dict.fromkeys(map(str, slots))),
                    created_at=created, updated_at=datetime.fromisoformat(item["reviewed_at"]) if item.get("reviewed_at") else created,
                ))
            return entries
        except (KeyError, ValueError, TypeError) as error:
            raise USNReadError("Стенд USN вернул неожиданный формат заявок") from error

    def get_competition(self, competition_id: str) -> Competition:
        if competition_id in self.archives:
            return self.archives[competition_id]
        if not competition_id.isascii() or not competition_id.isdecimal():
            raise KeyError(competition_id)
        with httpx.Client(**self._http_options) as http:
            detail = self._get(http, f"competitions/{competition_id}/", missing_id=competition_id)
            catalog_item = next((item for item in self._catalog(http) if str(item.get("id")) == competition_id), None)
            if catalog_item is None:
                raise USNReadError("Соревнование отсутствует в списке USN: доступность ролей неизвестна")
            slots = self._get(http, "time-slots/", params={"competition_id": competition_id})
        try:
            competition = _competition({**catalog_item, **detail})
            games = _schedule(detail)
            for game in games:
                if game.panel_size is None:
                    game.panel_size = 5 if competition.format == CompetitionFormat.EXPRESS else 9
                if game.reserve is None:
                    game.reserve = self._express_reserve if game.panel_size == 5 else self._classic_reserve
            blocks = sorted(
                (_slot(item, games) for item in _items(slots) if item["is_active"]),
                key=lambda block: block.start,
            )
            return competition.model_copy(update={"availability_blocks": blocks, "games": games})
        except (KeyError, ValueError, TypeError, AttributeError) as error:
            raise USNReadError("Стенд USN вернул неожиданный формат карточки или слотов") from error
