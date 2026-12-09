# Novel to Comics

Turn your book into a local web comic **without rewriting the words**. Your AI assistant directs the art; a small offline program preserves the original text, sets the lettering, and checks it before you read. No Foundry account, API key, or web server required.

## Start here — no commands needed

1. **[Download the ZIP](https://github.com/quocchungthan/novel-to-comics/archive/refs/heads/main.zip) and unzip it**, or clone this repository. Open that folder in an assistant that can read and write local files and run commands: for example Claude Code, a Codex coding agent, or GitHub Copilot in an editor’s agent mode. An ordinary chat window or a paid chat subscription by itself is not enough. The machine needs Python 3.8+; your assistant can check this before you start.
2. Put **one DRM-free text EPUB or UTF-8 `.txt` book** in `inbox/`. Keep its own filename. If you like, add reference pictures (PNG, JPEG, WebP) or just tell the assistant a mood: *“rainy, with blue shadows.”* No book yet? Ask to try the included two-chapter original demo, which comes with five finished illustrations.
3. Say: **“Use Novel to Comics to turn my book into a comic. Handle the setup for me.”** Your assistant should ask **“Would you like to try the first three chapters, or make the whole book?”** It should show you the result and stop for review. Say *“continue with the whole book in this style”* when you’re ready.

Open the `index.html` file the assistant gives you. It works offline. Ask for changes in plain language: *“Make the sky rose, keep the dark ink, and redraw the second panel.”* Your previous edition remains available.

**Art and privacy.** The built-in art is a fast, schematic storyboard—not a finished illustration of every scene. For a finished comic, the assistant can draw local SVG plates or use an image tool you approve. No external service is selected silently. This builder does not upload anything. Your AI assistant may still process material with its own provider; confirm its privacy settings and your rights before sharing a book. Generated pages contain the readable book text.

**Formats.** Reflowable EPUB 2/3 and plain text; not PDF, scanned pages, DRM, or fixed-layout comics. EPUB reading units follow the spine/available chapter structure and may be sections rather than literary chapters. In TXT, use `# Chapter title` lines to mark chapters; short unmarked text is one section; long unmarked manuscripts are split at paragraph breaks so you can still try a pilot. See [production notes](docs/production.md) for limits and customization.

<details><summary>Optional: try it yourself from a terminal</summary>

From the unzipped folder run `python3 -I comics.py --demo` (Windows: `py -3 -I comics.py --demo`). It will ask pilot or whole book. To use your own book, omit `--demo`. An agent that has already asked passes `--scope pilot` or `--scope whole`. No package installation is required. Run checks with `python3 -m unittest discover -s tests -v`.

</details>

[MIT license](LICENSE) for the toolkit and its original demo. It does not grant rights to anyone’s source books, references or commissioned artwork.
