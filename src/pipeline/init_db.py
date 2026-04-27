"""初始化 Evidence 索引数据库（SQLite）。

运行方式：
    python src/pipeline/init_db.py
"""
import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DB_PATH = Path(os.getenv("EVIDENCE_DB_PATH", "data/evidence/doc_index.db"))


def init_db(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS evidence_index (
                uri           TEXT PRIMARY KEY,
                source_file   TEXT NOT NULL,
                section_path  TEXT,
                fragment_text TEXT,
                created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                doc_type      TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_uri_prefix
                ON evidence_index(substr(uri, 1, 30));

            CREATE TABLE IF NOT EXISTS doc_registry (
                doc_id      INTEGER PRIMARY KEY AUTOINCREMENT,
                standard_id TEXT NOT NULL UNIQUE,
                title       TEXT NOT NULL,
                file_path   TEXT NOT NULL,
                doc_type    TEXT NOT NULL,
                priority    INTEGER DEFAULT 2,
                dimension   TEXT,
                chunk_count INTEGER DEFAULT 0,
                indexed_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        # 幂等追加 doc_id 列（SQLite 不支持 IF NOT EXISTS on ADD COLUMN）
        cols = {row[1] for row in conn.execute("PRAGMA table_info(evidence_index)")}
        if "doc_id" not in cols:
            conn.execute(
                "ALTER TABLE evidence_index ADD COLUMN doc_id INTEGER REFERENCES doc_registry(doc_id)"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_evidence_doc ON evidence_index(doc_id)"
        )
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS extraction_results (
                result_id    INTEGER PRIMARY KEY AUTOINCREMENT,
                chunk_uri    TEXT NOT NULL,
                extractor    TEXT NOT NULL,
                turtle_text  TEXT NOT NULL,
                is_valid     INTEGER DEFAULT 0,
                confidence   REAL,
                status       TEXT DEFAULT 'pending',
                extracted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_extr_chunk
                ON extraction_results(chunk_uri);
            CREATE INDEX IF NOT EXISTS idx_extr_status
                ON extraction_results(status);
        """)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS validation_results (
                val_id           INTEGER PRIMARY KEY AUTOINCREMENT,
                result_id        INTEGER NOT NULL UNIQUE,
                has_evidence_uri INTEGER NOT NULL DEFAULT 0,
                has_confidence   INTEGER NOT NULL DEFAULT 0,
                needs_arb        INTEGER NOT NULL DEFAULT 0,
                arb_decision     TEXT DEFAULT 'pending',
                arb_turtle       TEXT,
                validated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_val_result
                ON validation_results(result_id);
            CREATE INDEX IF NOT EXISTS idx_val_arb
                ON validation_results(needs_arb, arb_decision);
        """)
        # 幂等追加 arb_note 列
        vr_cols = {row[1] for row in conn.execute("PRAGMA table_info(validation_results)")}
        if "arb_note" not in vr_cols:
            conn.execute("ALTER TABLE validation_results ADD COLUMN arb_note TEXT")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS human_reviews (
                review_id    INTEGER PRIMARY KEY AUTOINCREMENT,
                result_id    INTEGER NOT NULL UNIQUE REFERENCES extraction_results(result_id),
                decision     TEXT NOT NULL CHECK(decision IN ('accept','reject','repair')),
                turtle_text  TEXT,
                note         TEXT,
                reviewer_id  TEXT NOT NULL DEFAULT 'default',
                reviewed_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_hr_result ON human_reviews(result_id);
        """)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS kb_versions (
                version_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                tag          TEXT NOT NULL UNIQUE,
                ttl_path     TEXT NOT NULL,
                triple_count INTEGER NOT NULL DEFAULT 0,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()
        print(f"Evidence DB initialized: {db_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
