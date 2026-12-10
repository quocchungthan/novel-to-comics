# Usage tracking for comic-from-issue

Sends cost, time and book-size data to the admin-netlify tracker. Lives under `.github/` on purpose: nothing here ships in `skills/`, so installed copies of the skill never report anywhere.

- `track_callback.py`: LiteLLM proxy callback. One spool line per model call (tokens incl. cached, latency, status). It has no token and no network access. The slot name is mapped to a price-table name by `TRACK_MODEL_MAP`; the secret deployment names are never recorded.
- `run_event.py start|finish`: run record (approach, status, duration, book size, GitHub run id) and upload of the spool. Image spend is an estimate from the final art (misses regenerated or failed calls).
- `tracker.py`: vendored client from admin-netlify.

Settings (environment `claude-online`): secrets `COMIC_TRACKER_URL`, `COMIC_TRACKER_TOKEN`; optional variable `TRACK_MODEL_MAP` (JSON, slot name to model name) when a secret points at another model. Without the secrets the run is simply untracked.
