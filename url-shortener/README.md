# URL Shortener (Bitly-style)

## What It Does
Takes `https://example.com/very/long/path?with=params` → `short.ly/dR3kG07`

## Architecture

```
  Client clicks short.ly/abc123
       │
       ▼
  ┌──────────────┐
  │  CDN Edge    │  95% hit, 302 redirect
  │  (4 POPs)    │  TTL: 5min, Zipfian traffic pattern
  └──────┬───────┘
         │ miss (~5%)
         ▼
  ┌──────────────┐
  │ Write-Through│  Sub-ms LRU lookup
  │   Cache      │  Warm from create() — no cold-miss stampede
  └──────┬───────┘
         │ miss (<1%)
         ▼
  ┌──────────────┐
  │ Shard Router │  Consistent hashing ring
  │              │  Add shards without reshuffling all keys
  └──┬───┬───┬───┘
     ▼   ▼   ▼
   DB0  DB1  DB2  DB3   (SQLite in demo, Postgres in production)
```

## Key Design Decisions

| Decision | Choice | Why |
|----------|--------|-----|
| Short code encoding | Base62 (not base64) | URL-safe, no +/= escaping |
| ID generation | Snowflake | 64-bit, sortable, no coordination |
| Deduplication | None | Privacy — different users get different codes |
| Caching strategy | Write-through | Bimodal access: links spike on creation |
| Redirect type | 302 (not 301) | Preserves click analytics |
| Sharding | Consistent hashing | Reshard without moving ~75% of keys |
| TOCTOU protection | DB PRIMARY KEY | The database IS the lock |

## Trade-Offs

- **Write-through vs lazy cache**: Write-through wastes space if URLs are never read. For URL shorteners, every URL gets read → write-through wins.
- **CDN TTL**: Long TTL = less origin load but stale on delete. Short TTL = fresh but more load. URL redirects are effectively immutable → long TTL is safe.
- **Consistent hashing**: More complex than hash-mod, but adding a shard moves only ~1/N keys instead of ~75%.

## Run

```bash
python 01_base62.py         # Base62 encoding demo
python 02_shortener.py      # Core create + resolve
python 03_caching.py        # Write-through vs lazy (THE demo)
python 04_sharding.py       # Hash-mod vs consistent hashing
python 05_cdn_sim.py        # CDN edge cache simulation
python 06_full_stack.py     # All layers + load test
uv run python test_shortener.py    # Tests
```

## Open Source CDN Tools (Optional Self-Study)

- **Nginx**: `proxy_cache` directive to cache 302 redirects
- **Varnish**: Purpose-built HTTP cache with VCL config language
