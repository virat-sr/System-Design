# URL Shortener — Step-by-Step Walkthrough

Run each step in order. Read the output, then move to the next.

---

## Setup (once)

```bash
cd url-shortener

# Create a virtual env local to this project using uv
uv venv

# Sync dependencies (installs fastapi, uvicorn, redis into .venv/)
uv sync
```

**What this does:** Creates a `.venv/` folder inside `url-shortener/` with its own Python. `uv run` will automatically use this venv for all commands below — no need to `activate` manually.

**What `uv sync` installs:** Reads `pyproject.toml` and installs everything listed under `dependencies` into `.venv/`. Right now that's `fastapi`, `uvicorn`, and `redis`.

---

## Phase 1: Base62 Encoding

```bash
uv run python -X utf8 01_base62.py
```

**What this does:** Shows how a numeric Snowflake ID (18 digits) becomes a 7-character short code using base62 conversion. It's the same logic as converting decimal to hex — just with a 62-character alphabet (0-9, a-z, A-Z).

**What to look for:**
- The step-by-step divmod conversion of `1000` to base62
- Snowflake IDs compressing from 18 chars to 11 chars
- All 10,000 round-trip assertions passing

**Key insight:** Base62, not base64. The `+` and `/` in base64 aren't URL-safe (they become `%2B` and `%2F` in URLs).

---

## Phase 2: Core Shortener Service (FastAPI)

### Step 1: Run the self-test (no server needed)

```bash
uv run python -X utf8 02_shortener.py
```

**What this does:** Quick self-test — creates URLs in SQLite, resolves them, checks no-dedup and missing-code handling. Doesn't start a server.

### Step 2: Start the FastAPI server

```bash
uv run uvicorn 02_shortener:app --reload
```

**What this does:**
- `uvicorn` — ASGI server that runs FastAPI apps
- `02_shortener:app` — load the `app` object from `02_shortener.py`
- `--reload` — auto-restart when you edit the file (dev mode only)

The server starts at `http://localhost:8000`.

### Step 3: Create a short URL

Open another terminal (keep the server running):

```bash
curl -X POST http://localhost:8000/shorten -H "Content-Type: application/json" -d "{\"url\": \"https://example.com/very/long/path\"}"
```

**What this does:** Sends a POST request with a JSON body. The server generates a Snowflake ID, base62-encodes it, stores it in SQLite, and returns the short code.

**Response looks like:**
```json
{
  "short_code": "15GjDisX9VC",
  "short_url": "http://localhost:8000/15GjDisX9VC",
  "long_url": "https://example.com/very/long/path"
}
```

### Step 4: Test the redirect

```bash
curl -v http://localhost:8000/15GjDisX9VC
```

**What this does:** Hits the short URL. The `-v` flag shows headers so you can see the `302` redirect and `Location` header pointing to the original URL.

**What to look for in output:**
```
< HTTP/1.1 302
< location: https://example.com/very/long/path
```

### Step 5: Test deactivation (soft delete)

```bash
curl -X DELETE http://localhost:8000/15GjDisX9VC
```

**What this does:** Sets `is_active = 0` in the DB. The URL still exists but returns `410 Gone` on resolve.

### Step 6: Visit the auto-generated docs

Open in browser: `http://localhost:8000/docs`

**What this does:** FastAPI auto-generates Swagger UI docs from your Pydantic models and type hints. You can test all endpoints directly in the browser.

### Step 7: Stop the server

Press `Ctrl+C` in the terminal running uvicorn.

---

## Phase 3: Write-Through Cache with Redis

### Step 1: Start Redis via Docker

```bash
docker compose up -d
```

**What this does:**
- Reads `docker-compose.yml` in the current directory
- Pulls `redis:7-alpine` image (lightweight Alpine Linux + Redis 7)
- Starts a Redis container named `url-shortener-redis` on port 6379

**Docker Compose flags explained:**
- `-d` = detached mode (runs in background, gives your terminal back)

**Redis server flags in docker-compose.yml:**
```
--maxmemory 50mb              # Cap memory at 50MB
--maxmemory-policy allkeys-lru  # When full, evict least-recently-used keys
--save ""                     # Disable disk persistence (we're a cache, not a DB)
```

**Why these settings?**
- `allkeys-lru`: Redis is a CACHE here, not a database. When memory is full, throw out the oldest unused key. The DB (SQLite/Postgres) is the source of truth.
- `save ""`: No RDB snapshots, no AOF log. If Redis restarts, the cache is cold — that's fine, DB still has everything. Persistence would waste disk I/O for data we can rebuild.

### Step 2: Verify Redis is running

```bash
docker ps
```

**What to look for:** A row showing `url-shortener-redis` with status `Up`.

### Step 3: Test Redis from command line

```bash
docker exec -it url-shortener-redis redis-cli
```

**What this does:** Opens an interactive Redis shell inside the container. Try these commands:

```redis
PING                                          # → PONG (server is alive)
SET mykey "hello" EX 60                       # Set a key with 60s TTL
GET mykey                                     # → "hello"
TTL mykey                                     # → seconds remaining
INFO memory                                   # → memory usage stats
CONFIG GET maxmemory-policy                   # → allkeys-lru
QUIT                                          # exit
```

**Key Redis commands for URL shortener:**
```
SET <short_code> <long_url> EX <seconds>   # write-through: cache on create
GET <short_code>                            # resolve: check cache first
DEL <short_code>                            # deactivate: remove from cache
```

That's it. Three commands. Redis is a fast key-value store — keep it dumb and fast.

### Step 4: Test Redis from Python

```bash
uv run python -c "import redis; r = redis.Redis(); print(r.ping())"
```

**What this does:** Connects to Redis on `localhost:6379` (the default) and sends a PING. Should print `True`.

### Step 5: Run the caching demo

```bash
uv run python -X utf8 03_caching.py
```

**What to look for:**
- Lazy cache: DB reads > 0 under thundering herd
- Write-through: DB reads = 0 (cache was warm from `create()`)
- Redis stats: hit rate, memory usage

### Step 6: Start the FastAPI server with Redis caching

```bash
uv run uvicorn 03_caching:app --reload
```

Then test the same curl commands from Phase 2 — same endpoints, but now Redis sits in front of SQLite.

### Step 7: Watch Redis in real-time

While the server is running, open another terminal:

```bash
docker exec -it url-shortener-redis redis-cli MONITOR
```

**What this does:** Shows every command Redis receives in real-time. Create a short URL and watch the `SET` appear. Resolve it and watch the `GET`. This is how you debug cache behavior in production.

Press `Ctrl+C` to stop monitoring.

### Step 8: Check Redis memory and keys

```bash
docker exec -it url-shortener-redis redis-cli INFO memory
docker exec -it url-shortener-redis redis-cli DBSIZE
```

**What this does:** `INFO memory` shows how much RAM Redis is using. `DBSIZE` shows how many keys are stored.

### Step 9: Stop Redis (when done)

```bash
docker compose down
```

**What this does:** Stops and removes the Redis container. Data is gone (we disabled persistence — that's intentional).

---

## Phase 4: Sharding

```bash
uv run python -X utf8 04_sharding.py
```

**What this does:** Distributes URLs across 4 SQLite files (simulating 4 database shards). Then shows what happens when you add a 5th shard.

**What to look for:**
- Even distribution across 4 shards (each within ±10%)
- Hash-mod resharding: ~79% of keys move to the wrong shard
- Consistent hashing resharding: ~17% of keys move (close to theoretical 1/N = 20%)

**Key insight:** E5 picks `hash % N` and ships. E6 asks "what happens when N changes?" before writing a line of code.

---

## Phase 5: CDN Simulation

```bash
uv run python -X utf8 05_cdn_sim.py
```

**What this does:** Simulates 4 CDN edge nodes handling 100K requests with Zipfian traffic distribution (20% of URLs get 80% of traffic).

**What to look for:**
- 99%+ CDN hit rate — origin sees less than 1% of traffic
- Top URL gets ~21% of all requests (Zipfian power law)
- Staleness demo: deleted URL still served by edges until TTL expires

**Key insight:** CDN only works because traffic is Zipfian. Uniform traffic = 0% cache benefit for unique URLs.

---

## Phase 6: Full Stack + Load Test

```bash
uv run python -X utf8 06_full_stack.py
```

**What this does:** Wires all layers together (CDN → write-through cache → sharded DB) and runs a 50K-request load test.

**What to look for:**
- CDN absorbs ~96%, cache ~4%, DB ~0%
- Back-of-envelope: at 12K RPS, a single Postgres replica is enough
- Interview question ladder (Junior → Mid → Senior → E6)

---

## Tests

```bash
uv run python -X utf8 test_shortener.py
```

---

## Useful Docker Commands

```bash
docker compose up -d        # Start Redis in background
docker compose down          # Stop and remove Redis
docker compose logs redis    # View Redis logs
docker ps                    # List running containers
docker exec -it url-shortener-redis redis-cli           # Interactive Redis shell
docker exec -it url-shortener-redis redis-cli MONITOR   # Watch commands live
```

---

## Summary of Numbers

| Phase | Key Result |
|-------|-----------|
| 3 — Caching | Lazy: many DB reads. Write-through: **0**. One extra line. |
| 4 — Sharding | Hash-mod reshard: **79%** keys move. Consistent: **17%**. |
| 5 — CDN | **99%** edge hit rate. Origin sees <1%. |
| 6 — Full Stack | CDN 96% + cache 4% + DB 0% = single replica is enough. |

---

## Note on `-X utf8`

Windows uses cp1252 encoding by default. The demos use Unicode characters (arrows, check marks, box drawing). The `-X utf8` flag tells Python to use UTF-8 for stdout. If you get encoding errors, that flag is the fix.
