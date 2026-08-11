"""Persistance SQLite des appels + agrégats pour le dashboard.

Une ligne par appel proxifié. Les agrégats sont volontairement calculés en SQL
(léger, cumulatif, survit aux redémarrages).
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                REAL    NOT NULL,
    provider          TEXT    NOT NULL,
    model             TEXT,
    endpoint          TEXT,
    prompt_tokens     INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    total_tokens      INTEGER DEFAULT 0,
    cost              REAL,
    currency          TEXT,
    latency_ms        REAL,
    status            INTEGER,
    stream            INTEGER DEFAULT 0,
    estimated         INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_calls_ts ON calls(ts);
CREATE INDEX IF NOT EXISTS idx_calls_provider ON calls(provider);
"""

COLUMNS = [
    "ts", "provider", "model", "endpoint", "prompt_tokens", "completion_tokens",
    "total_tokens", "cost", "currency", "latency_ms", "status", "stream", "estimated",
]


class Store:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def insert(self, row: dict) -> dict:
        data = {k: row.get(k) for k in COLUMNS}
        cols = ", ".join(data)
        placeholders = ", ".join("?" for _ in data)
        with self.lock:
            cur = self.conn.execute(
                f"INSERT INTO calls ({cols}) VALUES ({placeholders})",
                list(data.values()),
            )
            self.conn.commit()
            new_id = cur.lastrowid
        return {"id": new_id, **data}

    def _rows(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def by_currency(self, since: float | None = None) -> list[dict]:
        where, args = ("WHERE ts >= ?", (since,)) if since else ("", ())
        return self._rows(
            f"""SELECT COALESCE(currency, '?') AS currency,
                       COUNT(*) AS calls,
                       COALESCE(SUM(prompt_tokens), 0) AS tok_in,
                       COALESCE(SUM(completion_tokens), 0) AS tok_out,
                       COALESCE(SUM(cost), 0) AS cost
                FROM calls {where}
                GROUP BY currency ORDER BY cost DESC""",
            args,
        )

    def by_model(self) -> list[dict]:
        return self._rows(
            """SELECT provider, model,
                      COUNT(*) AS calls,
                      COALESCE(SUM(prompt_tokens), 0) AS tok_in,
                      COALESCE(SUM(completion_tokens), 0) AS tok_out,
                      COALESCE(SUM(cost), 0) AS cost,
                      MAX(currency) AS currency
               FROM calls
               GROUP BY provider, model
               ORDER BY cost DESC, calls DESC"""
        )

    def by_provider(self, since: float | None = None) -> list[dict]:
        where, args = ("WHERE ts >= ?", (since,)) if since else ("", ())
        return self._rows(
            f"""SELECT provider,
                       COUNT(*) AS calls,
                       COALESCE(SUM(prompt_tokens), 0) AS tok_in,
                       COALESCE(SUM(completion_tokens), 0) AS tok_out,
                       COALESCE(SUM(cost), 0) AS cost,
                       MAX(currency) AS currency,
                       ROUND(AVG(latency_ms), 0) AS avg_latency_ms,
                       SUM(CASE WHEN status >= 400 THEN 1 ELSE 0 END) AS errors
                FROM calls {where}
                GROUP BY provider ORDER BY provider""",
            args,
        )

    def spent(self, provider: str) -> float:
        """Dépense cumulée d'un fournisseur (dans sa propre devise)."""
        with self.lock:
            r = self.conn.execute(
                "SELECT COALESCE(SUM(cost), 0) FROM calls WHERE provider = ?",
                (provider,),
            ).fetchone()
        return float(r[0] or 0)

    def recent(self, limit: int = 25) -> list[dict]:
        return self._rows("SELECT * FROM calls ORDER BY id DESC LIMIT ?", (limit,))

    def series(self, limit: int = 120) -> list[dict]:
        rows = self._rows(
            "SELECT ts, total_tokens, provider FROM calls ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return list(reversed(rows))


def start_of_today() -> float:
    now = datetime.now()
    return datetime(now.year, now.month, now.day).timestamp()
