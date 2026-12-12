"""Конфигурация из переменных окружения (см. .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    usn_mode: str = os.getenv("USN_MODE", "mock")
    usn_api_url: str = os.getenv("USN_API_URL", "")
    usn_api_user: str = os.getenv("USN_API_USER", "")
    usn_api_password: str = os.getenv("USN_API_PASSWORD", "")
    usn_ratings_path: str = os.getenv("USN_RATINGS_PATH", "")
    usn_classic_reserve: int = int(os.getenv("USN_CLASSIC_RESERVE", "3"))
    usn_express_reserve: int = int(os.getenv("USN_EXPRESS_RESERVE", "1"))
    local_db_path: str = os.getenv("USN_LOCAL_DB_PATH", "")
    review_demo: bool = os.getenv("USN_REVIEW_DEMO", "0") == "1"
    smtp_host: str = os.getenv("USN_SMTP_HOST", "")
    smtp_port: int = int(os.getenv("USN_SMTP_PORT", "587"))
    smtp_user: str = os.getenv("USN_SMTP_USER", "")
    smtp_password: str = os.getenv("USN_SMTP_PASSWORD", "")
    smtp_from: str = os.getenv("USN_SMTP_FROM", "")
    smtp_tls: str = os.getenv("USN_SMTP_TLS", "starttls")
    resend_api_key: str = os.getenv("USN_RESEND_API_KEY", "")
    resend_from: str = os.getenv("USN_RESEND_FROM", "")
    brevo_api_key: str = os.getenv("USN_BREVO_API_KEY", "")
    brevo_from: str = os.getenv("USN_BREVO_FROM", "")
    gmail_credentials_path: str = os.getenv("USN_GMAIL_CREDENTIALS_PATH", "")
    organizer_email: str = os.getenv("ORGANIZER_EMAIL", "organizer@usn.demo")
    organizer_password: str = os.getenv("ORGANIZER_PASSWORD", "")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    database_url: str = os.getenv("DATABASE_URL", "")
    archive_path: str = os.getenv("USN_ARCHIVE_PATH", "")
    archive_schedule: str = os.getenv("USN_ARCHIVE_SCHEDULE", "")
    archive_answers: str = os.getenv("USN_ARCHIVE_ANSWERS", "")
    archive_panel_size: str = os.getenv("USN_ARCHIVE_PANEL_SIZE", "9")
    archive_reserve: str = os.getenv("USN_ARCHIVE_RESERVE", "0")


settings = Settings()
