"""Подбор судейских коллегий (ИИ-помощник, задача «А»).

Детерминированный алгоритм (ADR-0002): баллы экспертов 1–3 по коллегиям
(среднее двух экспертов, H-03) + доступность + составы по правилам 9.7/9.9 +
конфликт интересов по клубу. LLM здесь не участвует — только объясняет (ai_advisor).

Подбирает основной состав и общий резерв для одного поединка.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class Collegium(str, Enum):
    HIRING = "hiring"          # «Нанимающиеся на работу»
    SENDING = "sending"        # «Отправляющие на переговоры»
    OWNERSHIP = "ownership"    # «Доверяющие собственность»
    # Экспресс: одна коллегия «Отправляющие на переговоры», но балл берётся из столбца
    # «отправляющий на жёсткие переговоры» — способность судить экспресс-поединки (заказчик, 10.11).
    EXPRESS = "express"


# Составы задаёт регламент соревнования (организатор), ИИ их НЕ сокращает (заказчик, 10.11):
# классика/командный — 9 = 3/3/3 (по правилам допустимо 7 = 2/3/2, если так задано на турнир);
# экспресс — 5 судей.
COMPOSITIONS = {
    9: {Collegium.HIRING: 3, Collegium.SENDING: 3, Collegium.OWNERSHIP: 3},
    7: {Collegium.HIRING: 2, Collegium.SENDING: 3, Collegium.OWNERSHIP: 2},
    5: {Collegium.EXPRESS: 5},
}

# Принадлежность к USN конфликтом интересов не считается (ТЗ 6.1.3).
NEUTRAL_CLUBS = ("usn", "универсальная школа переговоров")
STRONG_SCORE = 2


def is_conflict(judge_club: str, player_clubs: set[str]) -> bool:
    """Конфликт интересов: судья из той же школы/клуба, что игрок.

    Связка «тренер–ученик» определяется по названию школы (заказчик, 10.11),
    поэтому покрывается тем же правилом.
    """
    club = judge_club.strip().lower()
    if not club or any(n in club for n in NEUTRAL_CLUBS):
        return False
    return club in {c.strip().lower() for c in player_clubs if c}


class JudgeCandidate(BaseModel):
    judge_id: str                         # обезличенный ID (JUDGE_xxx)
    # Средний балл двух экспертов (ОС и КС), 1–3; если оценка есть у одного — берём её
    # (правило объединения выбрала команда, заказчик 10.11: «решать вам»).
    scores: dict[Collegium, float]
    club: str = ""
    availability_only: bool = False


class Assignment(BaseModel):
    judge_id: str
    collegium: Collegium
    score: float | None
    reasons: list[str] = Field(default_factory=list)


class PanelProposal(BaseModel):
    panel_size: int
    assignments: list[Assignment]
    reserve: list[str]
    reserve_size: int = 0
    missing: dict[Collegium, int]         # сколько не хватает по коллегиям

    @property
    def complete(self) -> bool:
        return not any(self.missing.values())

    @property
    def reserve_missing(self) -> int:
        return max(0, self.reserve_size - len(self.reserve))


def propose_panel(
    candidates: list[JudgeCandidate],
    panel_size: int = 9,
    reserve_size: int = 3,
    conflict_clubs: set[str] | None = None,
    *,
    preferred_ids: set[str] | None = None,
) -> PanelProposal:
    """Fill the most seats first, then favor qualified common reserve and stronger assignments."""
    composition = COMPOSITIONS[panel_size]
    colleges = tuple(composition)
    pool = {
        judge.judge_id: judge for judge in sorted(candidates, key=lambda judge: judge.judge_id)
        if not is_conflict(judge.club, conflict_clubs or set())
    }
    surplus = {
        college: sum(judge.scores.get(college, 0) >= STRONG_SCORE for judge in pool.values()) - seats
        for college, seats in composition.items()
    }
    preferred = preferred_ids or set()
    limits = (*composition.values(), reserve_size)
    reserve_index = len(colleges)

    # Each state records how many seats are filled in each group. A judge can fill one seat.
    # For the same capacities, keep incumbents during remediation, then compare assignment quality.
    states = {(0,) * len(limits): ((0, 0.0, 0, 0.0), ())}
    for judge in pool.values():
        scores = [judge.scores.get(college, 0.0) for college in colleges]
        strengths = sum(score >= STRONG_SCORE for score in scores)
        choices = [(i, (int(judge.judge_id in preferred), score, -strengths, 0.0))
                   for i, score in enumerate(scores) if score > 0 or judge.availability_only]
        if judge.availability_only or all(score > 0 for score in scores):
            choices.append((reserve_index, (int(judge.judge_id in preferred), 0.0, 0, min(scores))))
        next_states = states.copy()
        for count, (quality, picks) in states.items():
            for index, delta in choices:
                if count[index] == limits[index]:
                    continue
                updated = (*count[:index], count[index] + 1, *count[index + 1:])
                updated_quality = tuple(a + b for a, b in zip(quality, delta))
                current = next_states.get(updated)
                if current is None or updated_quality > current[0]:
                    next_states[updated] = (updated_quality, (*picks, (judge, index)))
        states = next_states

    best_count = max(states, key=lambda count: (sum(count[:-1]), count[-1], states[count][0]))
    assignments, reserve = [], []
    for judge, index in states[best_count][1]:
        if index == reserve_index:
            reserve.append(judge.judge_id)
            continue
        college = colleges[index]
        if judge.availability_only:
            assignments.append(Assignment(judge_id=judge.judge_id, collegium=college, score=None,
                                          reasons=["Доступен в это время, подбор без учёта баллов"]))
            continue
        score = judge.scores[college]
        best_score = max(judge.scores.get(key, 0) for key in colleges)
        reasons = [f"балл {score:.1f} в коллегии"]
        if score == best_score:
            reasons.append("это одна из его сильнейших коллегий")
        else:
            reasons.append("это назначение помогает заполнить состав с учётом других кандидатов")
        if score >= STRONG_SCORE and any(
            judge.scores.get(other, 0) >= STRONG_SCORE and surplus[other] > surplus[college] for other in colleges
        ):
            reasons.append("в этой коллегии меньше сильных кандидатов относительно числа мест")
        assignments.append(Assignment(judge_id=judge.judge_id, collegium=college, score=score, reasons=reasons))

    missing = {college: limit - filled for college, limit, filled in zip(colleges, limits, best_count)}
    return PanelProposal(
        panel_size=panel_size, assignments=assignments, reserve=reserve, missing=missing, reserve_size=reserve_size,
    )
