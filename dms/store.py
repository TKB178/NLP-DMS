"""SQLite storage for documents, their entities, and entity embeddings."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np

from dms.ner import Entity

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id        INTEGER PRIMARY KEY,
    filename  TEXT NOT NULL,
    path      TEXT NOT NULL UNIQUE,
    text      TEXT NOT NULL,
    method    TEXT NOT NULL DEFAULT '',  -- how the text was read, e.g. "OCR (tesseract)"
    ner_mode  TEXT NOT NULL DEFAULT '',  -- "hybrid", "rules" or "model"
    added_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS entities (
    id          INTEGER PRIMARY KEY,
    doc_id      INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    norm        TEXT NOT NULL,   -- normalised text used for matching
    label       TEXT NOT NULL,
    start_char  INTEGER NOT NULL,
    end_char    INTEGER NOT NULL,
    source      TEXT NOT NULL,   -- "rule" or "model"
    role        TEXT NOT NULL DEFAULT ''  -- "merchant" for the receipt's own company
);
CREATE INDEX IF NOT EXISTS idx_entities_norm  ON entities(norm);
CREATE INDEX IF NOT EXISTS idx_entities_label ON entities(label);
CREATE INDEX IF NOT EXISTS idx_entities_doc   ON entities(doc_id);
-- Key fields (company, date, total, location) corrected by the user, overriding the extracted value.
CREATE TABLE IF NOT EXISTS field_edits (
    doc_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    field   TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (doc_id, field)
);
-- One embedding per distinct (entity, label), used for "similar entity" search.
CREATE TABLE IF NOT EXISTS entity_vectors (
    norm   TEXT NOT NULL,
    label  TEXT NOT NULL,
    vec    BLOB NOT NULL,
    PRIMARY KEY (norm, label)
);
"""

Key = tuple[str, str]  # (norm, label)


class Store:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(entities)")}
        if "role" not in columns:  # database created by an earlier version
            self.conn.execute("ALTER TABLE entities ADD COLUMN role TEXT NOT NULL DEFAULT ''")
        columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(documents)")}
        for column in ("method", "ner_mode"):
            if column not in columns:
                self.conn.execute(f"ALTER TABLE documents ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")

    # ---- documents -------------------------------------------------------

    def add_document(self, path: str | Path, text: str, entities: list[Entity],
                     method: str = "", ner_mode: str = "") -> int:
        """Insert a document (replacing any earlier version of the same file)."""
        path = Path(path).resolve()  # so "data/x.png" and "C:/.../data/x.png" are one document
        with self.conn:
            self.conn.execute("DELETE FROM documents WHERE path = ?", (str(path),))
            cur = self.conn.execute(
                "INSERT INTO documents (filename, path, text, method, ner_mode) VALUES (?, ?, ?, ?, ?)",
                (Path(path).name, str(path), text, method, ner_mode),
            )
            doc_id = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO entities (doc_id, text, norm, label, start_char, end_char, source, role)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(doc_id, e.text, e.norm, e.label, e.start, e.end, e.source, e.role) for e in entities],
            )
        return doc_id

    def delete_document(self, doc_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))

    def clear(self) -> int:
        """Delete every document, with its entities and corrections. Returns how many were deleted.
        Entity embeddings are kept as a cache: search ignores those no document uses."""
        with self.conn:
            return self.conn.execute("DELETE FROM documents").rowcount

    def documents(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT id, filename, path, method, ner_mode, added_at FROM documents ORDER BY id"
        ).fetchall()

    def document(self, doc_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()

    def entities(self, doc_id: int) -> list[Entity]:
        rows = self.conn.execute(
            "SELECT text, label, start_char, end_char, source, role FROM entities"
            " WHERE doc_id = ? ORDER BY start_char",
            (doc_id,),
        ).fetchall()
        return [Entity(r["text"], r["label"], r["start_char"], r["end_char"], r["source"], r["role"])
                for r in rows]

    # ---- user corrections to key fields ---------------------------------

    def field_edits(self, doc_id: int) -> dict[str, str]:
        rows = self.conn.execute("SELECT field, value FROM field_edits WHERE doc_id = ?", (doc_id,))
        return {r["field"]: r["value"] for r in rows}

    def set_field_edits(self, doc_id: int, edits: dict[str, str]) -> None:
        """Replace the document's corrections. Blank values are dropped (back to the extracted value)."""
        with self.conn:
            self.conn.execute("DELETE FROM field_edits WHERE doc_id = ?", (doc_id,))
            self.conn.executemany(
                "INSERT INTO field_edits (doc_id, field, value) VALUES (?, ?, ?)",
                [(doc_id, f, v.strip()) for f, v in edits.items() if v and v.strip()],
            )

    def corrected_values(self, field: str) -> list[str]:
        """Every value the user typed for one key field, e.g. all corrected merchant names."""
        rows = self.conn.execute("SELECT value FROM field_edits WHERE field = ? ORDER BY doc_id", (field,))
        return [r["value"] for r in rows]

    # ---- entity search ---------------------------------------------------

    def entities_containing(self, query_norm: str, label: str | None = None) -> list[Key]:
        """Distinct entities equal to, or containing, the query."""
        like = "%" + query_norm.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sql = "SELECT DISTINCT norm, label FROM entities WHERE (norm = ? OR norm LIKE ? ESCAPE '\\')"
        params: list = [query_norm, like]
        if label:
            sql += " AND label = ?"
            params.append(label)
        return [(r["norm"], r["label"]) for r in self.conn.execute(sql, params)]

    def distinct_entities(self, label: str | None = None) -> list[Key]:
        sql = "SELECT DISTINCT norm, label FROM entities"
        params: list = []
        if label:
            sql += " WHERE label = ?"
            params.append(label)
        return [(r["norm"], r["label"]) for r in self.conn.execute(sql, params)]

    def documents_with(self, keys: list[Key]) -> dict[int, list[Entity]]:
        """doc_id -> the entities in that document that match any of `keys`."""
        if not keys:
            return {}
        values = ", ".join("(?, ?)" for _ in keys)
        rows = self.conn.execute(
            "SELECT doc_id, text, label, start_char, end_char, source FROM entities"
            f" WHERE (norm, label) IN (VALUES {values}) ORDER BY doc_id, start_char",
            [v for key in keys for v in key],
        ).fetchall()
        found: dict[int, list[Entity]] = {}
        for r in rows:
            found.setdefault(r["doc_id"], []).append(
                Entity(r["text"], r["label"], r["start_char"], r["end_char"], r["source"])
            )
        return found

    # ---- embeddings ------------------------------------------------------

    def keys_without_vectors(self) -> list[Key]:
        rows = self.conn.execute(
            "SELECT DISTINCT e.norm, e.label FROM entities e"
            " LEFT JOIN entity_vectors v ON v.norm = e.norm AND v.label = e.label"
            " WHERE v.norm IS NULL"
        ).fetchall()
        return [(r["norm"], r["label"]) for r in rows]

    def save_vectors(self, keys: list[Key], vectors: np.ndarray) -> None:
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO entity_vectors (norm, label, vec) VALUES (?, ?, ?)",
                [(n, l, v.astype(np.float32).tobytes()) for (n, l), v in zip(keys, vectors)],
            )

    def vectors(self, label: str | None = None) -> tuple[list[Key], np.ndarray]:
        """Embeddings of entities that still appear in at least one document."""
        sql = (
            "SELECT v.norm, v.label, v.vec FROM entity_vectors v WHERE EXISTS"
            " (SELECT 1 FROM entities e WHERE e.norm = v.norm AND e.label = v.label)"
        )
        params: list = []
        if label:
            sql += " AND v.label = ?"
            params.append(label)
        rows = self.conn.execute(sql, params).fetchall()
        keys = [(r["norm"], r["label"]) for r in rows]
        if not rows:
            return keys, np.zeros((0, 0), dtype=np.float32)
        return keys, np.vstack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])
