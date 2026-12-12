"""Подключает Gmail-ящик для отправки кодов входа с локального компьютера."""
import argparse
import json
import os
from pathlib import Path


def main() -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client_json", type=Path, help="Скачанный JSON клиента OAuth типа Desktop app")
    parser.add_argument("--out", type=Path, default=Path("data/private/gmail-mailer.json"))
    parser.add_argument("--port", type=int, default=0, help="Локальный порт OAuth, по умолчанию выбирается автоматически")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Файл назначения уже существует. Укажите новый путь через --out.")
    flow = InstalledAppFlow.from_client_secrets_file(
        str(args.client_json), scopes=["https://www.googleapis.com/auth/gmail.send"]
    )
    credentials = flow.run_local_server(
        host="127.0.0.1",
        port=args.port,
        prompt="consent",
        authorization_prompt_message="Открыто окно авторизации Google.",
        timeout_seconds=600,
    )
    if not credentials.refresh_token:
        parser.error("Google не выдал refresh token. Проверьте согласие на отправку.")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(args.out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump({
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "refresh_token": credentials.refresh_token,
        }, file)
    print(f"Разрешение Gmail сохранено в {args.out}")


if __name__ == "__main__":
    main()
