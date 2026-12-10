# Novel to Comics

Make an illustrated, offline comic without rewriting the book.

## Get started

1. Open your book’s folder in Claude Code, Codex, or a skill-capable GitHub Copilot agent.
2. Paste this request:

   ```text
   Install or update https://github.com/quocchungthan/novel-to-comics and make me a comic.
   ```

3. Choose **First 3 chapters** or **Whole book**. The assistant handles the storyboard, illustrations, language checks, and visual review.
4. Open the finished reader. To move it to another device, unzip the supplied comic ZIP and open `comic/index.html`.

Foundry is optional: when available and approved, the assistant prefers it for new artwork, but neither Foundry nor an API key is required. If it is unavailable or declined, the assistant can use another suitable tool or draw offline. The assistant asks before uploading material or spending money.

To install the optional FLUX.2 Pro image skill alongside the comic skill, run `python -IB install.py --client copilot --with-foundry-media` (use the appropriate client). It reads an existing endpoint and key locally; installation makes no network calls. See [Foundry media](skills/foundry-media/SKILL.md) for approval, configuration, and usage.

Next time in Claude Code, type **`/novel-to-comics`** in any book folder.

**Inputs:** DRM-free EPUB, TXT, Markdown, HTML, DOCX, ODT, and FB2. PDF, scans, and older formats may need a local converter or OCR. Python 3.8+ is required. No image API key is required. Ask for the illustrated demo if you don’t have a book yet.

<details>
<summary>Installation instructions for the assistant</summary>

Keep the original book folder as your working directory. Clone this repository to a new temporary folder and inspect `install.py`.

```sh
python3 -IB "<clone>/install.py" --client claude
```

Use `codex` or `copilot` for those clients; on Windows use `py -3 -IB`. Load the installed `SKILL.md` and continue in the **same turn**. Show the scope picker; don’t stop at installation or at a rough layout. If the slash menu is stale, use `/reload-skills` where available or restart the client.

</details>

[Production guide](skills/novel-to-comics/docs/production.md) · [Validation](VALIDATION.md) · [MIT license](LICENSE)
