import sqlite3
import os
from pathlib import Path

DB_PATH = os.environ.get('APP_DB_PATH', str(Path(__file__).resolve().parent.parent.parent / 'app.db'))
SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / 'schema.sql'
SEED_PATH = Path(__file__).resolve().parent.parent.parent / 'seed.sql'

def get_db():
    conn = sqlite3.connect(DB_PATH)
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
    if seed and SEED_PATH.exists():
        with open(SEED_PATH, 'r', encoding='utf-8') as f:
            conn.executescript(f.read())
    conn.commit()
    conn.close()

if __name__ == '__main__':
    init_db()
    print(f'Database initialized at {DB_PATH}')
