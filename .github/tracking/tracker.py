# Vendored from quocchungthan/admin-netlify tracker/client/tracker.py (one local change: TRACK_RUN_ID). Keep in sync by hand.
"""Fire-and-forget cost/time tracker client. Stdlib only.

Never raises into the pipeline: every event is appended to a local JSONL spool
first, then flushed to the tracker. Failed sends stay in the spool and are
retried on the next flush. Server dedupes on event id.

Env: COMIC_TRACKER_URL (e.g. https://xxx.vercel.app), COMIC_TRACKER_TOKEN
     Optional (set automatically in GitHub Actions): GITHUB_RUN_ID,
     GITHUB_RUN_ATTEMPT, GITHUB_SHA
"""
import json, os, time, uuid, urllib.request, hashlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

def _now(): return datetime.now(timezone.utc).isoformat()

def approach_id(config: dict) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:16]


def book_stats(workspace) -> dict:
    """Size of the book and of what was rendered, read from the pipeline workspace.
    words/pages/images/panels/chapters = rendered scope; book_* = whole book."""
    import re
    ws = Path(workspace)
    out = {}
    def load(name):
        try: return json.loads((ws / name).read_text())
        except Exception: return {}
    def words(paras):
        n = 0
        for p in paras:
            t = p if isinstance(p, str) else (p.get("text") or "") if isinstance(p, dict) else ""
            n += len(t.split())
        return n
    chapters = load("source.json").get("chapters", [])
    last = load("last-run.json"); lang = load("language-report.json")
    # A pilot workspace only holds the rendered chapter in source.json, so prefer
    # the whole-book figures the pipeline recorded elsewhere.
    out["book_chapters"] = last.get("chapters_detected") or len(chapters)
    lw = sum((lang.get("evidence_words") or {}).values()) + (lang.get("unclassified_words") or 0)
    out["book_words"] = lw or sum(words(c.get("paragraphs", [])) for c in chapters)
    pages = panels = rw = 0; rendered = 0
    for b in sorted((ws / "boards").glob("c*.json")):
        m = re.match(r"c(\d+)", b.stem)
        try: ps = json.loads(b.read_text()).get("panels", [])
        except Exception: continue
        rendered += 1; panels += len(ps)
        pages += max((p.get("page", 0) for p in ps), default=0)
        if m and 0 < int(m.group(1)) <= len(chapters):
            rw += words(chapters[int(m.group(1)) - 1].get("paragraphs", []))
    out.update(chapters=rendered, panels=panels, pages=pages, words=rw,
               images=last.get("unique_illustration_files", panels),
               output_bytes=last.get("bytes"))
    return out

class Tracker:
    def __init__(self, spool="tracker-events.jsonl", book=None, scope=None, config=None, label=None):
        self.spool = Path(spool)
        self.url = os.environ.get("COMIC_TRACKER_URL", "").rstrip("/")
        self.token = os.environ.get("COMIC_TRACKER_TOKEN", "")
        self.run_id = os.environ.get("TRACK_RUN_ID") or str(uuid.uuid4())   # shared by the start step, the proxy callback and the finish step
        self.t0 = time.monotonic()
        self.started_at = _now()
        self.book, self.scope = book, scope
        self.approach = approach_id(config) if config is not None else None
        if config is not None:
            self._emit({"type": "approach", "id": self.approach, "label": label, "config": config})

    def _emit(self, ev):
        ev.setdefault("id", str(uuid.uuid4()))
        try:
            with self.spool.open("a") as f: f.write(json.dumps(ev) + "\n")
        except OSError:
            pass

    def _run_event(self, status, **extra):
        gh = os.environ.get("GITHUB_RUN_ID")
        self._emit({"type": "run", "id": self.run_id, "book": self.book, "scope": self.scope,
                    "approach_id": self.approach, "status": status, "started_at": self.started_at,
                    "gh_run_id": int(gh) if gh else None,
                    "gh_run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", 1)) if gh else None,
                    "git_sha": os.environ.get("GITHUB_SHA"), **extra})

    def start(self): self._run_event("running")

    def finish(self, status="ok", panels_total=None, panels_accepted=None, workspace=None, **meta):
        stats = book_stats(workspace) if workspace else {}
        self._run_event(status, ended_at=_now(), duration_s=round(time.monotonic() - self.t0, 3),
                        panels_total=panels_total, panels_accepted=panels_accepted, meta=meta, **stats)
        self.flush()

    @contextmanager
    def call(self, provider, model, step, purpose=None, panel_id=None, attempt=1):
        """with t.call('anthropic','claude-sonnet-5-5','script') as c: ...; c.update(input_tokens=.., output_tokens=..)
        `model` should be the real provider/deployment name, NOT a gateway alias that can be repointed;
        unknown names are mapped server-side through the model_aliases table."""
        rec = {"type": "call", "run_id": self.run_id, "provider": provider, "model": model,
               "step": step, "purpose": purpose, "panel_id": panel_id, "attempt": attempt}
        t = time.monotonic()
        class _C(dict):
            def update_usage(s, usage):  # Anthropic usage object or dict
                g = (lambda k: getattr(usage, k, None)) if not isinstance(usage, dict) else usage.get
                s.update(input_tokens=g("input_tokens"), output_tokens=g("output_tokens"),
                         cache_read_tokens=g("cache_read_input_tokens"),
                         cache_write_tokens=g("cache_creation_input_tokens"))
            def update_from_litellm(s, resp):
                """A LiteLLM (or OpenAI-style) response: usage, the model the provider reports, and LiteLLM's own cost.
                The cost is stored only as a cross-check (gateway_cost_usd); the price table stays the source of truth."""
                usage = resp.get("usage") if isinstance(resp, dict) else getattr(resp, "usage", None)
                if usage: s.update_usage_openai(usage)
                hidden = (resp.get("_hidden_params") if isinstance(resp, dict) else getattr(resp, "_hidden_params", None)) or {}
                cost = hidden.get("response_cost") if isinstance(hidden, dict) else None
                if isinstance(cost, (int, float)) and cost >= 0: s["gateway_cost_usd"] = float(cost)
                returned = resp.get("model") if isinstance(resp, dict) else getattr(resp, "model", None)
                if returned: s["meta"] = {**s.get("meta", {}), "model_returned": str(returned)[:100]}
            def update_usage_openai(s, usage):
                """OpenAI / Azure Foundry GPT usage (Chat Completions or Responses API).
                OpenAI counts cached tokens INSIDE the prompt total, so bill them once:
                input = prompt - cached, cache_read = cached. Reasoning tokens are already in the output count."""
                def g(o, k):
                    return o.get(k) if isinstance(o, dict) else getattr(o, k, None)
                prompt = g(usage, "prompt_tokens")
                if prompt is None: prompt = g(usage, "input_tokens")
                out = g(usage, "completion_tokens")
                if out is None: out = g(usage, "output_tokens")
                det = g(usage, "prompt_tokens_details") or g(usage, "input_tokens_details")
                cached = (g(det, "cached_tokens") if det else None) or 0
                s.update(input_tokens=None if prompt is None else max(0, prompt - cached), output_tokens=out,
                         cache_read_tokens=cached or None)
        c = _C()
        try:
            yield c
            rec["status"] = c.pop("status", "ok")
        except BaseException:
            rec["status"] = "error"; raise
        finally:
            rec.update(c); rec["latency_ms"] = int((time.monotonic() - t) * 1000); rec["ts"] = _now()
            self._emit(rec)

    def quality(self, kind, verdict=None, score=None, panel_id=None, notes=None):
        self._emit({"type": "quality", "run_id": self.run_id, "kind": kind, "verdict": verdict,
                    "score": score, "panel_id": panel_id, "notes": notes, "ts": _now()})

    def flush(self, batch=50):
        if not (self.url and self.token and self.spool.exists()): return
        try:
            lines = [l for l in self.spool.read_text().splitlines() if l.strip()]
            keep = []
            for i in range(0, len(lines), batch):
                chunk = lines[i:i + batch]
                body = json.dumps({"events": [json.loads(l) for l in chunk]}).encode()
                req = urllib.request.Request(self.url + "/api/ingest", body, {
                    "content-type": "application/json", "authorization": "Bearer " + self.token})
                try:
                    urllib.request.urlopen(req, timeout=15).read()
                except Exception:
                    keep += chunk
            self.spool.write_text("".join(l + "\n" for l in keep))
        except Exception:
            pass
