# URL Shortener — Learning Log

> Personal study tracker. What I nailed, what I need to revise, and notes to study later.

---

## Phase 1: Base62 Encoding
**Date**: 2026-12-03

### What I Got Right ✅
- **Base62 vs base64**: Knew base62 uses `a-z A-Z 0-9` (26+26+10=62). Knew base64 is bad for URLs because of unsafe characters like `/`.
- **High-level caching design** (from earlier discussion): Described the full multi-layer caching flow — CDN edges → Redis → Postgres with LRU eviction, TTL, and write-through on create. Strong instinct.
- **ID generation options**: Recalled Snowflake, ticket server with batch pulls, Redis INCR. Correctly identified UUID downsides (storage, not sortable).
- **302 vs 301 redirect**: Picked 302 correctly — need analytics, can't let browser cache permanently.
- **TOCTOU at DB level**: Knew the DB constraint handles races, no separate app-level locking needed.

### What I Need to Revise 🔄
- **Why not raw Snowflake ID as short code?** Didn't know the answer. Reason: it works but it's 18 chars vs 11 chars. Base62 is compression — more symbols in alphabet = fewer digits for same number. Also leaks sequential ordering (enumerable).
- **Percent-encoding (%2F)**: Didn't know what `%2F` means. It's URL encoding — unsafe characters get encoded as `%` + hex ASCII code. `/` = ASCII 47 = hex `2F` = `%2F`. This is WHY base64 is bad for URLs: `a+b/c=` becomes `a%2Bb%2Fc%3D` (18 chars instead of 6).
- **Left-padding in base62**: Didn't understand the padding logic. `encode(5)` → `"0000005"` (pad to min 7 chars). Purpose: consistent URL length + slightly harder to guess.

### Study Notes 📖

**Base conversion — the core algorithm:**
```
To convert any number to base-N:
  1. divmod(num, N) → gives quotient and remainder
  2. remainder maps to a character in the alphabet
  3. repeat with the quotient until quotient = 0
  4. reverse the result (first remainder = last digit)

Example: 1000 in base62
  1000 ÷ 62 = 16 remainder 8  → '8'
    16 ÷ 62 =  0 remainder 16 → 'g'
  Result: "g8" (reversed from ['8','g'])
  Padded: "00000g8"
```

**URL encoding cheat sheet:**
```
Character   Hex    URL-encoded
/           2F     %2F
+           2B     %2B
=           3D     %3D
(space)     20     %20
```

**Why base62 for URL shorteners:**
- 62 chars, all URL-safe (no encoding needed)
- 7-char code = 62^7 = 3.5 trillion possible URLs
- Denser than decimal: 18-digit number → 11-char code
- Not base64: the `+`, `/`, `=` chars need percent-encoding in URLs

**E5 vs E6 terminology:**
- These are engineer levels (like Meta/Google bands)
- E5 = senior who knows WHAT to build
- E6 = staff who knows WHY and WHEN — pattern-aware, reasons about access patterns

### Code Written
- Wrote `encode()` pseudocode — got the full algorithm right: guard negatives, handle zero, divmod loop, collect remainders, reverse, pad.

### What I Got Right (Updated) ✅
- **encode() algorithm**: Nailed the full flow from pseudocode — non-negative guard, zero edge case, divmod loop with remainder lookup, reverse, left-pad to min length.

### Minor Correction 🔧
- Said "once number less than 0" — should be "once number equals 0". The quotient never goes negative (positive ÷ positive stays ≥ 0). Loop condition is `while num > 0`, not `while num >= 0`.

### What I Got Right (Updated 2) ✅
- **decode() algorithm**: Knew it's multiply-by-base-and-add using `ALPHABET.index(char)`. Got it in one shot.

### Open Questions
- None for Phase 1 — concepts solid, ready for Phase 2

---

## Phase 2: Core Shortener Service
**Date**: 2026-12-03
**Stack**: FastAPI + SQLite + Snowflake ID + Base62

### What I Got Right ✅
- **short_code as PRIMARY KEY**: Knew it's for uniqueness via DB constraint. Also raised the trade-off — what about sorting/analytics? Good instinct.
- **Production columns**: Got `created_at` and `created_by` immediately.
- **Click tracking deferral**: Decided to defer click analytics to V2 — not on the hot path. Right call: "slow analytics OK, don't hamper main service speed."
- **Snowflake collision reasoning**: Worked through that sign+timestamp can be same, and if timestamp is same then sequence matters. Knew the lock is the mechanism that prevents it. Right direction.

### What I Learned 🔄
- **PK trade-off**: `short_code TEXT PRIMARY KEY` is correct because the hot path is `WHERE short_code = ?` (100:1 read:write). Keep `snowflake_id` as a separate column for time-based sorting/analytics, but don't make it the PK.
- **Extra production columns beyond created_at/created_by**:
  - `expires_at` — optional link expiration (NULL = never)
  - `is_active` — soft delete (deactivate without removing from DB)
  - `click_count` — but NOT in this table at scale (every click = write = lock contention). Separate `clicks` table or stream to Kafka/async queue in V2.
- **PRAGMA journal_mode=WAL**: SQLite setting for better concurrent reads. Write-Ahead Logging lets readers not block writers.
- **HttpUrl (Pydantic)**: Validates the input is actually a URL, not random text. Trust boundary validation.
- **Snowflake collision is impossible by construction, not just "unlikely"**:
  - Lock serializes access → same ms gets different sequence numbers
  - Sequence overflow → wait for next ms → different timestamp
  - Only real collision risk: two generators with same (datacenter_id, machine_id) = misconfiguration, not algorithm failure
  - The `try/except IntegrityError` in code is defensive against deployment bugs, not against the algorithm

### Study Notes 📖

**Schema (production):**
```sql
CREATE TABLE urls (
    short_code   TEXT PRIMARY KEY,  -- hot path: resolve queries this
    snowflake_id INTEGER NOT NULL,  -- sortable for analytics
    long_url     TEXT NOT NULL,
    created_by   TEXT,              -- nullable (anonymous users)
    created_at   REAL NOT NULL,
    expires_at   REAL,              -- NULL = never expires
    is_active    INTEGER DEFAULT 1  -- soft delete
);
```

**FastAPI endpoints:**
```
POST /shorten        → creates short URL, returns {short_code, short_url, long_url}
GET  /{code}         → 302 redirect (not 301, preserves analytics for V2)
DELETE /{code}       → soft delete (is_active = 0)
```

**Why 302 not 301?**
- 301 = browser caches forever, never hits server again, lose analytics
- 302 = browser asks every time, can count clicks in V2

### V2 Backlog 🗓️
- [ ] Click tracking (async, separate table, not on hot path)
- [ ] Consider Kafka/Redis streams for click events at scale

### Code Written
- `02_shortener.py` — FastAPI app with POST/GET/DELETE, Pydantic models, SQLite with WAL

### Open Questions
- None — moving to Phase 3

---
