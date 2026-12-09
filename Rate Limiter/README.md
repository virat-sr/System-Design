# Rate Limiter: System Design

A rate limiter built step by step: algorithms in Python, then a concurrent and distributed limiter in Go, Redis, and a gRPC service.
For the full scope, the steps and the acceptance criteria, see [REQUIREMENTS.md](REQUIREMENTS.md).

## Diagrams

| File | Shows |
|---|---|
| [`diagrams/lld.excalidraw`](diagrams/lld.excalidraw) | Classes (Steps 1–4) + the `TokenBucket.allow()` flow, coloured by status: done / in progress / planned |
| [`diagrams/hld.excalidraw`](diagrams/hld.excalidraw) | Services and data flow (Steps 5–10): nginx, the Go apps, Redis, the rules service, the gRPC service and Envoy |

Open them in [excalidraw.com](https://excalidraw.com) (File → Open) or the VS Code / JetBrains Excalidraw extension.
They're generated, so edit `diagrams/build_diagrams.py` (for example `STATUS`) and re-run:

```bash
python3 "Rate Limiter/diagrams/build_diagrams.py"
```

## Progress

- [ ] Step 1: Strategy interface + Token Bucket (Python), *in progress*
- [ ] Step 2: Fixed Window, Sliding Log, Sliding Counter, Leaky Bucket (Python)
- [ ] Step 3: Go port, per-key isolation, thread safety
- [ ] Step 4: Composite limits, bursts, eviction (Go)
- [ ] Step 5: HTTP middleware + headers (Go)
- [ ] Step 6: Rules service (Python) + rule cache (Go)
- [ ] Step 7: Distributed with Redis + Lua
- [ ] Step 8: Failure modes (Toxiproxy)
- [ ] Step 9: Hot keys, allowlist and denylist
- [ ] Step 10: gRPC rate-limit service + Envoy
- [ ] Step 11: Multi-region and capacity write-up

---

## Python (Steps 1–2, 6)

We use [uv](https://docs.astral.sh/uv/) to manage the Python version, the virtual environment and the dependencies.

### Prerequisites

```bash
# install uv (once)
curl -LsSf https://astral.sh/uv/install.sh | sh     # or: brew install uv
```

### Setup

```bash
cd "Rate Limiter/python"
uv sync              # creates .venv/ and installs the dependencies and the dev group (pytest) from uv.lock
```

### Run the tests

```bash
uv run pytest                                  # all tests
uv run pytest -v                               # verbose: one line per test
uv run pytest tests/test_token_bucket.py       # a single file
uv run pytest -k burst                         # only tests whose name contains "burst"
uv run pytest -x                               # stop at the first failure
```

`uv run` runs the command inside the project's `.venv`, so you never need to activate it yourself.

### Other useful commands

| Command | What it does |
|---|---|
| `uv run python` | A REPL with the project importable (`from ratelimiter.clock import FakeClock`) |
| `uv add <pkg>` | Add a runtime dependency (updates `pyproject.toml` and `uv.lock`) |
| `uv add --dev <pkg>` | Add a dev-only dependency (test and lint tools) |
| `uv remove <pkg>` | Remove a dependency |
| `uv lock --upgrade` | Upgrade the locked versions |
| `uv sync` | Make `.venv` match `uv.lock` again (run after pulling) |

### Layout

```
python/
├── pyproject.toml         # project + pytest config (pythonpath=".", so tests import ratelimiter)
├── uv.lock                # exact versions, committed
├── ratelimiter/
│   ├── clock.py           # Clock protocol, MonotonicClock, FakeClock
│   └── algorithms/
│       └── base.py        # RateLimitAlgorithm (Strategy interface)
└── tests/
```

---

## Go (Steps 3–5, 7–10)

*Added in Step 3.*

## Docker / Redis (Steps 5+)

*Added in Step 5.*
