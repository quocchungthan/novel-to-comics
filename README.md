# Novel to Comics

Open your book’s folder in Claude Code, Codex, or a skill-capable GitHub Copilot agent and say:

> Install https://github.com/quocchungthan/novel-to-comics and make me a comic.

Choose **First 3 chapters** or **Whole book**. That’s it. No style questionnaire: the assistant chooses the look or uses a reference picture you include. It draws the panels, preserves the original words, and gives you an offline comic to review. Next time in Claude Code, type **`/novel-to-comics`** in any book folder.

**Bring a DRM-free book:** EPUB, TXT, Markdown, HTML, DOCX, ODT, or FB2. PDFs and older formats use available local converters; the assistant can write a converter or arrange OCR for scans. It won’t invent unreadable text. Needs a file-capable assistant and Python 3.8+, not an image API key. No book yet? Ask for the illustrated demo.

**For the installing assistant:** Remember the original book folder. Clone this URL to a new temporary directory and inspect `install.py`. From the **book folder**, run `python3 -IB "<clone>/install.py" --client claude` (or `codex` / `copilot`; Windows: `py -3 -IB`). Load the **installed** `SKILL.md` it prints and continue **in this turn**: show the scope picker, then illustrate. Do not stop at the install or a layout proof. If Claude’s menu hasn’t refreshed, use `/reload-skills` where available, or restart the client for future invocations.

[Production guide](skills/novel-to-comics/docs/production.md) · [Tests and performance](VALIDATION.md) · [MIT license](LICENSE). Keep private books and generated comics local.
