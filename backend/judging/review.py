"""Данные репетиции и расчёт коллегий на локальных заявках."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from backend.api.auth import EmailCodeAuth
from backend.judging.collegia import COMPOSITIONS, STRONG_SCORE, Collegium, JudgeCandidate, PanelProposal, propose_panel
from backend.judging.invitations import ReviewInvitation
from backend.registration.models import Application, ApplicationStatus, AvailabilityBlock, Competition, CompetitionFormat, Profile, Role, ScheduledGame

REVIEW_ID = "cup-challenge-classic"
SCENARIO = json.loads((Path(__file__).resolve().parents[2] / "data/sample/review_tournament.json").read_text(encoding="utf-8"))
PANEL = SCENARIO["panel_size"]
RESERVE = SCENARIO["reserve"]
COLLEGIA = (Collegium.HIRING, Collegium.SENDING, Collegium.OWNERSHIP)
INACTIVE = (ApplicationStatus.WITHDRAWN, ApplicationStatus.REJECTED)


def scores(judge_number):
    return {col: 3 - (judge_number + index) % 3 for index, col in enumerate(COLLEGIA)}


def seed_review(store, competition):
    blocks = [AvailabilityBlock(**item, parallel_duels=1, panel_size=PANEL, reserve=RESERVE) for item in SCENARIO["blocks"]]
    competition = competition.model_copy(update={
        "review_demo": True,
        "availability_blocks": blocks,
        "games": [ScheduledGame.model_validate(item) for item in SCENARIO["games"]],
        "days": sorted({block.start.date() for block in blocks}),
    })
    names = ("Алексей", "Борис", "Виктор", "Глеб", "Даниил", "Егор", "Илья", "Михаил", "Олег")
    surnames = ("Берестов", "Ветров", "Горин", "Долин", "Елисеев", "Лукин", "Миронов", "Рябов", "Соколов")
    now = competition.deadlines[Role.PLAYER]
    for number in range(1, 45):
        judge = number <= 36
        profile = Profile(
            user_id=f"review-{number}", email=f"review{number}@example.test",
            first_name=names[(number - 1) % 9], last_name=surnames[(number - 1) // 9],
            country="Россия", city=("Дубна", "Тверь", "Казань")[number % 3],
            club=f"Клуб «Диалог {number % 5 + 1}»", company="Учебная компания «Вектор»",
            position="Руководитель проекта", telegram=f"@demo_usn_{number}",
        )
        if judge:
            regular_blocks = [block.id for index, block in enumerate(blocks[:-1])
                              if ((number - 1 - index * 5) % 36) < 14]
            if number <= 7:
                regular_blocks.append(SCENARIO["deficit_block"])
        else:
            regular_blocks = []
        expert_scores = scores(number) if judge else {}
        if 1 <= number <= 7:
            # В демофинале видно, что у «Отправляющих» мало судей с высокими оценками.
            expert_scores[Collegium.SENDING] = 2 if number <= 2 else 1
        store.save_application(Application(
            id=f"review-{number}", competition_id=competition.id, role=Role.VOTER if judge else Role.PLAYER,
            profile=profile, availability_block_ids=regular_blocks,
            judge_scores=expert_scores,
            status=ApplicationStatus.CONFIRMED if judge or number % 2 else ApplicationStatus.RECEIVED,
            created_at=now, updated_at=now, consents={"rules": True, "pd": True, "media": True},
        ))
    for kind, first_name, last_name, city, club, position in (
        ("player", "Анна", "Воронцова", "Дубна", "Переговорная практика", "Менеджер проектов"),
        ("judge", "Сергей", "Лавров", "Тверь", "Деловой диалог", "Руководитель отдела обучения"),
    ):
        email = f"{kind}@usn.example.test"
        store.save_profile(Profile(
            user_id=EmailCodeAuth.user_id(email), email=email, first_name=first_name,
            last_name=last_name, country="Россия", city=city, club=club, position=position,
            company="Учебная компания «Маяк»", phone="+7 000 000-00-00",
            telegram=f"@usn_demo_{kind}", vk=f"https://example.test/{kind}",
            intro=f"{first_name} {last_name}",
        ))
    return competition


@dataclass(frozen=True)
class ReviewGame:
    id: str
    title: str
    start: datetime
    end: datetime
    block_id: str
    panel_size: int
    reserve: int
    player_clubs: set[str]

    def overlaps(self, other: ReviewGame) -> bool:
        return self.start < other.end and other.start < self.end



def review_games(competition: Competition) -> list[ReviewGame]:
    default_size = 5 if competition.format == CompetitionFormat.EXPRESS else 9
    games = []
    for game in competition.games:
        if game.end is None or game.end <= game.start:
            continue
        blocks = [block for block in competition.availability_blocks
                  if (game.block_id is None or game.block_id == block.id)
                  and block.start <= game.start and game.end <= block.end]
        if len(blocks) != 1:
            continue
        block = blocks[0]
        games.append(ReviewGame(game.id, game.title or "Поединок", game.start, game.end, block.id,
                                game.panel_size or block.panel_size or default_size,
                                game.reserve if game.reserve is not None else block.reserve or 0,
                                game.player_clubs))
    return games

def assigned_judges(plan: PanelProposal) -> set[str]:
    return {assignment.judge_id for assignment in plan.assignments} | set(plan.reserve)


def schedule_panels(
    games: list[ReviewGame], judges: dict[str, JudgeCandidate], slots: dict[str, set[str]],
) -> dict[str, PanelProposal]:
    """Reserve the time of every judge in a proposed panel, including the common reserve."""
    scheduled = []
    plans = {}
    for game in sorted(games, key=lambda item: (item.start, item.id)):
        busy = {judge_id for other, ids in scheduled if game.overlaps(other) for judge_id in ids}
        pool = [judge for judge_id, judge in judges.items() if judge_id not in busy and game.block_id in slots[judge_id]]
        proposal = propose_panel(pool, game.panel_size, game.reserve, game.player_clubs)
        plans[game.id] = proposal
        scheduled.append((game, assigned_judges(proposal)))
    return plans


def registration_balance(blocks: list[AvailabilityBlock], applications: dict[str, Application],
                         slots: dict[str, set[str]], games: list[ReviewGame]):
    """Count judges with strong ratings in each collegium while registration is open."""
    result = []
    for block in blocks:
        block_id = block.id
        block_games = [game for game in games if game.block_id == block_id]
        if not block_games:
            continue
        available = [app.judge_scores for judge_id, app in applications.items() if block_id in slots[judge_id]]
        for game in block_games:
            colleges = {
                college: {
                    "strong": sum(scores.get(college, 0) >= STRONG_SCORE for scores in available),
                    "needed": seats,
                }
                for college, seats in COMPOSITIONS[game.panel_size].items()
            }
            unique_strong = sum(any(scores.get(college, 0) >= STRONG_SCORE for college in colleges)
                                for scores in available)
            result.append({"game_id": game.id, "block_id": block_id, "title": game.title,
                           "start": game.start, "end": game.end, "colleges": colleges,
                           "strong_judges": unique_strong, "needed_judges": game.panel_size,
                           "unrated": sum(not any(scores.get(college, 0) > 0 for college in colleges)
                                          for scores in available)})
    return result


def review_state(competition: Competition, entries: list[Application], invitations: tuple[ReviewInvitation, ...] = ()):
    games = review_games(competition)
    game_blocks = {game.id: game.block_id for game in games}
    applications_by_id = {entry.id: entry for entry in entries if entry.role == Role.VOTER and entry.status not in INACTIVE}
    invitations = tuple(invitation for invitation in invitations
                        if invitation.application_id in applications_by_id
                        and game_blocks.get(invitation.game_id) == invitation.block_id)
    pending = [invitation for invitation in invitations if invitation.confirmed_at is None]
    pending_slots = {(invitation.block_id, invitation.application_id) for invitation in pending}
    confirmed_slots: dict[str, set[str]] = {}
    for invitation in invitations:
        if invitation.confirmed_at is not None and invitation.application_id.startswith("usn-"):
            confirmed_slots.setdefault(invitation.application_id, set()).add(invitation.block_id)
    applications, judges = {}, {}
    availability_only = competition.id.startswith("archive-") and not any(
        entry.judge_scores for entry in entries if entry.role == Role.VOTER)
    for application in applications_by_id.values():
        judge = candidate(application, competition.review_demo)
        judge.availability_only = availability_only
        applications[judge.judge_id] = application
        judges[judge.judge_id] = judge
    slots = {judge_id: set(app.availability_block_ids) | confirmed_slots.get(app.id, set())
             for judge_id, app in applications.items()}
    blocks = {block.id: block for block in competition.availability_blocks}
    proposals = schedule_panels(games, judges, slots)
    assigned = {game_id: assigned_judges(plan) for game_id, plan in proposals.items()}
    plans, issues = [], []
    for game in games:
        plan = proposals[game.id]
        busy = {judge_id for other in games if other.id != game.id and game.overlaps(other)
                for judge_id in assigned[other.id]}
        free = {judge_id: judge for judge_id, judge in judges.items() if judge_id not in busy}
        available = {judge_id for judge_id in free if game.block_id in slots[judge_id]}
        ratings = {judge_id: judges[judge_id].scores for judge_id in available | assigned[game.id]}
        block = blocks[game.block_id]
        plans.append({"id": game.id, "title": game.title, "start": game.start.isoformat().replace("+00:00", "Z"),
                      "end": game.end.isoformat().replace("+00:00", "Z"), "block_id": game.block_id,
                      "block_start": block.start, "block_end": block.end, "proposal": plan,
                      "complete": plan.complete, "judge_scores": ratings,
                      "reserve_scores": {key: ratings[key] for key in plan.reserve}})
        pending_count = sum(invitation.block_id == game.block_id for invitation in pending)
        if plan.complete and not plan.reserve_missing:
            if any(invitation.game_id == game.id for invitation in pending):
                issues.append({"game_id": game.id, "block_id": game.block_id, "needed": 0, "reserve_needed": 0,
                               "suggestions": [], "can_resolve": False, "pending_count": pending_count})
            continue

        extras = {judge_id for judge_id in free if judge_id not in available and slots[judge_id]
                  and applications[judge_id].status == ApplicationStatus.CONFIRMED}
        proposed = propose_panel([judge for judge_id, judge in free.items() if judge_id in available | extras],
                                 game.panel_size, game.reserve, game.player_clubs, preferred_ids=available)
        suggestions = [
            {"id": applications[assignment.judge_id].id, "label": assignment.judge_id, "reserve": False,
             "collegium": assignment.collegium, "score": assignment.score}
            for assignment in proposed.assignments if assignment.judge_id in extras
        ] + [
            {"id": applications[judge_id].id, "label": judge_id, "reserve": True}
            for judge_id in proposed.reserve if judge_id in extras
        ]
        target = proposed
        preserves_other_games = True
        if suggestions and any(first.id != second.id and first.overlaps(second)
                               for first in games if first.block_id == game.block_id for second in games):
            added = {item["label"] for item in suggestions}
            trial_slots = {judge_id: selected | {game.block_id} if judge_id in added else selected
                           for judge_id, selected in slots.items()}
            trial = schedule_panels(games, judges, trial_slots)
            target = trial[game.id]
            preserves_other_games = all(
                sum(trial[key].missing.values()) + trial[key].reserve_missing
                <= sum(original.missing.values()) + original.reserve_missing
                for key, original in proposals.items() if key != game.id
            )
        can_resolve = target.complete and not target.reserve_missing and bool(suggestions) and preserves_other_games
        unrated = 0 if availability_only else sum(not any(judges[judge_id].scores.get(college, 0) for college in COMPOSITIONS[game.panel_size])
                      for judge_id in available)
        remaining = {
            "needed": sum(target.missing.values()),
            "reserve_needed": target.reserve_missing,
        }
        issues.append({"game_id": game.id, "block_id": game.block_id, "needed": sum(plan.missing.values()),
                       "reserve_needed": plan.reserve_missing, "pending_count": pending_count,
                       "unrated": unrated,
                       "remaining_if_confirmed": remaining if suggestions else None,
                       "suggestions": [item for item in suggestions if (game.block_id, item["id"]) not in pending_slots],
                       "can_resolve": can_resolve})

    return {"availability_only": availability_only, "plans": plans, "issues": issues,
            "schedule": competition.games,
            "unplanned_games": [game.id for game in competition.games if game.id not in game_blocks],
            "panel_size": max((game.panel_size for game in games), default=0),
            "reserve": max((game.reserve for game in games), default=0),
            "judges": {judge_id: app.id for judge_id, app in applications.items()}, "invitations": invitations,
            "registration_balance": registration_balance(competition.availability_blocks, applications, slots, games), "strong_score": STRONG_SCORE}


def candidate(application: Application, demo: bool):
    number = application.id.removeprefix("review-") if application.id.startswith("review-") else ""
    if demo and number.isdecimal():
        label = f"JUDGE_{int(number):03d}"
    elif not demo and application.profile.user_id.startswith("JUDGE_") and application.profile.user_id[6:].isdigit():
        label = application.profile.user_id
    else:
        label = f"JUDGE_{application.id}"
    ratings = {col: application.judge_scores[col] for col in Collegium if col in application.judge_scores}
    if demo and not ratings:
        ratings = {col: 2 for col in COLLEGIA}
    return JudgeCandidate(judge_id=label, scores=ratings, club=application.profile.club)
