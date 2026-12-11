"""Import ledger: which texts went into which INCEpTION project, from
which source revision, requested by whom.

One record per text and project. Each record keeps two copies of the
text, written when the document is imported: the base (the CDLI text as
fetched, before pre-annotation), which the export merges against, and
the pre-annotated copy (what INCEpTION received), which the export
compares with to tell what a person changed.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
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
    base_document TEXT,
    preannotated_document TEXT,
    base_recorded_late INTEGER NOT NULL DEFAULT 0,
    annotation_pass TEXT,
    language_key TEXT,
    UNIQUE (p_number, project)
);

CREATE TABLE IF NOT EXISTS identities (
    inception_user TEXT PRIMARY KEY,
    cdli_user TEXT NOT NULL,
    seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY,
    event_key TEXT NOT NULL UNIQUE,
    p_number TEXT NOT NULL,
    project TEXT NOT NULL,
    document_id TEXT NOT NULL,
    status TEXT NOT NULL,          -- 'submitted' or 'parked'
    reference TEXT NOT NULL,       -- MR URL / queue path, '' when parked
    detail TEXT NOT NULL,          -- JSON: provenance or conflict report
    created_at TEXT NOT NULL
);
"""


_COLUMNS_ADDED_TO_IMPORTS = {
    "base_document": "TEXT",
    "preannotated_document": "TEXT",
    "base_recorded_late": "INTEGER NOT NULL DEFAULT 0",
    "annotation_pass": "TEXT",
    "language_key": "TEXT",
}


@dataclass(frozen=True)
class SubmissionRecord:
    event_key: str
    p_number: str
    project: str
    document_id: str
    status: str
    reference: str
    detail: str
    created_at: str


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
    base_document: str | None = None
    preannotated_document: str | None = None
    # True when the record was made for a document INCEpTION already
    # held: the base is then the CDLI text of that later moment.
    base_recorded_late: bool = False
    # The name of the pass the text was sent for; None for a document
    # sent with every field open.
    annotation_pass: str | None = None
    # The language key the text was routed by (sux, akkadian ...); the
    # site's rules are asked with it.
    language_key: str | None = None


class Ledger:
    def __init__(self, path: str):
        self.path = path
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            self._add_the_columns_an_older_ledger_lacks(conn)

    @staticmethod
    def _add_the_columns_an_older_ledger_lacks(
            conn: sqlite3.Connection) -> None:
        columns_present = {row["name"] for row in conn.execute(
            "PRAGMA table_info(imports)")}
        for column, definition in _COLUMNS_ADDED_TO_IMPORTS.items():
            if column not in columns_present:
                conn.execute(
                    f"ALTER TABLE imports ADD COLUMN {column} {definition}")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def record(self, rec: ImportRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO imports (p_number, project, document_id,"
                " source_checksum, cdli_user, inception_user, imported_at,"
                " source_kind, base_document, preannotated_document,"
                " base_recorded_late, annotation_pass, language_key)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (p_number, project) DO UPDATE SET"
                " document_id = excluded.document_id,"
                " source_checksum = excluded.source_checksum,"
                " cdli_user = excluded.cdli_user,"
                " inception_user = excluded.inception_user,"
                " imported_at = excluded.imported_at,"
                " source_kind = excluded.source_kind,"
                " base_document = excluded.base_document,"
                " preannotated_document = excluded.preannotated_document,"
                " base_recorded_late = excluded.base_recorded_late,"
                " annotation_pass = excluded.annotation_pass,"
                " language_key = excluded.language_key",
                (rec.p_number, rec.project, rec.document_id,
                 rec.source_checksum, rec.cdli_user, rec.inception_user,
                 rec.imported_at, rec.source_kind, rec.base_document,
                 rec.preannotated_document,
                 1 if rec.base_recorded_late else 0,
                 rec.annotation_pass, rec.language_key))

    def find(self, p_number: str,
             project: str | None = None) -> ImportRecord | None:
        """The import of a text in one project; without a project, the
        latest import of the text in any project."""
        query = "SELECT * FROM imports WHERE p_number = ?"
        parameters: tuple = (p_number,)
        if project is not None:
            query += " AND project = ?"
            parameters += (project,)
        with self._connect() as conn:
            row = conn.execute(
                query + " ORDER BY imported_at DESC, id DESC LIMIT 1",
                parameters).fetchone()
        return self._to_record(row) if row else None

    def is_still_open(self, record: ImportRecord) -> bool:
        """True while the work begun at the import has been neither
        delivered nor held back: the text is still being worked on in
        that project."""
        return self.submission_since_the_import(record) is None

    def submission_since_the_import(self, record: ImportRecord
                                    ) -> SubmissionRecord | None:
        """The latest delivery or hold of the work begun at the
        import: of its document, made since the import."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM submissions WHERE p_number = ?"
                " AND project = ? AND document_id = ? AND created_at >= ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (record.p_number, record.project, record.document_id,
                 record.imported_at)).fetchone()
        return self._to_submission(row) if row else None

    def imports_of(self, p_number: str) -> list[ImportRecord]:
        """Every import of a text, one per project, latest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM imports WHERE p_number = ?"
                " ORDER BY imported_at DESC, id DESC",
                (p_number,)).fetchall()
        return [self._to_record(row) for row in rows]

    def all(self) -> list[ImportRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM imports ORDER BY imported_at").fetchall()
        return [self._to_record(r) for r in rows]

    # -- who is who (for the credits of a submission) ---------------

    def remember_identity(self, cdli_user: str,
                          inception_user: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO identities (inception_user, cdli_user,"
                " seen_at) VALUES (?, ?, ?)"
                " ON CONFLICT (inception_user) DO UPDATE SET"
                " cdli_user = excluded.cdli_user,"
                " seen_at = excluded.seen_at",
                (inception_user, cdli_user, utcnow()))

    def cdli_user_of(self, inception_user: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cdli_user FROM identities"
                " WHERE inception_user = ?",
                (inception_user,)).fetchone()
        return row["cdli_user"] if row else None

    # -- submissions (export path) -----------------------------------

    def record_submission(self, rec: SubmissionRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO submissions (event_key, p_number, project,"
                " document_id, status, reference, detail, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (rec.event_key, rec.p_number, rec.project,
                 rec.document_id, rec.status, rec.reference,
                 rec.detail, rec.created_at))

    def find_submission(self, event_key: str) -> SubmissionRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM submissions WHERE event_key = ?",
                (event_key,)).fetchone()
        return self._to_submission(row) if row else None

    def list_submissions(self, status: str | None = None
                         ) -> list[SubmissionRecord]:
        query = "SELECT * FROM submissions"
        params: tuple = ()
        if status:
            query += " WHERE status = ?"
            params = (status,)
        with self._connect() as conn:
            rows = conn.execute(
                query + " ORDER BY created_at", params).fetchall()
        return [self._to_submission(r) for r in rows]

    @staticmethod
    def _to_submission(row: sqlite3.Row) -> SubmissionRecord:
        return SubmissionRecord(
            event_key=row["event_key"], p_number=row["p_number"],
            project=row["project"], document_id=row["document_id"],
            status=row["status"], reference=row["reference"],
            detail=row["detail"], created_at=row["created_at"])

    @staticmethod
    def _to_record(row: sqlite3.Row) -> ImportRecord:
        return ImportRecord(
            p_number=row["p_number"], project=row["project"],
            document_id=row["document_id"],
            source_checksum=row["source_checksum"],
            cdli_user=row["cdli_user"],
            inception_user=row["inception_user"],
            imported_at=row["imported_at"],
            source_kind=row["source_kind"],
            base_document=row["base_document"],
            preannotated_document=row["preannotated_document"],
            base_recorded_late=bool(row["base_recorded_late"]),
            annotation_pass=row["annotation_pass"],
            language_key=row["language_key"])


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
