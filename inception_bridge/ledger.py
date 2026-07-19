"""Import ledger: which texts went into which INCEpTION project, from
which source revision, requested by whom. The export path (Phase 4) and
conll-merge reconciliation key off this table.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

_SCHEMA = """
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    p_number TEXT NOT NULL,
    project TEXT NOT NULL,
    document_id TEXT NOT NULL,
    source_checksum TEXT NOT NULL,
    cdli_user TEXT NOT NULL,
    inception_user TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    source_kind TEXT NOT NULL DEFAULT 'annotation',
    UNIQUE (p_number, project)
);
"""


@dataclass(frozen=True)
class ImportRecord:
    p_number: str
    project: str
    document_id: str
    source_checksum: str
    cdli_user: str
    inception_user: str
    imported_at: str
    # 'annotation' = stored CDLI-CoNLL; 'atf-skeleton' = tokenised from
    # ATF by the bridge because no annotation existed yet
    source_kind: str = "annotation"


class Ledger:
    def __init__(self, path: str):
        self.path = path
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, rec: ImportRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO imports (p_number, project, document_id,"
                " source_checksum, cdli_user, inception_user, imported_at,"
                " source_kind)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (p_number, project) DO UPDATE SET"
                " document_id = excluded.document_id,"
                " source_checksum = excluded.source_checksum,"
                " cdli_user = excluded.cdli_user,"
                " inception_user = excluded.inception_user,"
                " imported_at = excluded.imported_at,"
                " source_kind = excluded.source_kind",
                (rec.p_number, rec.project, rec.document_id,
                 rec.source_checksum, rec.cdli_user, rec.inception_user,
                 rec.imported_at, rec.source_kind))

    def find(self, p_number: str) -> ImportRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM imports WHERE p_number = ?"
                " ORDER BY imported_at DESC LIMIT 1",
                (p_number,)).fetchone()
        return self._to_record(row) if row else None

    def all(self) -> list[ImportRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM imports ORDER BY imported_at").fetchall()
        return [self._to_record(r) for r in rows]

    @staticmethod
    def _to_record(row: sqlite3.Row) -> ImportRecord:
        return ImportRecord(
            p_number=row["p_number"], project=row["project"],
            document_id=row["document_id"],
            source_checksum=row["source_checksum"],
            cdli_user=row["cdli_user"],
            inception_user=row["inception_user"],
            imported_at=row["imported_at"],
            source_kind=row["source_kind"])


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
