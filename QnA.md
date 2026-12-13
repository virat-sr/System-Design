# System Design Q&A

Interview-ready answers collected while building these projects. Each question has two answers:
- **Simple:** what you'd say to anyone. It should be clear and correct.
- **Technical:** the senior-level answer, with the trade-offs, numbers and failure modes an interviewer probes for.

Tags: 🟢 SDE 1 · 🔵 SDE 2 · 🟣 SDE 3 / Senior · 🟠 Staff

---

## Rate Limiter

### Fundamentals

#### 🟢 What is a rate limiter, and why do we need one?
**Simple:** It's a gatekeeper that caps how many requests a client may make in a period of time. Over the limit, the request is rejected with HTTP 429 "Too Many Requests". Its job is to stop one client from overloading a service that everyone shares.

**Technical:** It protects shared capacity (CPU, DB connections, downstream quotas) from abuse and from accidents: buggy retry loops, scrapers, brute-force logins. It enforces **fairness** between tenants, backs **business tiers** (free vs paid), and keeps us under **third-party limits** we must respect (e.g. a payment provider at 100 rps). It belongs with load shedding and backpressure: the limiter is per *client*, while load shedding protects the server whoever the caller is.

#### 🟢 What should a rejected client receive?
**Simple:** HTTP 429 with a `Retry-After` header saying how long to wait.

**Technical:** Put `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset` on **every** response, not only the rejections. Well-behaved clients can then slow down *before* they hit 429, which cuts wasted traffic. A 429 must not consume quota. Clients should retry with **exponential backoff plus jitter** (randomness), so they don't all retry at the same instant (a "thundering herd").

---

### Token Bucket

#### 🟢 Explain the token bucket algorithm.
**Simple:** Each client has a bucket of tokens. Tokens drip in at a fixed rate, up to a maximum. Each request takes one token. If the bucket is empty, the request is rejected.

**Technical:** Two parameters: `capacity` (the maximum burst) and `refill_rate` (the sustained rate in tokens/sec). The state per key is `(tokens: float, last_refill: timestamp)`, so it's O(1) in time and memory. Per request: `tokens = min(capacity, tokens + elapsed × rate)`, then take 1 if `tokens ≥ 1`. It **separates burst tolerance from average rate**, which a fixed window can't express. Used by AWS API Gateway (rate + burst), Stripe and many others.

#### 🟢 What do `capacity` and `refill_rate` each control?
**Simple:** Capacity is how many requests a client can fire at once. Refill rate is how many per second they get over the long run.

**Technical:** Choose them independently from real traffic. Set `capacity` from the legitimate burst, e.g. a mobile app firing 8 calls on launch, plus headroom. Set `refill_rate` from the sustainable per-client load your backend can afford. `capacity = 1` removes bursting entirely, so the limiter becomes a pure rate limiter.

#### 🔵 What's the most requests a token bucket allows in a time T?
**Simple:** A full bucket's worth, plus everything that refills during T.

**Technical:** `max(T) = capacity + refill_rate × T`. With capacity 10 and rate 2/s, the first 5 s allow 10 + 2×5 = **20**. Use this formula to state worst-case load on the backend, and to explain why a token bucket isn't an exact "N per window": in any window of length W it can allow up to `capacity + rate × W`.

#### 🔵 How would you configure "1,000 requests/hour, never more than 20 at once"?
**Simple:** Bucket size 20, refilled at 1,000 per hour.

**Technical:** `capacity = 20`, `refill_rate = 1000 / 3600 ≈ 0.278 tokens/sec` (≈ 1 token every 3.6 s). Watch the units: the rate is per **second**. The worst-case hour is 20 + 1000 = 1,020. If the contract demands exactly ≤ 1,000 per hour, use a sliding window log instead.

#### 🟢 What is lazy refill, and why use it?
**Simple:** Instead of a timer adding tokens every second, we work out how many tokens *would have* arrived when the next request shows up, and add them then.

**Technical:** A timer costs O(number of keys) every tick, even for idle users, and adds threads plus timer drift. Lazy refill costs O(1) per request and nothing for idle keys. It gives the same result because the refill is linear in time: `elapsed × rate` is exactly what the timer would have added, and nobody looks at the bucket between requests. Its one downside: an idle client always comes back to a **full** burst.

#### 🟢 Why are tokens a float and not an int?
**Simple:** So partial tokens aren't thrown away.

**Technical:** 0.5 s at 1 token/s gives 0.5 tokens. With an int, that truncates to 0, and the client gets less than the promised rate. If the request gap × rate is always below 1, they may *never* get a token. In Redis or other distributed stores you can avoid float drift by storing integer milli-tokens or microsecond timestamps.

#### 🟢 Why cap tokens at `capacity`?
**Simple:** Otherwise an idle user saves up unlimited tokens and can send a giant burst.

**Technical:** Without `min(capacity, …)`, a client idle for a day builds up 86,400 tokens and can send them all in one second, which defeats the burst limit and can overload the backend. The cap is what *makes* `capacity` mean "maximum burst".

#### 🟢 Why must a rejected request take no token?
**Simple:** Otherwise retrying while blocked would keep pushing the client further into debt.

**Technical:** A "subtract, then check" implementation drives `tokens` negative on every rejection. A client retrying in a tight loop reaches −50 and needs 50 s of *silence* before it's allowed again, far beyond the stated limit. Rejections must be side-effect-free. This also makes 429s cheap: there's no write. In Redis that means one fewer write on the hot path.

#### 🟢 Why use a monotonic clock instead of the system time?
**Simple:** System time can jump backwards; a monotonic clock never does.

**Technical:** Wall-clock time (`time.time()`) is changed by NTP corrections or by an operator. A backward jump makes `elapsed` negative, which *removes* tokens; a forward jump hands out free tokens. `time.monotonic()` only moves forward, but its starting point is arbitrary and it's **per machine**, so readings can't be compared across servers. A distributed limiter therefore uses one shared clock, such as Redis `TIME` inside the Lua script.

#### 🔵 When is token bucket the wrong choice?
**Simple:** When you need perfectly smooth traffic, or an exact count per window.

**Technical:**
- (1) The downstream needs a constant rate: use a **leaky bucket** or a queue to smooth the output.
- (2) A contract or legal limit says "≤ N per calendar window": use a **sliding window log** for exact counts.
- (3) Billing or quotas (monthly API calls) are counters, not rate limiters.
- (4) Waiting to get a full burst back is exploitable for some abuse cases, e.g. login attempts. Use lower capacity there, or a stricter algorithm.

---

### Algorithm comparison

#### 🔵 Why does a fixed window counter have the boundary problem?
**Simple:** The counter resets at the edge of each window, so a client can use a full quota just before the reset and another just after.

**Technical:** With 100/min, 100 requests at 12:00:59 plus 100 at 12:01:00 gives **200 in about 1 s**: 2× the limit, concentrated into a spike. The fix is to stop resetting at hard edges: a sliding window log (exact), a sliding window counter (weighted estimate) or a token bucket (continuous refill).

#### 🔵 Compare the main algorithms.
**Simple:** Token bucket allows controlled bursts. Leaky bucket smooths traffic. Fixed window is simplest but leaky at edges. Sliding log is exact but uses more memory. Sliding counter is a cheap approximation.

**Technical:**

| Algorithm | Bursts | Accuracy | Memory per key | Typical use |
|---|---|---|---|---|
| Token bucket | Allowed, up to `capacity` | Rate-accurate, not window-exact | 2 numbers | Public APIs (default choice) |
| Leaky bucket | Smoothed away | Constant output rate | Queue or 2 numbers | Protecting fragile downstreams |
| Fixed window | 2× at boundaries | Poor at edges | 1 counter | Simple internal limits |
| Sliding window log | None beyond the limit | Exact | O(limit) timestamps (~16 B each) | Strict contracts, low limits |
| Sliding window counter | Small | Approximate (assumes even spread) | 2 counters | High scale, good-enough accuracy |

---

### Concurrency & distribution

#### 🔵 Is a token bucket thread-safe? What breaks?
**Simple:** Not by itself. Two requests at the same moment can both see the last token and both get through.

**Technical:** Read-check-subtract is a **race condition**:

```
A reads 1, B reads 1, A writes 0, B writes 0  →  2 allowed with 1 token
```

The refill-plus-consume must be **atomic** (happen as one indivisible step). In-process, use a lock per bucket rather than one global lock, so different users don't block each other. Creating buckets also races: two threads can create two buckets for a new key. Use double-checked locking or an atomic `LoadOrStore` (Go `sync.Map`).

#### 🔵 Why doesn't an in-memory limiter work with multiple servers?
**Simple:** Each server keeps its own count, so a user spread over 10 servers gets 10 times the limit.

**Technical:** The load balancer spreads one client's requests over N instances, each holding its own bucket, so the effective limit becomes N × limit. Fix it with **shared state** (Redis), or with sticky routing (pin a client to one instance; fragile under scaling and failover). With Redis, the check must stay atomic across machines. Use a **Lua script**: Redis runs one script at a time, so read-refill-consume can't interleave. That's one round trip (~0.3 ms in the same data centre) inside a < 1 ms budget.

#### 🟣 What happens when Redis is down: fail open or fail closed?
**Simple:** Fail open means allow everything; fail closed means block everything. Choose per API, based on which is worse.

**Technical:** Make it configurable **per rule**. Most APIs fail open with an alert: availability matters more than strict limits for a few minutes. Auth and payment endpoints fail closed, because abuse there is costlier than downtime. A middle ground is a **local in-memory fallback** (at most N × limit, but bounded). Always put a short timeout (~tens of ms) and a **circuit breaker** on the Redis call. A slow Redis is worse than a dead one: it adds latency to every request.

---

### Architecture

#### 🟣 Should the rate limiter be its own microservice?
**Simple:** Usually not at first. A library inside the app is faster and simpler. Make it a service when many apps in different languages need it.

**Technical:** Split something into a service only when it differs in **scaling, deploy cadence, failure isolation, ownership or language**. A remote limiter adds a network hop (app → limiter → Redis instead of app → Redis), which roughly doubles the added latency and adds a new thing that can fail. A central service, or gateway enforcement such as Envoy's global rate limit service over gRPC, wins when there are many polyglot services, edge enforcement is needed, or a platform team owns policy. The **rules/config** service is a good separate service: rare writes, the hot path never touches it (rules cached with a TTL), and traffic keeps flowing on cached rules when it's down.

#### 🟠 Library, sidecar, central service or API gateway: how do you choose?
**Simple:** It depends on how many services need it, how fast it must be, and who owns it.

**Technical:**
- **Library:** fastest, no extra hop, but one implementation per language and policy spread across apps.
- **Sidecar** (a helper process next to each app, e.g. Envoy in a service mesh): language-agnostic, a local hop only, more moving parts.
- **Central service:** one policy, central ownership, but a network hop and a dependency every request has to call.
- **Gateway:** stops abuse at the edge before it costs anything, but can't make limits based on app-level context.

Decide with **measured** P99 latency and failure behaviour (see Step 10), not intuition.

---

### Code design (LLD)

#### 🟢 Why inject a clock instead of calling `time.monotonic()` directly?
**Simple:** So tests can control time without waiting.

**Technical:** **Dependency injection** of time makes tests deterministic. A `FakeClock.advance(100)` simulates 100 s in 0 real seconds, exactly, with no flaky `sleep()`. It also makes the time source swappable: Redis `TIME` in the distributed version.

#### 🔵 Protocol vs ABC in Python: when do you use which?
**Simple:** ABC means "you must inherit from me". Protocol means "anything with the right methods fits".

**Technical:** `ABC` is **nominal typing**: subclasses explicitly declare that they *are* an algorithm, and instantiation fails if an abstract method is missing. That's good for a family you own (the rate-limit Strategy). `Protocol` is **structural typing**, like Go interfaces: any object with `now() -> float` is a `Clock`, including third-party classes you can't modify. That's good for small capability interfaces.

#### 🔵 Why does `allow()` take no user or key argument?
**Simple:** A bucket only tracks its own tokens; something else decides which bucket belongs to which user.

**Technical:** **Single responsibility.** The algorithm owns rate maths for one key. The `RateLimiter` owns the key → instance mapping, creating instances (factory), concurrency for that mapping, and eviction. That split lets the state move to Redis, or the algorithm be swapped (Strategy pattern), without touching the other side.

#### 🔵 Why should tests check behaviour rather than internal fields?
**Simple:** So you can change how the code works inside without rewriting the tests.

**Technical:** Assert only through the public contract (`allow()` → True/False over a controlled timeline). Tests that read `_tokens` lock you into one implementation and break on refactors such as moving to integer milli-tokens or Redis state. Name each test after the rule it protects and the bug it catches, so a failure explains itself.
