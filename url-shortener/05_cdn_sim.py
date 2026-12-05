"""
Phase 5: CDN Edge Cache Simulation

Multi-tier caching: CDN edges sit in front of the origin shortener.
Each edge is an independent cache (like a real CDN POP in a different city).

Traffic follows Zipfian distribution: 20% of URLs get 80% of traffic.
This is WHY CDN works — if traffic were uniform, caching would be useless.

  Client ──► Edge Node (TTL cache) ──► Origin (shortener + write-through cache)
                │                            │
           95% hit here               <5% reach here

Trade-off: CDN TTL vs freshness.
  Long TTL  → less origin load, but stale data if URL is deleted/changed
  Short TTL → fresher data, but more origin load

For URL shorteners: long TTL is safe because redirects are effectively immutable.

Open source tools for real CDN (not coded, try these independently):
  - Nginx: proxy_cache directive for HTTP caching
  - Varnish: purpose-built HTTP cache with VCL config

Run: python 05_cdn_sim.py
"""
import time
import random
import threading
from collections import OrderedDict

from base62 import encode
from snowflake_gen import SnowflakeGenerator


class EdgeNode:
    """Simulates a CDN edge cache (one geographic POP).

    Each edge has its own independent cache with TTL-based expiry.
    On miss, calls the origin server.
    """

    def __init__(self, name: str, ttl_seconds: float = 300.0):
        self.name = name
        self.ttl = ttl_seconds
        self.cache: dict[str, tuple[str, float]] = {}  # key → (value, expire_time)
        self.hits = 0
        self.misses = 0
        self.lock = threading.Lock()

    def get(self, key: str) -> str | None:
        """Check local cache. Returns value if found and not expired, else None."""
        with self.lock:
            if key in self.cache:
                value, expires_at = self.cache[key]
                if time.monotonic() < expires_at:
                    self.hits += 1
                    return value
                else:
                    del self.cache[key]  # Expired
            self.misses += 1
            return None

    def put(self, key: str, value: str):
        with self.lock:
            self.cache[key] = (value, time.monotonic() + self.ttl)

    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0.0

    def invalidate(self, key: str):
        """Purge a key from this edge (simulates CDN purge API)."""
        with self.lock:
            self.cache.pop(key, None)


class Origin:
    """The origin server — a URL shortener with write-through cache."""

    def __init__(self):
        self.store: dict[str, str] = {}
        self.id_gen = SnowflakeGenerator(datacenter_id=0, machine_id=1)
        self.requests = 0

    def create(self, long_url: str) -> str:
        from base62 import encode
        code = encode(self.id_gen.generate())
        self.store[code] = long_url
        return code

    def resolve(self, short_code: str) -> str | None:
        self.requests += 1
        return self.store.get(short_code)

    def delete(self, short_code: str):
        self.store.pop(short_code, None)


class CDNSimulator:
    """Simulates a CDN with multiple edge nodes in front of an origin."""

    def __init__(self, num_edges: int = 4, ttl: float = 300.0):
        self.origin = Origin()
        self.edges = [
            EdgeNode(name, ttl)
            for name in [f"edge-{region}" for region in
                        ["us-east", "us-west", "eu-west", "ap-south"][:num_edges]]
        ]

    def create(self, long_url: str) -> str:
        return self.origin.create(long_url)

    def resolve(self, short_code: str, edge_index: int | None = None) -> str | None:
        """Resolve through CDN. edge_index simulates geographic routing."""
        if edge_index is None:
            edge_index = random.randint(0, len(self.edges) - 1)
        edge = self.edges[edge_index]

        # Check edge cache
        result = edge.get(short_code)
        if result is not None:
            return result

        # Cache miss → origin
        result = self.origin.resolve(short_code)
        if result is not None:
            edge.put(short_code, result)
        return result


def zipfian_distribution(num_items: int, num_requests: int, skew: float = 1.1) -> list[int]:
    """Generate request indices following Zipfian distribution.

    Zipfian: rank-k item gets frequency proportional to 1/k^s.
    Result: a few items (popular URLs) get most of the traffic.
    """
    # Pre-compute weights
    weights = [1.0 / (i + 1) ** skew for i in range(num_items)]
    total = sum(weights)
    probs = [w / total for w in weights]

    # Use cumulative distribution for sampling
    cum_probs = []
    cumulative = 0.0
    for p in probs:
        cumulative += p
        cum_probs.append(cumulative)

    indices = []
    for _ in range(num_requests):
        r = random.random()
        # Binary search for the bucket
        lo, hi = 0, len(cum_probs) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if cum_probs[mid] < r:
                lo = mid + 1
            else:
                hi = mid
        indices.append(lo)

    return indices


# ==================== DEMO ====================
if __name__ == "__main__":

    random.seed(42)  # Reproducible results
    NUM_URLS = 200
    NUM_REQUESTS = 100_000
    NUM_EDGES = 4

    print("=" * 60)
    print("  CDN EDGE CACHE SIMULATION")
    print("=" * 60)

    # --- Create URLs ---
    cdn = CDNSimulator(num_edges=NUM_EDGES, ttl=300.0)
    codes = []
    for i in range(NUM_URLS):
        code = cdn.create(f"https://example.com/article/{i}")
        codes.append(code)

    # --- Zipfian traffic simulation ---
    print(f"\n--- Zipfian Traffic: {NUM_REQUESTS:,} requests across {NUM_EDGES} edges ---\n")
    print(f"  URLs: {NUM_URLS}, Requests: {NUM_REQUESTS:,}")
    print(f"  Distribution: Zipfian (20% of URLs get ~80% of traffic)\n")

    # Generate Zipfian request pattern
    request_indices = zipfian_distribution(NUM_URLS, NUM_REQUESTS)

    # Simulate requests
    for idx in request_indices:
        cdn.resolve(codes[idx])  # Random edge selection inside

    # --- Per-edge stats ---
    total_edge_hits = sum(e.hits for e in cdn.edges)
    total_edge_misses = sum(e.misses for e in cdn.edges)
    overall_hit_rate = total_edge_hits / (total_edge_hits + total_edge_misses)

    for edge in cdn.edges:
        total = edge.hits + edge.misses
        print(f"  {edge.name:>12}: {total:>6} reqs | "
              f"hits: {edge.hits:>6} | misses: {edge.misses:>4} | "
              f"hit rate: {edge.hit_rate():.1%}")

    print(f"\n  Overall CDN hit rate: {overall_hit_rate:.1%}")
    print(f"  Origin requests:     {cdn.origin.requests:,} "
          f"({cdn.origin.requests/NUM_REQUESTS:.1%} of total)")
    print(f"  CDN absorbed:        {total_edge_hits:,} "
          f"({total_edge_hits/NUM_REQUESTS:.1%} of total)")

    # --- Top URL frequency ---
    print(f"\n--- Traffic Distribution (top 10 URLs) ---\n")
    from collections import Counter
    freq = Counter(request_indices)
    for rank, (idx, count) in enumerate(freq.most_common(10), 1):
        pct = count / NUM_REQUESTS * 100
        bar = "█" * int(pct)
        print(f"  #{rank:>2} URL[{idx:>3}]: {count:>6} reqs ({pct:.1f}%) {bar}")
    top20_pct = sum(c for _, c in freq.most_common(NUM_URLS // 5)) / NUM_REQUESTS
    print(f"\n  Top 20% of URLs received {top20_pct:.1%} of traffic (Zipfian)")

    # --- Cache invalidation / staleness demo ---
    print(f"\n--- Cache Staleness Demo ---\n")
    # Create a URL and let it get cached at all edges
    stale_code = cdn.create("https://example.com/original-destination")
    for i in range(NUM_EDGES):
        cdn.resolve(stale_code, edge_index=i)  # Warm all edges

    # "Delete" the URL at origin
    cdn.origin.delete(stale_code)
    print(f"  Deleted '{stale_code}' from origin")
    print(f"  Origin resolve: {cdn.origin.resolve(stale_code)}  (gone)")

    # Edges still serve stale data!
    stale_results = []
    for i, edge in enumerate(cdn.edges):
        result = edge.get(stale_code)
        stale_results.append(result)
        status = "STALE ⚠️" if result is not None else "expired"
        print(f"  {edge.name}: {result}  ({status})")

    stale_count = sum(1 for r in stale_results if r is not None)
    print(f"\n  {stale_count}/{NUM_EDGES} edges still serve deleted URL")
    print(f"  This is the TTL trade-off: edges serve stale data until TTL expires.")
    print(f"  For URL shorteners this is usually OK — redirects rarely change.")
    print(f"  Options: short TTL (more origin load) or purge API (CDN-specific).")

    # --- Open source tools ---
    print(f"""
{'=' * 60}
  GOING FURTHER: Real CDN Tools
{'=' * 60}

  Nginx (proxy_cache):
    location / {{
        proxy_pass http://shortener-origin:8000;
        proxy_cache_valid 301 302 1h;
    }}

  Varnish (VCL):
    sub vcl_backend_response {{
        set beresp.ttl = 1h;
    }}

  Both sit in front of a Python HTTP shortener and cache redirects.
  Try it: run your shortener on localhost:8000, put nginx in front.
""")

    # --- Self-check ---
    print("=== Self-Check ===\n")
    assert overall_hit_rate > 0.90, f"CDN hit rate too low: {overall_hit_rate:.1%}"
    print(f"  ✓ CDN hit rate > 90% ({overall_hit_rate:.1%})")
    assert cdn.origin.requests < NUM_REQUESTS * 0.10, "Origin saw too many requests"
    print(f"  ✓ Origin saw < 10% of requests ({cdn.origin.requests/NUM_REQUESTS:.1%})")
    assert stale_count > 0, "Staleness demo should show stale edges"
    print(f"  ✓ Staleness demonstrated: {stale_count} edges served deleted URL")
    print("  ✓ All assertions passed")
