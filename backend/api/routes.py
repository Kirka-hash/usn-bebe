"""REST-эндпоинты для веб-интерфейса (экраны U1–U9 участника и O1–O5 организатора)."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import json
from hashlib import sha256
from io import BytesIO
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend.integrations.usn.client import LocalApplicationStore, MockUSNClient
from backend.notifications.service import NotificationDeliveryError, LogNotificationService
from backend.judging.availability import availability_map
from backend.judging.collegia import JudgeCandidate, propose_panel
from backend.ai_advisor.explainer import deficit_options, explain
from backend.registration.models import ApplicationIn, ApplicationStatus, Competition, Profile, Role
from backend.registration.rules import RuleViolation, role_unavailable_reason

from .auth import CodeRequestCooldown
from .deps import auth, organizer_auth, registration, usn

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok"}


# ---- Вход (U2) ----
class EmailIn(BaseModel):
    email: str


DEMO_EMAIL_SUFFIX = "@demo-participant.usn.example.test"


class DemoLoginIn(BaseModel):
    kind: Literal["player", "judge"]


class CodeIn(EmailIn):
    code: str


@router.post("/auth/request-code")
def request_code(body: EmailIn):
    if body.email.strip().lower().endswith(DEMO_EMAIL_SUFFIX):
        raise HTTPException(400, "Для демопрофиля используйте вход без кода")
    try:
        auth.request_code(body.email)
    except ValueError as exc:
        raise HTTPException(422, "Введите корректный email") from exc
    except NotificationDeliveryError as exc:
        raise HTTPException(503, "Не удалось отправить код. Попробуйте позже.") from exc
    except CodeRequestCooldown as exc:
        raise HTTPException(429, "Подождите минуту перед повторным запросом кода.") from exc
    channel = "log" if isinstance(auth.notifier, LogNotificationService) else "email"
    return {"sent": True, "channel": channel}


@router.post("/auth/verify")
def verify(body: CodeIn):
    token = auth.verify(body.email, body.code)
    if not token:
        raise HTTPException(401, "Код неверный или больше не действует. При необходимости запросите новый.")
    return {"token": token, "user_id": auth.user_id(body.email)}


@router.post("/auth/demo")
def demo_login(body: DemoLoginIn):
    from backend.config import settings

    if not (settings.review_demo and settings.usn_mode == "mock" and isinstance(usn, MockUSNClient)):
        raise HTTPException(404, "Демо-вход недоступен")
    template = usn.get_profile(auth.user_id(f"{body.kind}@usn.example.test"))
    if template is None:
        raise HTTPException(404, "Демопрофиль недоступен")
    email = f"{body.kind}-{uuid4().hex}{DEMO_EMAIL_SUFFIX}"
    user_id = auth.user_id(email)
    profile = usn.save_profile(template.model_copy(update={"email": email, "user_id": user_id}))
    return {"token": auth.start_session(email), "user_id": user_id, "profile": profile}


def bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    return token if scheme.lower() == "bearer" else ""


def current_identity(authorization: str | None = Header(default=None)) -> tuple[str, str]:
    token = bearer(authorization)
    email = auth.user_email(token)
    if not email:
        raise HTTPException(401, "Сначала войдите по email")
    return auth.user_id(email), email


@router.post("/auth/logout")
def logout(authorization: str | None = Header(default=None)):
    auth.logout(bearer(authorization))
    return {"ok": True}


def require_owner(user_id: str, identity: tuple[str, str]) -> None:
    if user_id != identity[0]:
        raise HTTPException(403, "Доступны только ваши данные")


@router.get("/auth/me")
def me(authorization: str | None = Header(default=None)):
    user_id, email = current_identity(authorization)
    return {"user_id": user_id, "email": email, "profile": usn.get_profile(user_id)}


@router.put("/users/me/profile")
def save_profile(profile: Profile, authorization: str | None = Header(default=None)):
    user_id, email = current_identity(authorization)
    return usn.save_profile(profile.model_copy(update={"user_id": user_id, "email": email}))


# ---- Участник (U1, U3, U4, U7, U8) ----
@router.get("/competitions")
def competitions():
    """U1: только турниры, где открыта хотя бы одна роль."""
    return [c for c in usn.list_competitions() if any(c.open_roles.values())]


@router.get("/competitions/{competition_id}")
def competition(competition_id: str):
    """U3: карточка турнира (формат, сроки по ролям, блоки доступности судей)."""
    if competition_id in usn.archives:
        raise HTTPException(404, "Соревнование не найдено")
    return get_competition(competition_id)


def get_competition(competition_id: str):
    try:
        return usn.get_competition(competition_id)
    except KeyError:
        raise HTTPException(404, "Соревнование не найдено")


@router.get("/users/{user_id}/applications")
def my_applications(user_id: str, identity: tuple[str, str] = Depends(current_identity)):
    """U8/U9: все заявки пользователя по всем турнирам (статус, статус команды)."""
    require_owner(user_id, identity)
    return [a for c in usn.list_competitions() for a in usn.list_applications(c.id) if a.profile.user_id == user_id]


@router.get("/players")
def players(search: str = "", competition_id: str | None = None,
            authorization: str | None = Header(default=None)):
    current_identity(authorization)
    profiles = usn.list_players(search)
    if competition_id:
        registered = {a.profile.user_id for a in usn.list_applications(competition_id)
                      if a.role == Role.PLAYER and a.status != ApplicationStatus.WITHDRAWN}
        profiles = [p for p in profiles if p.user_id in registered]
    return [{"id": p.user_id, "name": f"{p.last_name} {p.first_name}".strip(),
             "club": p.club, "city": p.city} for p in profiles]


@router.get("/competitions/{competition_id}/roles")
def roles(competition_id: str, user_id: str, identity: tuple[str, str] = Depends(current_identity)):
    """U4: доступность ролей с причиной для серых кнопок."""
    comp = competition(competition_id)
    require_owner(user_id, identity)
    mine = {a.role for a in registration.find_existing(user_id, competition_id)
            if a.status not in (ApplicationStatus.WITHDRAWN, ApplicationStatus.REJECTED)}
    now = datetime.now(timezone.utc)
    return {r.value: role_unavailable_reason(comp, r, mine - {r}, now) for r in Role}


@router.post("/applications")
def submit(body: ApplicationIn, identity: tuple[str, str] = Depends(current_identity)):
    """U7: создать или обновить заявку (повторная регистрация не создаёт дубль)."""
    user_id, email = identity
    body = body.model_copy(update={"profile": body.profile.model_copy(update={"user_id": user_id, "email": email})})
    try:
        app = registration.submit(body)
    except RuleViolation as e:
        raise HTTPException(422, {"code": e.code, "message": e.message})
    except KeyError:
        raise HTTPException(404, "Соревнование не найдено")
    return {"id": app.id, "status": app.status, "team_status": app.team_status}


@router.post("/applications/{application_id}/withdraw")
def withdraw(application_id: str, authorization: str | None = Header(default=None)):
    user_id, _ = current_identity(authorization)
    try:
        return registration.withdraw(application_id, user_id)
    except RuleViolation as e:
        raise HTTPException(404, {"code": e.code, "message": e.message})


# ---- Командный формат: подтверждение напарником (U6a, U8) ----
class TeamAction(BaseModel):
    user_id: str      # кто подтверждает / отклоняет (второй игрок)
    inviter_id: str   # кто указал его напарником


@router.get("/competitions/{competition_id}/team-invitations")
def team_invitations(competition_id: str, user_id: str, identity: tuple[str, str] = Depends(current_identity)):
    require_owner(user_id, identity)
    return [{"inviter_id": a.profile.user_id, "inviter_name": f"{a.profile.last_name} {a.profile.first_name}"}
            for a in registration.team_invitations(user_id, competition_id)]


@router.post("/competitions/{competition_id}/team/confirm")
def team_confirm(competition_id: str, body: TeamAction,
                 identity: tuple[str, str] = Depends(current_identity)):
    require_owner(body.user_id, identity)
    try:
        app = registration.confirm_team(competition_id, body.user_id, body.inviter_id)
    except RuleViolation as e:
        raise HTTPException(422, {"code": e.code, "message": e.message})
    return {"id": app.id, "team_status": app.team_status}


@router.post("/competitions/{competition_id}/team/decline")
def team_decline(competition_id: str, body: TeamAction,
                 identity: tuple[str, str] = Depends(current_identity)):
    require_owner(body.user_id, identity)
    try:
        registration.decline_team(competition_id, body.user_id, body.inviter_id)
    except RuleViolation as e:
        raise HTTPException(422, {"code": e.code, "message": e.message})
    return {"declined": True}


# ---- Организатор (O2–O5) ----
class OrganizerCredentials(EmailIn):
    password: str


@router.post("/organizer/login")
def organizer_login(body: OrganizerCredentials):
    token = organizer_auth.login(body.email, body.password)
    if not token:
        raise HTTPException(401, "Неверный логин или пароль организатора")
    return {"token": token, "email": organizer_auth.email}


def organizer_session(authorization: str | None = Header(default=None)) -> str:
    token = bearer(authorization)
    if not organizer_auth.accepts(token):
        raise HTTPException(401, "Войдите как организатор")
    return token


organizer = APIRouter(prefix="/organizer", dependencies=[Depends(organizer_session)])


@organizer.get("/me")
def organizer_me():
    return {"email": organizer_auth.email}


@organizer.post("/logout")
def organizer_logout(token: str = Depends(organizer_session)):
    organizer_auth.logout(token)
    return {"ok": True}


@organizer.get("/competitions")
def organizer_competitions():
    return usn.list_competitions()


@organizer.post("/archives")
async def organizer_import_archive(
    request: Request, schedule: str = "", answers: str = "", panel_size: int = 9,
    reserve: int = 3, express_reserve: int = 1,
):
    from backend.integrations.usn.archive import load_archive
    from starlette.datastructures import UploadFile

    limit = 8 * 1024 * 1024

    async def read_file(upload):
        if not isinstance(upload, UploadFile) or not upload.size:
            raise HTTPException(422, "Выберите файл XLSX.")
        if upload.size > limit:
            raise HTTPException(413, "Каждый файл должен весить не больше 8 МБ.")
        return BytesIO(await upload.read())

    responses = None
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        async with request.form(max_files=2, max_fields=0) as form:
            contents = await read_file(form.get("file"))
            if "answers_file" in form:
                responses = await read_file(form["answers_file"])
    else:
        # Compatible with the previous single-workbook client.
        contents = BytesIO()
        async for chunk in request.stream():
            if contents.tell() + len(chunk) > limit:
                raise HTTPException(413, "Архив должен весить не больше 8 МБ.")
            contents.write(chunk)
        contents.seek(0)

    def import_archive():
        comp, applications = load_archive(contents, schedule, answers, panel_size, reserve,
                                          express_reserve=express_reserve, answers_file=responses)
        usn.add_archive(comp, applications)
        warnings = [] if any(a.judge_scores for a in applications) else [
            "Оценок судей нет, подбор без учета баллов"]
        return {"competition_id": comp.id, "warnings": warnings}

    try:
        return await run_in_threadpool(import_archive)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@organizer.get("/competitions/{competition_id}/applications")
def org_applications(competition_id: str):
    return [*usn.list_applications(competition_id), *usn.list_external_applications(competition_id)]


@organizer.get("/competitions/{competition_id}")
def organizer_competition(competition_id: str):
    return get_competition(competition_id)


@organizer.post("/applications/{application_id}/status")
def org_set_status(application_id: str, status: ApplicationStatus):
    if application_id.startswith("usn-"):
        raise HTTPException(409, "Измените статус этой заявки в USN.")
    try:
        return registration.set_status(application_id, status)
    except RuleViolation as e:
        raise HTTPException(404, e.message)


@organizer.get("/competitions/{competition_id}/availability")
def org_availability(competition_id: str, panel_size: int = 9, reserve: int = 3):
    comp = get_competition(competition_id)
    return availability_map(comp, org_applications(competition_id), panel_size, reserve)


def build_review(store: LocalApplicationStore, comp: Competition):
    from backend.judging.review import review_state

    entries = [*store.list_applications(comp.id), *store.list_external_applications(comp.id)]
    entry_ids = {entry.id for entry in entries}
    invitations = tuple(item for item in store.review_invitations.values() if item.application_id in entry_ids)
    result = review_state(comp, entries, invitations)
    snapshot = panel_snapshot(result)
    result["revision"] = snapshot_revision(snapshot)
    approved = store.approved_panels.get(comp.id)
    result["approved"] = approved is not None and snapshot_revision(approved) == result["revision"]
    result["judge_registration_open"] = role_unavailable_reason(
        comp, Role.VOTER, set(), datetime.now(timezone.utc)
    ) is None
    return result


def panel_snapshot(review):
    return json.dumps([
        {"id": plan["id"], "title": plan["title"], "start": plan["start"], "end": plan["end"],
         "proposal": plan["proposal"].model_dump(mode="json")}
        for plan in review["plans"]
    ], sort_keys=True, ensure_ascii=False)


def snapshot_revision(snapshot: str) -> str:
    return sha256(snapshot.encode()).hexdigest()


class PanelApproval(BaseModel):
    revision: str


@organizer.post("/competitions/{competition_id}/review/approve")
def approve_review(competition_id: str, body: PanelApproval):
    comp = get_competition(competition_id)
    with usn.review_lock:
        state = build_review(usn, comp)
        if state["revision"] != body.revision:
            raise HTTPException(409, "Состав изменился. Пересчитайте предложение.")
        if not state["plans"] or state["issues"] or state["unplanned_games"]:
            raise HTTPException(409, "Сначала закройте дефицит и проверьте расписание.")
        usn.save_approved_panel(comp.id, panel_snapshot(state))
        return {"approved": True}


@organizer.get("/competitions/{competition_id}/review/approved")
def approved_review(competition_id: str):
    snapshot = usn.approved_panels.get(competition_id)
    if snapshot is None:
        raise HTTPException(404, "Утверждённый состав ещё не сохранён.")
    return {"plans": json.loads(snapshot)}


@organizer.get("/competitions/{competition_id}/review")
def org_review(competition_id: str):
    comp = get_competition(competition_id)
    store = usn
    with store.review_lock:
        return build_review(store, comp)


class SentInvitations(BaseModel):
    candidate_ids: list[str] = Field(min_length=1)


@organizer.post("/competitions/{competition_id}/review/{game_id}/invitations")
def org_record_sent_invitations(competition_id: str, game_id: str, body: SentInvitations):
    from backend.judging.invitations import ReviewInvitation

    comp = get_competition(competition_id)
    store = usn
    with store.review_lock:
        state = build_review(store, comp)
        plan = next((item for item in state["plans"] if item["id"] == game_id), None)
        if plan is None:
            raise HTTPException(404, "Поединок не найден")

        entry_ids = set(state["judges"].values())
        already_sent = {item.application_id for item in store.review_invitations.values()
                        if item.application_id in entry_ids and item.block_id == plan["block_id"] and item.confirmed_at is None}
        fresh_ids = set(body.candidate_ids) - already_sent
        if not fresh_ids:
            return state

        issue = next((item for item in state["issues"] if item["game_id"] == game_id), None)
        recommended = {item["id"]: item for item in issue["suggestions"]} if issue else {}
        if not fresh_ids <= recommended.keys():
            raise HTTPException(409, "Подбор изменился. Обновите рекомендации и проверьте список судей.")

        now = datetime.now(timezone.utc)
        invitations = []
        for candidate_id, suggestion in recommended.items():
            if candidate_id in fresh_ids:
                invitation_id = uuid4().hex
                invitations.append(ReviewInvitation(
                    invitation_id, game_id, plan["block_id"], candidate_id, suggestion["label"], now,
                ))
        store.save_invitations(invitations)
        return build_review(store, comp)


@organizer.post("/competitions/{competition_id}/review/invitations/{invitation_id}/confirm")
def org_confirm_invitation(competition_id: str, invitation_id: str):
    comp = get_competition(competition_id)
    store = usn
    with store.review_lock:
        invitation = store.review_invitations.get(invitation_id)
        if invitation is None:
            raise HTTPException(404, "Приглашение не найдено")

        application = store.get_application(invitation.application_id)
        if application is None:
            application = next((entry for entry in store.list_external_applications(comp.id)
                                if entry.id == invitation.application_id), None)
        if application is None or application.competition_id != competition_id:
            raise HTTPException(404, "Приглашение не найдено")
        if invitation.confirmed_at is not None:
            return build_review(store, comp)
        from backend.judging.review import review_games

        slot_exists = any(game.id == invitation.game_id and game.block_id == invitation.block_id
                          for game in review_games(comp))
        if (application is None or application.competition_id != competition_id or application.role != Role.VOTER
                or application.status != ApplicationStatus.CONFIRMED or not slot_exists):
            raise HTTPException(409, "Заявка судьи или временной слот изменились. Проверьте приглашение.")

        now = datetime.now(timezone.utc)
        updated = None
        if not application.id.startswith("usn-") and invitation.block_id not in application.availability_block_ids:
            updated = application.model_copy(update={
                "availability_block_ids": [*application.availability_block_ids, invitation.block_id],
                "updated_at": now,
            })
        store.save_invitations([replace(invitation, confirmed_at=now)], updated)
        return build_review(store, comp)


class PanelRequest(BaseModel):
    candidates: list[JudgeCandidate]
    panel_size: int = 9
    reserve_size: int = 3
    conflict_clubs: list[str] = []  # школы/клубы игроков поединка (тренер–ученик — по названию школы)


@organizer.post("/panel-proposal")
def org_panel(body: PanelRequest):
    """O4/O5: предложение коллегий для поединка + объяснение + варианты при дефиците."""
    p = propose_panel(body.candidates, body.panel_size, body.reserve_size, set(body.conflict_clubs))
    return {"proposal": p, "complete": p.complete and not p.reserve_missing, "reserve_missing": p.reserve_missing, "explanation": explain(p), "options": deficit_options(p)}


router.include_router(organizer)
