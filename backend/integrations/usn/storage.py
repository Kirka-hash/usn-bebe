"""Локальное хранилище проекта. Данные USN остаются в системе заказчика."""
from pathlib import Path
import sqlite3
from contextlib import closing


class LocalStorage:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT, body TEXT, PRIMARY KEY(kind,id))")

    def read(self, kind: str) -> dict[str, str]:
        with closing(sqlite3.connect(self.path)) as db:
            return dict(db.execute("SELECT id, body FROM records WHERE kind = ?", (kind,)))

    def save(self, *records: tuple[str, str, str]) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT OR REPLACE INTO records(kind,id,body) VALUES(?,?,?)", records)
