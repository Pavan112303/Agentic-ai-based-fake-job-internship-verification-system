"""Session-scoped persistence for completed verification reports."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


def sanitize_job_description(value: str) -> str:
    value = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[email redacted]", value, flags=re.I)
    value = re.sub(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)", "[phone redacted]", value)
    return value[:8_000]


@dataclass(frozen=True)
class HistoryReservation:
    verification_id: str
    status: str
    report: dict[str, Any] | None = None


class VerificationHistoryStore:
    def __init__(self, db_path: str | os.PathLike[str]):
        path = os.fspath(db_path)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False, timeout=5)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS verification_requests (
                session_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                verification_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('processing', 'complete', 'failed')),
                updated_at REAL NOT NULL,
                PRIMARY KEY (session_id, request_id)
            );
            CREATE TABLE IF NOT EXISTS verification_history (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                company_name TEXT,
                job_role TEXT,
                input_type TEXT NOT NULL CHECK (input_type IN ('text', 'image', 'pdf')),
                job_description TEXT NOT NULL,
                sender_email TEXT,
                verdict TEXT NOT NULL,
                risk_score INTEGER,
                verification_result TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                schema_version INTEGER NOT NULL DEFAULT 1,
                UNIQUE (session_id, request_id)
            );
            CREATE INDEX IF NOT EXISTS verification_history_session_created
                ON verification_history(session_id, created_at);
            CREATE TABLE IF NOT EXISTS career_assistance_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                verification_id TEXT NOT NULL
                    REFERENCES verification_history(id) ON DELETE CASCADE,
                module_type TEXT NOT NULL,
                generated_result TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                schema_version INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS career_assistance_verification
                ON career_assistance_history(verification_id, created_at);
            """
        )
        self._connection.commit()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def reserve(
        self,
        session_id: str,
        request_id: str,
        stale_after_seconds: int = 1_800,
    ) -> HistoryReservation:
        now = time.time()
        with self._lock, self._connection:
            existing = self._connection.execute(
                """
                SELECT verification_id, status, updated_at
                FROM verification_requests WHERE session_id = ? AND request_id = ?
                """,
                (session_id, request_id),
            ).fetchone()
            if existing is None:
                verification_id = secrets.token_urlsafe(32)
                self._connection.execute(
                    """
                    INSERT INTO verification_requests
                        (session_id, request_id, verification_id, status, updated_at)
                    VALUES (?, ?, ?, 'processing', ?)
                    """,
                    (session_id, request_id, verification_id, now),
                )
                return HistoryReservation(verification_id, "new")

            verification_id = existing["verification_id"]
            status = existing["status"]
            if status == "complete":
                stored = self._get_row(session_id, verification_id)
                if stored is not None:
                    return HistoryReservation(verification_id, "complete", stored)
                status = "failed"
            if status == "processing" and now - existing["updated_at"] < stale_after_seconds:
                return HistoryReservation(verification_id, "processing")
            self._connection.execute(
                """
                UPDATE verification_requests
                SET status = 'processing', updated_at = ?
                WHERE session_id = ? AND request_id = ?
                """,
                (now, session_id, request_id),
            )
            return HistoryReservation(verification_id, "new")

    def complete(
        self,
        session_id: str,
        request_id: str,
        verification_id: str,
        report: dict[str, Any],
    ) -> str:
        now = datetime.now(timezone.utc).isoformat()
        claims = report.get("claims") or {}
        verdict = report["verdict"]
        stored_report = dict(report)
        stored_report["offer"] = sanitize_job_description(str(report.get("offer") or ""))
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT OR IGNORE INTO verification_history (
                    id, session_id, request_id, company_name, job_role, input_type,
                    job_description, sender_email, verdict, risk_score,
                    verification_result, created_at, updated_at, schema_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    verification_id,
                    session_id,
                    request_id,
                    claims.get("company_name"),
                    claims.get("claimed_role"),
                    report.get("input_type", "text"),
                    sanitize_job_description(str(report.get("offer") or "")),
                    claims.get("sender_email"),
                    verdict.get("verdict", "NOT_ENOUGH_EVIDENCE"),
                    verdict.get("risk_score"),
                    json.dumps(stored_report, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            self._connection.execute(
                """
                UPDATE verification_requests SET status = 'complete', updated_at = ?
                WHERE session_id = ? AND request_id = ? AND verification_id = ?
                """,
                (time.time(), session_id, request_id, verification_id),
            )
        return now

    def fail(self, session_id: str, request_id: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE verification_requests SET status = 'failed', updated_at = ?
                WHERE session_id = ? AND request_id = ? AND status = 'processing'
                """,
                (time.time(), session_id, request_id),
            )

    def list(
        self,
        session_id: str,
        search: str,
        verdict: str | None,
        sort: str,
        offset: int,
        limit: int,
    ) -> tuple[list[dict[str, Any]], int]:
        clauses = ["session_id = ?"]
        values: list[Any] = [session_id]
        if search:
            clauses.append("(company_name LIKE ? OR job_role LIKE ?)")
            pattern = f"%{search}%"
            values.extend((pattern, pattern))
        if verdict:
            clauses.append("verdict = ?")
            values.append(verdict)
        where = " AND ".join(clauses)
        direction = "ASC" if sort == "oldest" else "DESC"
        with self._lock:
            total = self._connection.execute(
                f"SELECT COUNT(*) FROM verification_history WHERE {where}",
                values,
            ).fetchone()[0]
            rows = self._connection.execute(
                f"""
                SELECT id, company_name, job_role, input_type, verdict, risk_score, created_at
                FROM verification_history WHERE {where}
                ORDER BY created_at {direction}, id {direction}
                LIMIT ? OFFSET ?
                """,
                [*values, limit, offset],
            ).fetchall()
        return [dict(row) for row in rows], total

    def count(self, session_id: str) -> int:
        with self._lock:
            return self._connection.execute(
                "SELECT COUNT(*) FROM verification_history WHERE session_id = ?",
                (session_id,),
            ).fetchone()[0]

    def get(self, session_id: str, verification_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._get_row(session_id, verification_id)

    def _get_row(self, session_id: str, verification_id: str) -> dict[str, Any] | None:
        row = self._connection.execute(
            """
            SELECT id, company_name, job_role, input_type, sender_email, verdict,
                   risk_score, verification_result, created_at, updated_at, schema_version
            FROM verification_history WHERE session_id = ? AND id = ?
            """,
            (session_id, verification_id),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["verification_result"] = json.loads(result["verification_result"])
        career_rows = self._connection.execute(
            """
            SELECT module_type, generated_result, created_at, updated_at
            FROM career_assistance_history WHERE verification_id = ?
            ORDER BY created_at, id
            """,
            (verification_id,),
        ).fetchall()
        result["career_assistance"] = [
            {
                **dict(career_row),
                "generated_result": json.loads(career_row["generated_result"]),
            }
            for career_row in career_rows
        ]
        return result

    def save_career_result(
        self,
        session_id: str,
        verification_id: str,
        module_type: str,
        generated_result: dict[str, Any],
    ) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connection:
            owned = self._connection.execute(
                "SELECT 1 FROM verification_history WHERE session_id = ? AND id = ?",
                (session_id, verification_id),
            ).fetchone()
            if owned is None:
                return False
            self._connection.execute(
                """
                INSERT INTO career_assistance_history
                    (verification_id, module_type, generated_result, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    verification_id,
                    module_type,
                    json.dumps(generated_result, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return True

    def delete(self, session_id: str, verification_id: str) -> bool:
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT request_id FROM verification_history WHERE session_id = ? AND id = ?",
                (session_id, verification_id),
            ).fetchone()
            if row is None:
                return False
            cursor = self._connection.execute(
                "DELETE FROM verification_history WHERE session_id = ? AND id = ?",
                (session_id, verification_id),
            )
            self._connection.execute(
                "DELETE FROM verification_requests WHERE session_id = ? AND request_id = ?",
                (session_id, row["request_id"]),
            )
            return cursor.rowcount > 0

    def clear(self, session_id: str) -> int:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM verification_history WHERE session_id = ?",
                (session_id,),
            )
            self._connection.execute(
                "DELETE FROM verification_requests WHERE session_id = ?",
                (session_id,),
            )
            return cursor.rowcount
