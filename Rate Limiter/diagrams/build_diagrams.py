"""Generate the HLD and LLD diagrams as .excalidraw files.

Tooling only (not part of the step-by-step learning code).
Run:  python3 "Rate Limiter/diagrams/build_diagrams.py"

Why a generator instead of hand-drawing?
  - Diagrams change as each step lands (status colours: done / in progress /
    planned). Editing STATUS below and re-running keeps them in sync with the code.
  - Output is plain JSON, so it diffs in git and opens in excalidraw.com
    (File > Open) or the VS Code / JetBrains Excalidraw extension.
Caveat: re-running overwrites manual edits made in the Excalidraw UI.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

OUT = Path(__file__).parent
random.seed(7)  # stable ids/seeds -> re-running gives a minimal git diff

# ---- palette: one meaning per colour, explained in each diagram's legend ----
DONE, WIP, PLANNED = "#b2f2bb", "#ffec99", "#e9ecef"
GO, PY, REDIS, INFRA = "#a5d8ff", "#ffec99", "#ffc9c9", "#e9ecef"
STROKE = "#1e1e1e"

# Step status: update as we finish steps, then re-run.
STATUS = {"clock": DONE, "base": DONE, "token_bucket": WIP}


class Scene:
    """Collects Excalidraw elements and writes the file."""

    def __init__(self) -> None:
        self.els: list[dict] = []
        self.n = 0

    def _id(self) -> str:
        self.n += 1
        return f"el{self.n}"

    def _base(self, kind: str, x, y, w, h, **kw) -> dict:
        el = {
            "id": self._id(), "type": kind, "x": x, "y": y, "width": w, "height": h,
            "angle": 0, "strokeColor": kw.get("stroke", STROKE),
            "backgroundColor": kw.get("bg", "transparent"), "fillStyle": "solid",
            "strokeWidth": kw.get("sw", 2), "strokeStyle": kw.get("style", "solid"),
            "roughness": 1, "opacity": 100, "groupIds": [], "frameId": None,
            "roundness": kw.get("roundness"), "seed": random.randint(1, 2**31),
            "version": 1, "versionNonce": random.randint(1, 2**31), "isDeleted": False,
            "boundElements": [], "updated": 1, "link": None, "locked": False,
        }
        self.els.append(el)
        return el

    def _text(self, text, x, y, size, family, align, container=None, color=STROKE) -> dict:
        lines = text.split("\n")
        w = max(len(l) for l in lines) * size * (0.6 if family == 3 else 0.55)
        h = len(lines) * size * 1.25
        el = self._base("text", x, y, w, h, stroke=color)
        el.update({"text": text, "originalText": text, "fontSize": size,
                   "fontFamily": family, "textAlign": align, "verticalAlign": "middle",
                   "containerId": container["id"] if container else None,
                   "lineHeight": 1.25, "autoResize": True})
        if container:
            container["boundElements"].append({"type": "text", "id": el["id"]})
        return el

    def text(self, text, x, y, size=20, family=1, color=STROKE) -> dict:
        return self._text(text, x, y, size, family, "left", color=color)

    def box(self, text, x, y, w=0, h=0, bg=INFRA, kind="rectangle", size=16,
            family=2, align="center", style="solid") -> dict:
        """Shape with bound text; grows to fit the text if w/h are too small."""
        lines = text.split("\n")
        tw = max(len(l) for l in lines) * size * (0.6 if family == 3 else 0.55)
        th = len(lines) * size * 1.25
        pad = 60 if kind == "diamond" else 28
        w, h = max(w, tw + pad), max(h, th + pad * 0.8)
        shape = self._base(kind, x, y, w, h, bg=bg, style=style,
                           roundness={"type": 3} if kind == "rectangle" else None)
        tx = x + (w - tw) / 2 if align == "center" else x + 14
        self._text(text, tx, y + (h - th) / 2, size, family, align, container=shape)
        return shape

    def arrow(self, a, b, label=None, side_a="r", side_b="l", via=(), style="solid",
              head="arrow") -> dict:
        """Arrow from a side of `a` to a side of `b`, optional elbow points `via`."""
        def anchor(el, side):
            cx, cy = el["x"] + el["width"] / 2, el["y"] + el["height"] / 2
            return {"r": (el["x"] + el["width"], cy), "l": (el["x"], cy),
                    "t": (cx, el["y"]), "b": (cx, el["y"] + el["height"])}[side]

        (x0, y0), (x1, y1) = anchor(a, side_a), anchor(b, side_b)
        pts = [(x0, y0), *via, (x1, y1)]
        el = self._base("arrow", x0, y0, abs(x1 - x0), abs(y1 - y0), style=style,
                        roundness={"type": 2})
        el.update({"points": [[px - x0, py - y0] for px, py in pts],
                   "startBinding": {"elementId": a["id"], "focus": 0, "gap": 4},
                   "endBinding": {"elementId": b["id"], "focus": 0, "gap": 4},
                   "startArrowhead": None, "endArrowhead": head,
                   "lastCommittedPoint": None})
        a["boundElements"].append({"type": "arrow", "id": el["id"]})
        b["boundElements"].append({"type": "arrow", "id": el["id"]})
        if label:
            mx, my = pts[len(pts) // 2 - 1] if len(pts) > 2 else ((x0 + x1) / 2, (y0 + y1) / 2)
            lw = max(len(l) for l in label.split("\n")) * 14 * 0.55
            self._text(label, mx - lw / 2, my - 10, 14, 2, "center", container=el)
        return el

    def legend(self, x, y, items) -> None:
        self.text("Legend", x, y, 18)
        for i, (colour, name, style) in enumerate(items):
            self._base("rectangle", x, y + 32 + i * 34, 28, 22, bg=colour, style=style)
            self.text(name, x + 40, y + 32 + i * 34, 16, 2)

    def save(self, name: str) -> None:
        doc = {"type": "excalidraw", "version": 2, "source": "build_diagrams.py",
               "elements": self.els,
               "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None},
               "files": {}}
        (OUT / name).write_text(json.dumps(doc, indent=1))
        print("wrote", OUT / name)


# =============================================================================
# LLD: classes inside one process (Python Steps 1-4, ported to Go in Step 3)
# =============================================================================
def lld() -> None:
    s = Scene()
    s.text("Rate Limiter: LLD (classes, Steps 1-4)", 40, -40, 32)

    # Interfaces (row 1). Dashed arrows = "implements".
    clock = s.box("«Protocol» Clock\n+ now() -> float", 40, 60, 260, 0,
                  bg=STATUS["clock"], family=3)
    algo = s.box("«ABC» RateLimitAlgorithm\n+ allow() -> bool", 560, 60, 320, 0,
                 bg=STATUS["base"], family=3)

    # Clock implementations (row 2, left).
    mono = s.box("MonotonicClock\nnow(): time.monotonic()", 0, 260, 0, 0,
                 bg=STATUS["clock"], family=3, size=14)
    fake = s.box("FakeClock  (tests)\nnow()\nadvance(seconds)", 230, 260, 0, 0,
                 bg=STATUS["clock"], family=3, size=14)
    for c in (mono, fake):
        s.arrow(c, clock, side_a="t", side_b="b", style="dashed", head="triangle")

    # Algorithms (row 2, right). TokenBucket shows its full state.
    tb = s.box("TokenBucket  [Step 1]\n- capacity: int\n- refill_rate: float\n"
               "- _tokens: float\n- _last_refill: float\n- _clock: Clock\n"
               "+ allow() -> bool\n- _refill()", 470, 260, 0, 0,
               bg=STATUS["token_bucket"], family=3, size=14, align="left")
    s.arrow(tb, algo, side_a="t", side_b="b", style="dashed", head="triangle")
    s.arrow(tb, clock, "uses", side_a="l", side_b="r",
            via=[(440, 340), (440, 105)])

    step2 = ["FixedWindow", "SlidingWindowLog", "SlidingWindowCounter", "LeakyBucket"]
    for i, name in enumerate(step2):
        b = s.box(f"{name}\n[Step 2]", 740 + i * 215, 260,
                  200, 0, bg=PLANNED, family=3, size=14, style="dashed")
        s.arrow(b, algo, side_a="t", side_b="b", style="dashed", head="triangle")

    # Orchestration (row 3).
    rl = s.box("RateLimiter  [Step 3]\n- factory: () -> RateLimitAlgorithm\n"
               "- store: dict[key, RateLimitAlgorithm]\n- per-bucket lock\n"
               "+ allow(key) -> bool", 470, 560, 0, 0, bg=PLANNED, family=3,
               size=14, align="left", style="dashed")
    s.arrow(rl, tb, "1 instance per key\n(made by factory)", side_a="t", side_b="b")
    comp = s.box("CompositeLimiter  [Step 4]\n[(key_extractor, RateLimiter)...]\n"
                 "+ allow(request): ALL must pass", 470, 760, 0, 0, bg=PLANNED,
                 family=3, size=14, align="left", style="dashed")
    s.arrow(comp, rl, "IP / user / API key", side_a="t", side_b="b")

    # allow() flow for the token bucket (right side).
    fx = 1740
    s.text("TokenBucket.allow()", fx, 60, 22)
    f1 = s.box("request", fx + 60, 110, 180, 0, bg=INFRA)
    f2 = s.box("_refill()\nnow = clock.now()   # read ONCE\nelapsed = now - _last_refill\n"
               "_tokens = min(capacity,\n   _tokens + elapsed * rate)\n_last_refill = now",
               fx, 210, 0, 0, bg=WIP, family=3, size=14, align="left")
    f3 = s.box("_tokens >= 1 ?", fx + 30, 440, 240, 120, bg=WIP, kind="diamond")
    f4 = s.box("_tokens -= 1\nreturn True", fx - 140, 620, 0, 0, bg=DONE, family=3)
    f5 = s.box("return False\n(take nothing → 429)", fx + 230, 620, 0, 0,
               bg=REDIS, family=3)
    s.arrow(f1, f2, side_a="b", side_b="t")
    s.arrow(f2, f3, side_a="b", side_b="t")
    s.arrow(f3, f4, "yes", side_a="l", side_b="t", via=[(fx - 60, 500)])
    s.arrow(f3, f5, "no", side_a="r", side_b="t", via=[(fx + 340, 500)])

    s.legend(40, 560, [(DONE, "done", "solid"), (WIP, "in progress", "solid"),
                       (PLANNED, "planned", "dashed")])
    s.text("dashed arrow ▷ = implements", 40, 700, 16, 2)
    s.save("lld.excalidraw")


# =============================================================================
# HLD: services and data flow (Steps 5-10)
# =============================================================================
def hld() -> None:
    s = Scene()
    s.text("Rate Limiter: HLD (services, Steps 5-10)", 40, -60, 32)

    client = s.box("Client\n(Locust load gen)", -20, 300, 170, 80, bg=INFRA)
    lb = s.box("nginx\nload balancer :8080", 260, 300, 180, 80, bg=INFRA)
    s.arrow(client, lb, "HTTP")

    apps = []
    for i, y in enumerate((170, 300, 430)):
        a = s.box(f"go-app-{i + 1}  [Step 5]\nnet/http + RateLimit middleware\n"
                  "limiter = in-process library", 540, y, 300, 90, bg=GO)
        s.arrow(lb, a)
        apps.append(a)

    redis = s.box("Redis  [Step 7]\nshared counters\nLua via EVALSHA (atomic)\n"
                  "TIME = shared clock", 960, 290, 240, 110, bg=REDIS)
    for a in apps:
        s.arrow(a, redis)
    s.text("1 round trip / check\nvia Toxiproxy in Step 8\n(latency, resets, outage)",
           960, 420, 14, 2, color="#868e96")

    rules = s.box("py-rules-service  [Step 6]\nFastAPI + SQLite\nPUT /admin/rules/{id}\n"
                  "GET /rules  (ETag)", 540, 620, 300, 110, bg=PY)
    s.arrow(apps[2], rules, "poll 60 s, cache locally\n(keeps serving if down)",
            side_a="b", side_b="t")
    admin = s.box("Admin", 200, 640, 180, 70, bg=INFRA)
    s.arrow(admin, rules, "change limits\n(no deploy)")

    # Step 10: the same library behind gRPC, at the edge.
    envoy = s.box("Envoy (edge)  [Step 10c]\nglobal rate-limit filter", 260, 20, 0, 80,
                  bg=INFRA, style="dashed")
    svc = s.box("go-ratelimit-svc  [Step 10]\ngRPC ShouldRateLimit\nsame library + Lua",
                700, 10, 0, 100, bg=GO, style="dashed")
    s.arrow(envoy, svc, "gRPC, 20 ms deadline", style="dashed")
    s.arrow(svc, redis, side_a="r", side_b="t", via=[(1080, 60)], style="dashed")

    # What the middleware does on every request.
    s.box("Middleware, per request:\n1. identify client: API key → user → IP\n"
          "2. allowlist / denylist (local, Step 9)\n3. resolve rule from local cache\n"
          "4. atomic check in Redis (1 RTT)\n5. X-RateLimit-* headers;\n"
          "   429 + Retry-After, or pass", 1280, 160, 0, 0, bg="#f8f9fa",
          family=3, size=14, align="left")

    s.legend(1280, 470, [(GO, "Go service", "solid"), (PY, "Python service", "solid"),
                         (REDIS, "Redis", "solid"), (INFRA, "infra / external", "solid"),
                         (INFRA, "Step 10 experiment", "dashed")])
    s.save("hld.excalidraw")


if __name__ == "__main__":
    lld()
    hld()
