"""Historial de conversaciones de Zero en SQLite para poder buscarlas después."""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero"
DATABASE = "chat-v1.sqlite"
KEEP_MESSAGES = 4000
RESTORE_MESSAGES = 20

# Número de la sesión en curso; se asigna al arrancar para poder recuperar la anterior.
CURRENT = {"session": 0}


def _connect(folder: Path | None = None) -> sqlite3.Connection:
    target = Path(folder or CONFIG_DIR)
    target.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target / DATABASE, timeout=2, isolation_level=None)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS messages ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,"
        " role TEXT NOT NULL, text TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'chat',"
        " session INTEGER NOT NULL DEFAULT 0)"
    )
    columns = {row[1] for row in connection.execute("PRAGMA table_info(messages)")}
    if "session" not in columns:
        connection.execute("ALTER TABLE messages ADD COLUMN session INTEGER NOT NULL DEFAULT 0")
    connection.execute("CREATE INDEX IF NOT EXISTS messages_ts ON messages(ts)")
    connection.execute("CREATE INDEX IF NOT EXISTS messages_session ON messages(session)")
    return connection


def begin_session(folder: Path | None = None) -> int:
    """Abre una sesión nueva y devuelve su número."""
    try:
        with closing(_connect(folder)) as connection:
            last = connection.execute("SELECT MAX(session) FROM messages").fetchone()[0] or 0
    except (sqlite3.Error, OSError):
        last = 0
    CURRENT["session"] = int(last) + 1
    return CURRENT["session"]


def add(role, text, *, kind="chat", folder: Path | None = None) -> None:
    """Guarda un mensaje; los fallos se ignoran para no romper el chat."""
    body = str(text or "").strip()
    if not body:
        return
    try:
        with closing(_connect(folder)) as connection:
            connection.execute(
                "INSERT INTO messages (ts, role, text, kind, session) VALUES (?, ?, ?, ?, ?)",
                (time.time(), str(role), body[:4000], str(kind), CURRENT["session"]),
            )
            connection.execute(
                "DELETE FROM messages WHERE id <= (SELECT MAX(id) FROM messages) - ?", (KEEP_MESSAGES,)
            )
    except (sqlite3.Error, OSError):
        pass


def _rows(connection, query, parameters=()) -> list[dict]:
    rows = connection.execute(query, parameters).fetchall()
    return [
        {"ts": row[0], "role": row[1], "text": row[2], "kind": row[3],
         "when": time.strftime("%d/%m %H:%M", time.localtime(row[0]))}
        for row in rows
    ]


def recent(limit=200, folder: Path | None = None) -> list[dict]:
    try:
        with closing(_connect(folder)) as connection:
            return _rows(
                connection,
                "SELECT ts, role, text, kind FROM messages ORDER BY id DESC LIMIT ?", (int(limit),),
            )[::-1]
    except (sqlite3.Error, OSError):
        return []


def search(query, limit=80, folder: Path | None = None) -> list[dict]:
    needle = " ".join(str(query or "").split())
    try:
        with closing(_connect(folder)) as connection:
            if not needle:
                return recent(limit, folder=folder)
            return _rows(
                connection,
                "SELECT ts, role, text, kind FROM messages WHERE text LIKE ? OR role LIKE ?"
                " ORDER BY id DESC LIMIT ?",
                (f"%{needle}%", f"%{needle}%", int(limit)),
            )[::-1]
    except (sqlite3.Error, OSError):
        return []


def previous_session(limit=RESTORE_MESSAGES, folder: Path | None = None) -> list[dict]:
    """Mensajes de la última sesión cerrada, para retomar la conversación al arrancar."""
    current = CURRENT["session"]
    try:
        with closing(_connect(folder)) as connection:
            row = connection.execute(
                "SELECT MAX(session) FROM messages WHERE session < ?", (current,)
            ).fetchone()
            if not row or row[0] is None:
                return []
            return _rows(
                connection,
                "SELECT ts, role, text, kind FROM messages WHERE session = ?"
                " ORDER BY id DESC LIMIT ?",
                (row[0], int(limit)),
            )[::-1]
    except (sqlite3.Error, OSError):
        return []


def count(folder: Path | None = None) -> int:
    try:
        with closing(_connect(folder)) as connection:
            return int(connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
    except (sqlite3.Error, OSError):
        return 0


def clear(folder: Path | None = None) -> None:
    try:
        with closing(_connect(folder)) as connection:
            connection.execute("DELETE FROM messages")
    except (sqlite3.Error, OSError):
        pass
