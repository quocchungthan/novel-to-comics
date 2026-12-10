#!/usr/bin/env python3
"""Run-level tracking for comic-from-issue.   run_event.py start | finish

start   makes the run id, records the approach, and exports TRACK_RUN_ID / TRACK_SPOOL via $GITHUB_ENV.
finish  records the outcome and book size, estimates image spend from the finished art, and uploads the spool.
Every step is best effort: with no tracker URL/token the events stay in the spool and nothing fails."""
import json, os, sys, time, uuid
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tracker import Tracker

RUNNER_TEMP = os.environ.get("RUNNER_TEMP", "/tmp")
SPOOL = os.environ.get("TRACK_SPOOL") or str(Path(RUNNER_TEMP) / "track-events.jsonl")
STATUS = {"success": "ok", "failure": "error", "cancelled": "cancelled"}


def _model_map():
    try:
        m = json.loads(os.environ.get("TRACK_MODEL_MAP") or "")
        if isinstance(m, dict): return m
    except ValueError:
        pass
    return {"opus-slot": "gpt-6.2-astra", "sonnet-slot": "gpt-6.2-sol", "haiku-slot": "gpt-5.4-mini"}


def start():
    run_id = str(uuid.uuid4())
    os.environ["TRACK_RUN_ID"] = run_id
    config = {"models": _model_map(), "image_model": "flux-2-pro",
              "skills_sha": (os.environ.get("GITHUB_SHA") or "")[:12]}
    t = Tracker(spool=SPOOL, book="issue-" + os.environ.get("ISSUE", "?"), scope="pilot", config=config,
                label="comic-from-issue " + config["skills_sha"])
    t.start()
    t.flush()
    env = os.environ.get("GITHUB_ENV")
    if env:
        with open(env, "a") as f:
            f.write(f"TRACK_RUN_ID={run_id}\nTRACK_SPOOL={SPOOL}\nTRACK_APPROACH={t.approach}\nTRACK_T0={t.started_at}\n")


def finish():
    t = Tracker(spool=SPOOL, book="issue-" + os.environ.get("ISSUE", "?"), scope="pilot")
    t.approach = os.environ.get("TRACK_APPROACH") or None
    if os.environ.get("TRACK_T0"):
        t.started_at = os.environ["TRACK_T0"]
        try:   # this is a new process: derive the elapsed time from the recorded start
            elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(t.started_at)).total_seconds()
            t.t0 = time.monotonic() - max(0.0, elapsed)
        except ValueError:
            pass
    ws = next((p.parent for p in sorted(Path("work/novel-to-comics-work").glob("*/last-run.json"))), None)
    from tracker import book_stats
    stats = book_stats(ws) if ws else {}
    images = stats.get("images") or 0
    if images:   # an estimate from the finished art: it misses regenerated or failed calls, which can still bill
        with t.call("foundry", "flux-2-pro", "art", purpose="estimate-from-final-art") as c:
            c.update(images=images, meta={"estimated": True})
    status = STATUS.get(os.environ.get("JOB_STATUS", ""), "error")
    t.finish(status=status, workspace=ws, outcome=os.environ.get("JOB_STATUS"))
    # t.finish() flushed already; a second flush is harmless and retries anything left in the spool
    t.flush()


if __name__ == "__main__":
    {"start": start, "finish": finish}[sys.argv[1]]()
