import sqlite3
import json
import os
from datetime import datetime, timezone
import os

DB_PATH = "/tmp/ndr_rescue.db" if os.environ.get("VERCEL") else "ndr_rescue.db"

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,
        awb TEXT NOT NULL,
        tms_api_key TEXT NOT NULL,
        brand_name TEXT DEFAULT 'Default D2C Brand',
        customer_name TEXT,
        customer_phone TEXT,
        ndr_reason TEXT,
        language TEXT DEFAULT 'en',
        state TEXT DEFAULT 'AWAITING_REPLY',
        outcome TEXT,
        human_takeover INTEGER DEFAULT 0,
        opted_out INTEGER DEFAULT 0,
        reminder_sent INTEGER DEFAULT 0,
        pending_action_json TEXT,
        pii_map_json TEXT DEFAULT '{}',
        total_tokens INTEGER DEFAULT 0,
        cost_inr REAL DEFAULT 0.0,
        created_at TEXT,
        updated_at TEXT,
        resolved_at TEXT
    );

    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id TEXT NOT NULL,
        sender TEXT NOT NULL,
        raw_text TEXT NOT NULL,
        masked_text TEXT,
        guardrail_status TEXT DEFAULT 'PASS',
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS timeline_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        awb TEXT NOT NULL,
        conversation_id TEXT,
        event_type TEXT NOT NULL,
        details_json TEXT,
        created_at TEXT
    );
    """)
    conn.commit()
    conn.close()

def log_event(awb: str, event_type: str, details: dict, conversation_id: str = None):
    conn = get_conn()
    conn.execute(
        "INSERT INTO timeline_events (awb, conversation_id, event_type, details_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (awb, conversation_id, event_type, json.dumps(details, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    conn.close()
