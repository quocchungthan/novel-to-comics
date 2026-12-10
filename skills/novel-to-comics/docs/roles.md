# Studio roles: who does what

The comic is made by **tiers**, not by model names. Use the host's own subagent/delegation tool when it has one; the reader configures nothing. If the host has no delegation, one assistant runs the same passes in order and the reviewer pass starts from a fresh context (re-open the sheets; don't reuse your own conclusions).

| Tier | Job | Never |
|---|---|---|
| **Producer** (mid) | Runs `comics.py`, storyboard, cast sheet, prompts, drawing, all paid-media decisions, resumes, final delivery. | Skip the review pass. |
| **Reviewer** (strongest available) | Looks at the rendered sheets and the storyboard with vision. Returns a short list: `panel id · defect · fix`. | Redraw, call paid media, or edit boards itself. |
| **Helper** (cheapest) | Mechanical work: converters, exact-text checks, resizing/validating files, sorting logs. | Receive credentials, call paid media, or approve anything. |

| Host | Producer | Reviewer | Helper |
|---|---|---|---|
| Claude Code | `sonnet` | `opus` | `haiku` |
| Codex | the mid-size model | the strongest model offered | the small/fast model |
| Copilot / other | the session's model | the strongest model offered | the small/fast model |

Use the host's model aliases, not version-pinned IDs. If the session already runs on the strongest model, it stays producer and the reviewer is a fresh-context pass; if only one model exists, use that for every tier.

## Loop

1. Producer finishes a batch (storyboard, then each art batch) and captures the sheet with `capture_argv`.
2. Reviewer gets the capture path(s), the board, and `studio.json` cast; it replies only with the defect list (wrong action, drifting face/costume, duplicated pose, dialogue covered, border or blank band in the image, text in art). Empty list = pass.
3. Producer fixes only the listed panels, reruns `resume_argv`, records the review with `record_argv` and `--evidence` pointing to the capture the reviewer saw.
4. **At most two rework rounds**, then deliver with the remaining defects stated. Paid regeneration stays inside the image count and cap the reader approved; never exceed it to satisfy a review.

The reviewer never uses `--human-reviewed`. Pass the reviewer only file paths and the short brief, never credentials, and no more of the book than the panels under review. The reader may say "no subagents" or "skip review": then run single-assistant and state that in the final report.
