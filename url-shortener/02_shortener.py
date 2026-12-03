"""
Phase 2: Core URL Shortener Service (FastAPI)

Two endpoints:
  POST /shorten  → takes long URL, returns short code
  GET  /{code}   → 302 redirect to original URL

Schema (production-oriented):
  short_code   TEXT PRIMARY KEY  — the hot path, every resolve hits this
  snowflake_id INTEGER           — sortable, keeps creation order for analytics
  long_url     TEXT NOT NULL     — the destination
  created_by   TEXT              — who created it (nullable for anonymous)
  created_at   REAL              — unix timestamp
  expires_at   REAL              — optional expiration (NULL = never)
  is_active    INTEGER DEFAULT 1 — soft delete (0 = disabled, still in DB)

No deduplication: same long URL → different short codes (privacy).
No click tracking yet — that's V2 (async, separate table, not on the hot path).

Run: uv run uvicorn 02_shortener:app --reload
Test: curl -X POST http://localhost:8000/shorten -H "Content-Type: application/json" -d '{"url": "https://example.com"}'
"""
import sqlite3
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, HttpUrl

from base62 import encode
from snowflake_gen import SnowflakeGenerator


# ============================================================
# Database
# ============================================================

DB_PATH = "urls.db"

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")  # better concurrent reads
    return conn

def init_db(conn: sqlite3.Connection):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS urls (
            short_code   TEXT PRIMARY KEY,
            snowflake_id INTEGER NOT NULL,
            long_url     TEXT NOT NULL,
            created_by   TEXT,
            created_at   REAL NOT NULL,
            expires_at   REAL,
            is_active    INTEGER DEFAULT 1
        )
    """)
    conn.commit()

db = get_db()
init_db(db)
id_gen = SnowflakeGenerator(datacenter_id=0, machine_id=1)


# ============================================================
# Request / Response models
# ============================================================

class ShortenRequest(BaseModel):
    url: HttpUrl                  # validates it's a real URL
    created_by: str | None = None
    expires_in_seconds: int | None = None  # optional TTL

class ShortenResponse(BaseModel):
    short_code: str
    short_url: str
    long_url: str


# ============================================================
# FastAPI app
# ============================================================

app = FastAPI(title="URL Shortener", version="0.1.0")


@app.post("/shorten", response_model=ShortenResponse)
def shorten(req: ShortenRequest):
    """Create a short URL."""
    snowflake_id = id_gen.generate()
    short_code = encode(snowflake_id)
    now = time.time()
    expires_at = now + req.expires_in_seconds if req.expires_in_seconds else None

    try:
        db.execute(
            """INSERT INTO urls (short_code, snowflake_id, long_url, created_by, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (short_code, snowflake_id, str(req.url), req.created_by, now, expires_at),
        )
        db.commit()
    except sqlite3.IntegrityError:
        # Snowflake collision (practically impossible, but handle it)
        raise HTTPException(status_code=409, detail="Short code collision. Retry.")

    return ShortenResponse(
        short_code=short_code,
        short_url=f"http://localhost:8000/{short_code}",
        long_url=str(req.url),
    )


@app.get("/{code}")
def resolve(code: str):
    """Redirect to the original URL."""
    row = db.execute(
        "SELECT long_url, is_active, expires_at FROM urls WHERE short_code = ?",
        (code,),
    ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Short URL not found")

    long_url, is_active, expires_at = row

    if not is_active:
        raise HTTPException(status_code=410, detail="This link has been deactivated")

    if expires_at and time.time() > expires_at:
        raise HTTPException(status_code=410, detail="This link has expired")

    # 302 (not 301) — preserves analytics ability for V2
    return RedirectResponse(url=long_url, status_code=302)


@app.delete("/{code}")
def deactivate(code: str):
    """Soft-delete: deactivate a short URL without removing from DB."""
    result = db.execute(
        "UPDATE urls SET is_active = 0 WHERE short_code = ? AND is_active = 1",
        (code,),
    )
    db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Short URL not found or already inactive")
    return {"status": "deactivated", "short_code": code}


# ==================== DEMO (non-server) ====================
if __name__ == "__main__":
    import os, sys

    # If run directly, do a quick self-test without starting the server
    test_db = "test_urls.db"
    test_conn = sqlite3.connect(test_db, check_same_thread=False)
    init_db(test_conn)
    db = test_conn  # shadow module-level db for this test

    print("=== Phase 2: Core Shortener (FastAPI) ===\n")

    # Create
    sid = id_gen.generate()
    code = encode(sid)
    db.execute(
        "INSERT INTO urls (short_code, snowflake_id, long_url, created_at) VALUES (?, ?, ?, ?)",
        (code, sid, "https://example.com/test", time.time()),
    )
    db.commit()
    print(f"  Created: {code} -> https://example.com/test")

    # Resolve
    row = db.execute("SELECT long_url FROM urls WHERE short_code = ?", (code,)).fetchone()
    print(f"  Resolved: {code} -> {row[0]}")
    assert row[0] == "https://example.com/test"

    # No dedup
    sid2 = id_gen.generate()
    code2 = encode(sid2)
    db.execute(
        "INSERT INTO urls (short_code, snowflake_id, long_url, created_at) VALUES (?, ?, ?, ?)",
        (code2, sid2, "https://example.com/test", time.time()),
    )
    db.commit()
    print(f"  Same URL, different code: {code2}")
    assert code != code2
    print(f"  No deduplication (privacy) ✓")

    # Missing
    row = db.execute("SELECT long_url FROM urls WHERE short_code = ?", ("ZZZZZZZ",)).fetchone()
    assert row is None
    print(f"  Missing code returns None ✓")

    print(f"\n  Self-test passed ✓")
    print(f"\n  To run the server:")
    print(f"    uv run uvicorn 02_shortener:app --reload")
    print(f"\n  Then test with:")
    print(f'    curl -X POST http://localhost:8000/shorten -H "Content-Type: application/json" -d \'{{"url": "https://example.com"}}\'')

    # Cleanup
    test_conn.close()
    os.remove(test_db)
