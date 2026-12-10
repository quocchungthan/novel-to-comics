#!/usr/bin/env python3
"""Install a reviewed, self-contained Agent Skill. Local copies only; no downloads."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

NAME = 'novel-to-comics'
SOURCE = Path(__file__).resolve().parent / 'skills' / NAME
PAYLOAD = ('SKILL.md', 'comics.py', 'press_render.py', 'press_sources.py', 'press_style.py',
           'press_convert.py', 'press_documents.py', 'press_media.py', 'press_pixels.py', 'press_language.py', 'press_quality.py', 'docs/conversion.md', 'docs/production.md', 'docs/art-direction.md', 'docs/roles.md', 'examples/Signal at Low Tide.txt',
           'examples/demo-plates.svg', 'LICENSE')
RECEIPT = '.novel-to-comics-install.json'
FOUNDRY_PAYLOAD = ('SKILL.md', 'generate.py')


def skills_root(client):
    home = Path.home()
    if client == 'claude':
        return Path(os.environ.get('CLAUDE_CONFIG_DIR') or home / '.claude').expanduser() / 'skills'
    return home / {'codex': '.agents', 'copilot': '.copilot'}[client] / 'skills'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hashes(base, payload=PAYLOAD):
    out = {}
    for name in payload:
        p = base / name
        if not p.is_file() or p.is_symlink() or base.resolve() not in p.resolve().parents:
            raise ValueError('Missing or non-local bundled file: ' + name)
        out[name] = sha(p)
    return out


def intact_managed_install(dest, name=NAME):
    receipt = dest / ('.' + name + '-install.json')
    if not receipt.is_file() or receipt.is_symlink(): return False
    old = json.loads(receipt.read_text(encoding='utf-8'))
    if not isinstance(old, dict) or old.get('name') != name or not isinstance(old.get('files'), dict): return False
    files = {}
    for p in dest.rglob('*'):
        if p.is_symlink(): return False
        if p.is_file() and p != receipt: files[p.relative_to(dest).as_posix()] = sha(p)
    return files == old['files']


def install(client, check=False, name=NAME):
    root = skills_root(client); dest = root / name
    payload = PAYLOAD if name == NAME else FOUNDRY_PAYLOAD
    source = SOURCE if name == NAME else SOURCE.parent / name
    receipt = '.' + name + '-install.json'
    wanted = hashes(source, payload)
    if dest.is_symlink(): raise ValueError('Skill path is a symbolic link; leaving it untouched: ' + str(dest))
    if dest.is_dir():
        try: same = hashes(dest, payload) == wanted
        except ValueError: same = False
        if same: return dest, 'Already installed; verified all bundled files.'
    if check: raise ValueError('This complete version is not installed at ' + str(dest))
    if dest.exists() and not (dest.is_dir() and intact_managed_install(dest, name)):
        raise ValueError('Existing skill is different or locally edited. Left it untouched: ' + str(dest) + '. Inspect it and move it aside before installing; do not delete it automatically.')
    root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.ntc-install-', dir=root.parent)); backup = None
    try:
        for item in payload:
            p = stage / item; p.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(source / item, p)
        if hashes(stage, payload) != wanted: raise ValueError('Staged skill failed integrity check.')
        (stage / receipt).write_text(json.dumps({'name': name, 'files': wanted}, sort_keys=True), encoding='utf-8')
        if dest.exists():
            backups = root.parent / (name + '-backups'); backups.mkdir(exist_ok=True)
            backup = backups / uuid.uuid4().hex; dest.rename(backup)
        try: stage.rename(dest)
        except OSError:
            if backup and not dest.exists(): backup.rename(dest)
            raise
    finally:
        if stage.exists(): shutil.rmtree(stage)
    return dest, 'Installed.' if not backup else 'Updated. Previous managed version retained at '+str(backup)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--client', required=True, choices=['claude', 'codex', 'copilot'], help='Use the current assistant only.')
    p.add_argument('--check', action='store_true', help='Verify the personal install without changing it.')
    p.add_argument('--with-foundry-media', action='store_true', help='Also install or verify the optional Foundry media skill.')
    args = p.parse_args()
    try:
        dest, msg = install(args.client, args.check)
        if args.with_foundry_media:
            media_dest, media_msg = install(args.client, args.check, 'foundry-media')
    except (OSError, ValueError) as exc: print('Install stopped:', exc, file=sys.stderr); sys.exit(2)
    print(msg); print('Personal skill:', dest / 'SKILL.md'); print('Builder:', dest / 'comics.py')
    if args.with_foundry_media:
        print(media_msg); print('Foundry media skill:', media_dest / 'SKILL.md')
    print('Assistant: stay in the original book folder. Load the installed SKILL.md now and ask the native pilot/whole-book picker. Do not stop at installation.')
