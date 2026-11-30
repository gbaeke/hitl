"""The app's own data: the expense ledger and the list of chats.

The agent's state is not in here. LangGraph's checkpointer keeps that in its own tables in the same file.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "hitl.db"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                booked_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS threads (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                decided_by TEXT NOT NULL,
                channel TEXT NOT NULL,
                decisions TEXT NOT NULL,
                decided_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def add_expense(description: str, amount: float, category: str) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO expenses (description, amount, category, booked_at) VALUES (?, ?, ?, ?)",
            (description, amount, category, now()),
        )
        return int(cur.lastrowid or 0)


def delete_expense(expense_id: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,)).rowcount > 0


def list_expenses() -> list[dict]:
    with connect() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM expenses ORDER BY id DESC")]


def save_thread(thread_id: str, status: str, title: str | None = None) -> None:
    """status is 'waiting' while the agent is paused for a decision, 'done' otherwise."""
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO threads (id, title, status, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status = excluded.status, updated_at = excluded.updated_at, title = coalesce(?, title)
            """,
            (thread_id, title or "New chat", status, now(), title),
        )


def waiting_threads() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM threads WHERE status = 'waiting' ORDER BY updated_at")
        return [dict(row) for row in rows]


def log_decision(thread_id: str, decided_by: str, channel: str, decisions: list[dict]) -> None:
    """Who decided what, through which channel."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO decisions (thread_id, decided_by, channel, decisions, decided_at) VALUES (?, ?, ?, ?, ?)",
            (thread_id, decided_by, channel, json.dumps(decisions), now()),
        )


def set_setting(key: str, value: dict) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )


def get_setting(key: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None
