"""Сборка зависимостей сервиса регистрации и судейства."""
from __future__ import annotations

from pathlib import Path
import json

from backend.config import settings
from backend.integrations.usn.client import MockUSNClient
from backend.integrations.usn.http_reader import HttpUSNClient
from backend.notifications.service import (
    BrevoNotificationService, GmailNotificationService, LogNotificationService, ResendNotificationService, SmtpNotificationService,
    UnavailableNotificationService,
)
from backend.registration.service import RegistrationService

from .auth import EmailCodeAuth, OrganizerAuth

usn = (
    HttpUSNClient(settings.usn_api_url, settings.usn_api_user, settings.usn_api_password,
                  ratings_path=Path(settings.usn_ratings_path) if settings.usn_ratings_path else None,
                  classic_reserve=settings.usn_classic_reserve, express_reserve=settings.usn_express_reserve)
    if settings.usn_mode == "http"
    else MockUSNClient(review_demo=settings.review_demo)
)
if settings.local_db_path:
    usn.enable_storage(Path(settings.local_db_path))
if settings.archive_path:
    from backend.integrations.usn.archive import load_archive

    archive, entries = load_archive(
        Path(settings.archive_path), settings.archive_schedule, settings.archive_answers,
        int(settings.archive_panel_size), int(settings.archive_reserve),
    )
    if archive.id not in usn.archives:
        usn.add_archive(archive, entries)
if settings.gmail_credentials_path:
    credentials = json.loads(Path(settings.gmail_credentials_path).read_text(encoding="utf-8"))
    notifier = GmailNotificationService(client_id=credentials["client_id"], client_secret=credentials["client_secret"],
                                        refresh_token=credentials["refresh_token"])
elif settings.brevo_api_key:
    notifier = BrevoNotificationService(settings.brevo_api_key, settings.brevo_from)
elif settings.resend_api_key:
    notifier = ResendNotificationService(settings.resend_api_key, settings.resend_from)
elif settings.smtp_host:
    notifier = SmtpNotificationService(settings.smtp_host, settings.smtp_port, settings.smtp_from,
                                       settings.smtp_user, settings.smtp_password, settings.smtp_tls)
elif settings.usn_mode == "mock":
    notifier = LogNotificationService()
else:
    notifier = UnavailableNotificationService()
auth = EmailCodeAuth(notifier)
organizer_auth = OrganizerAuth(settings.organizer_email, settings.organizer_password)
registration = RegistrationService(usn)
