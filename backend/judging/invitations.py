"""Отметки организатора о приглашениях в локальном прототипе."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ReviewInvitation:
    id: str
    game_id: str
    block_id: str
    application_id: str
    judge_id: str
    sent_at: datetime
    confirmed_at: datetime | None = None
