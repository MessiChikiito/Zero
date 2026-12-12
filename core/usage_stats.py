"""Métricas de uso de Zero: activaciones, órdenes, aciertos y latencia."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
import time
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero"
DATABASE = "usage-v1.sqlite"
KEEP_DAYS = 120


def _connect(folder: Path | None = None) -> sqlite3.Connection:
    target = Path(folder or CONFIG_DIR)
    target.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target / DATABASE, timeout=2, isolation_level=None)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS events ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, kind TEXT NOT NULL,"
        " command TEXT NOT NULL DEFAULT '', ok INTEGER NOT NULL DEFAULT 1, ms REAL)"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS events_ts ON events(ts)")
    return connection


def record(command, *, kind="orden", ok=True, ms=None, folder: Path | None = None) -> None:
    """Anota un evento; cualquier fallo se ignora para no afectar a la orden."""
    try:
        with closing(_connect(folder)) as connection:
            connection.execute(
                "INSERT INTO events (ts, kind, command, ok, ms) VALUES (?, ?, ?, ?, ?)",
                (time.time(), kind, " ".join(str(command or "").split())[:160], int(bool(ok)),
                 None if ms is None else float(ms)),
            )
    except (sqlite3.Error, OSError):
        pass


def prune(days: int = KEEP_DAYS, folder: Path | None = None) -> None:
    try:
        with closing(_connect(folder)) as connection:
            connection.execute("DELETE FROM events WHERE ts < ?", (time.time() - days * 86400,))
    except (sqlite3.Error, OSError):
        pass


def summary(days: int = 30, folder: Path | None = None) -> dict:
    """Totales del periodo, serie por día y las órdenes que más fallan."""
    since = time.time() - days * 86400
    empty = {"orders": 0, "ok": 0, "fail": 0, "avg_ms": 0.0, "wakes": 0, "today": 0,
             "by_day": [], "failures": [], "top": []}
    try:
        with closing(_connect(folder)) as connection:
            rows = connection.execute(
                "SELECT kind, ok, ms, command, ts FROM events WHERE ts >= ?", (since,)
            ).fetchall()
    except (sqlite3.Error, OSError):
        return empty
    orders = [row for row in rows if row[0] == "orden"]
    measured = [row[2] for row in orders if row[2] is not None]
    start_of_today = time.time() - (time.time() % 86400)
    by_day: dict[str, int] = {}
    counts: dict[str, int] = {}
    failures: dict[str, int] = {}
    for kind, ok, _ms, command, ts in rows:
        if kind != "orden":
            continue
        label = time.strftime("%Y-%m-%d", time.localtime(ts))
        by_day[label] = by_day.get(label, 0) + 1
        counts[command] = counts.get(command, 0) + 1
        if not ok and command:
            failures[command] = failures.get(command, 0) + 1
    return {
        "orders": len(orders),
        "ok": sum(1 for row in orders if row[1]),
        "fail": sum(1 for row in orders if not row[1]),
        "avg_ms": round(sum(measured) / len(measured) * 1000) if measured else 0,
        "wakes": sum(1 for row in rows if row[0] == "activacion"),
        "today": sum(1 for row in orders if row[4] >= start_of_today),
        "by_day": sorted(by_day.items())[-14:],
        "failures": sorted(failures.items(), key=lambda item: -item[1])[:5],
        "top": sorted(counts.items(), key=lambda item: -item[1])[:5],
    }


def clear(folder: Path | None = None) -> None:
    try:
        with closing(_connect(folder)) as connection:
            connection.execute("DELETE FROM events")
    except (sqlite3.Error, OSError):
        pass


def describe(data: dict) -> str:
    """Resumen de una línea y media para la ventana de configuración."""
    if not data.get("orders"):
        return "Todavía no hay órdenes registradas."
    accuracy = round(100 * data["ok"] / data["orders"])
    line = f"{data['orders']} órdenes · {accuracy} % correctas · {data['avg_ms'] / 1000:.1f} s de media"
    if data.get("wakes"):
        line += f" · {data['wakes']} activaciones por voz"
    if data.get("failures"):
        worst = ", ".join(f"«{command}»" for command, _count in data["failures"][:3])
        line += f"\nCon más fallos: {worst}"
    return line
