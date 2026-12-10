---
name: foundry-media
description: Generate one image with an existing Microsoft Foundry FLUX.2 Pro deployment. Use when asked to create Foundry artwork or when another skill needs a hosted image tool.
user-invocable: true
---

# Foundry media

This skill uses `generate.py` beside this file and Python 3.8+. It does not install an SDK, create a deployment, or discover prices. The default configuration is `~/.secrets-foundry/flux2pro.url` and `~/.secrets-foundry/flux2pro.key`; never print or copy their contents. The endpoint must be the Azure FLUX.2 Pro provider endpoint. An alternate configuration directory and deployment name can be supplied with `--config-dir` and `--model`.

Before any request, obtain explicit user approval for the provider, the prompt and reference material leaving the machine, the number of images, and a spending cap. Do not send sensitive or confidential material. Do not assume a price, quantity, or budget; if the price or cap cannot be established, stop. A single invocation creates exactly one image. `--approved` records that the assistant already obtained approval, not a substitute for it. Never silently retry or switch providers after a failure.

Write the approved prompt to a local UTF-8 file. Then run the script by its absolute path:

```
python -IB "<skill directory>/generate.py" --prompt-file "<prompt file>" --output "<new image.png>" --approved
```

For consistency, optionally pass up to eight `--reference "<image>"` arguments; these images are uploaded with the prompt and must be included in the approval. Calls can take minutes (default wait 290 s; `--timeout N` to change). Run independent calls as separate background processes, at most three at a time, and never retry a failed or timed-out call automatically: it may still have been billed. The deployment name is case-sensitive (`FLUX.2-pro`). Ask for a full-bleed image with no border, blank band or text. Review the resulting image visually before reuse. Keep prompts, references, credentials, and output out of source control unless the user explicitly permits sharing them. An error after a request may still incur a charge; check before retrying.

For `novel-to-comics`, use the current directed panel's `suggested_output` with its `.svg` suffix changed to `.png` for `--output`, pass `--image-tool foundry-media` to the comic builder, and follow its batch, continuity, visual-review, and resume instructions. Keep only one art file per panel; do not overwrite existing art automatically. Do not upload the book or the entire queue. Never claim the endpoint works merely because this skill is installed.

API reference: https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-flux
