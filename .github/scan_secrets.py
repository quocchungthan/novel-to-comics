#!/usr/bin/env python3
"""Credential scanner for CI, git hooks and the Claude Code agent hook.

Modes:  scan_secrets.py PATH...   scan files, folders and zip members
        git diff --cached -U0 | scan_secrets.py --diff     scan added lines only
        scan_secrets.py --hook    Claude Code PreToolUse hook (JSON on stdin; exit 2 blocks the tool call)

Known secret values come from the env vars named in SCAN_ENV (comma separated) and, in hook mode,
from ~/.secrets-foundry/*. Matches are checked raw, URL-encoded and base64. Output names the rule and
location only, never the matched text. Exit 1 means something was found (2 in hook mode).
"""
import base64, io, json, os, re, sys, zipfile
from pathlib import Path
from urllib.parse import quote

PATTERNS = [
    ('private-key', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'), False),
    ('github-token', re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})'), False),
    ('sk-style-key', re.compile(r'\bsk-[A-Za-z0-9_-]{20,}'), False),
    ('aws-access-key', re.compile(r'\bAKIA[0-9A-Z]{16}\b'), False),
    ('jwt', re.compile(r'\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}'), False),
    ('bearer-token', re.compile(r'(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{24,}'), True),
    ('credential-assignment', re.compile(
        r'''(?i)\b(?:api[-_]?key|secret|token|passw(?:or)?d|authorization)["']?\s*[:=]\s*["']?[A-Za-z0-9+/_=.-]{24,}'''), True),
]
MAX_ZIP_DEPTH = 3
MAX_MEMBER = 64 * 1024 * 1024


def variants(value):
    raw = value.encode()
    found = {value, quote(value, safe=''), base64.b64encode(raw).decode().rstrip('='),
             base64.urlsafe_b64encode(raw).decode().rstrip('=')}
    return [v for v in found if len(v) >= 8]


def known_values(with_files=False):
    out = {}
    for name in filter(None, os.environ.get('SCAN_ENV', '').split(',')):
        value = os.environ.get(name.strip(), '').strip()
        if len(value) >= 8:
            out[name.strip()] = value
    if with_files:
        for path in sorted((Path.home() / '.secrets-foundry').glob('*')):
            try:
                value = path.read_text(encoding='utf-8', errors='replace').strip()
            except OSError:
                continue
            if len(value) >= 8:
                out['file:' + path.name] = value
    return out


def scan_text(text, where, known):
    hits = []
    for rule, rx, needs_digit in PATTERNS:
        for m in rx.finditer(text):
            if needs_digit and not re.search(r'\d', m.group(0)[-24:]):
                continue
            hits.append((rule, where))
            break
    for name, value in known.items():
        if any(v in text for v in variants(value)):
            hits.append(('known-secret:' + name, where))
    return hits


def scan_bytes(data, where, known, depth=0):
    hits = scan_text(data.decode('utf-8', 'replace'), where, known)
    if data[:4] == b'PK\x03\x04' and depth < MAX_ZIP_DEPTH:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if info.is_dir() or info.file_size > MAX_MEMBER:
                        continue
                    hits += scan_bytes(z.read(info), f'{where}!{info.filename}', known, depth + 1)
        except (zipfile.BadZipFile, RuntimeError, OSError):
            pass
    return hits


def scan_paths(paths, known):
    hits = []
    for root in paths:
        root = Path(root)
        files = [root] if root.is_file() else [p for p in root.rglob('*') if p.is_file() and '.git' not in p.parts]
        for f in files:
            if f.is_symlink():
                continue
            try:
                hits += scan_bytes(f.read_bytes(), str(f), known)
            except OSError:
                pass
    return hits


def scan_diff(text, known):
    hits, current = [], '(diff)'
    for line in text.splitlines():
        if line.startswith('+++ '):
            current = line[4:].removeprefix('b/')
        elif line.startswith('+') and not line.startswith('+++'):
            hits += scan_text(line[1:], current, known)
    return hits


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings_in(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings_in(v)


def summary(hits):
    seen = []
    for rule, where in hits:
        item = f"{rule} in {re.sub(r'[^\w./!@+ -]', '?', where)[:120]}"
        if item not in seen:
            seen.append(item)
    return '; '.join(seen[:5])[:300] + (' ...' if len(seen) > 5 else '')


def main(argv):
    if '--hook' in argv:
        try:
            payload = json.load(sys.stdin)
        except ValueError:
            return 0
        text = '\n'.join(strings_in(payload.get('tool_input') or {}))
        hits = scan_text(text, 'tool call ' + str(payload.get('tool_name', '')), known_values(with_files=True))
        if not hits:
            return 0
        reason = summary(hits)
        flag = os.environ.get('SCAN_FLAG')
        if flag:
            Path(flag).write_text(reason + '\n')
        print(f'Blocked: possible credential ({reason}). Never write secrets into files, commands or output; '
              'remove it and carry on without it.', file=sys.stderr)
        return 2
    known = known_values()
    hits = scan_diff(sys.stdin.read(), known) if '--diff' in argv else scan_paths([a for a in argv if not a.startswith('--')], known)
    if not hits:
        return 0
    reason = summary(hits)
    print('LEAK ' + reason, file=sys.stderr)
    out = os.environ.get('GITHUB_OUTPUT')
    if out:
        with open(out, 'a', encoding='utf-8') as fh:
            fh.write(f'reason={reason}\n')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
