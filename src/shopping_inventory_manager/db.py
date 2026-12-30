import sqlite3
import os
from pathlib import Path

DB_PATH = os.environ.get('APP_DB_PATH', str(Path(__file__).resolve().parent.parent.parent / 'app.db'))
SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / 'schema.sql'
SEED_PATH = Path(__file__).resolve().parent.parent.parent / 'seed.sql'

def get_db():
    # FastAPI may run setup, the handler and cleanup on different worker
    # threads. Each request still owns a separate connection.
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON;')
    try:
        yield conn
    finally:
        conn.close()

def init_db(seed: bool = True):
    conn = sqlite3.connect(DB_PATH)
    conn.execute('PRAGMA foreign_keys = ON;')
    with open(SCHEMA_PATH, 'r', encoding='utf-8') as f:
        conn.executescript(f.read())
    # Migrate databases created before named shopping lists and category estimates.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(purchase_items)")}
    migrations = {
        "list_id": "TEXT NOT NULL DEFAULT 'list_default'",
        "estimated_category_id": "TEXT",
        "category_estimation_source": "TEXT",
        "category_estimation_confidence": "REAL",
    }
    for column, definition in migrations.items():
        if column not in columns:
            conn.execute(f"ALTER TABLE purchase_items ADD COLUMN {column} {definition}")
    conn.execute(
        "INSERT OR IGNORE INTO shopping_lists (id, name) VALUES ('list_default', '買い物リスト')"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_purchase_items_list_status ON purchase_items(list_id, status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_purchase_items_estimated_category ON purchase_items(estimated_category_id)")
    if seed and SEED_PATH.exists():
        with open(SEED_PATH, 'r', encoding='utf-8') as f:
            conn.executescript(f.read())
    conn.commit()
    conn.close()

if __name__ == '__main__':
    init_db()
    print(f'Database initialized at {DB_PATH}')
