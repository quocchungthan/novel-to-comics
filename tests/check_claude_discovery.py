"""Optional native Claude Code discovery check. No account, real HOME, or billed model call.
Run: python3 -IB tests/check_claude_discovery.py
Uses Claude's real registry and slash resolution, not a simulated registry. The loopback
endpoint intentionally refuses inference after receiving the expanded prompt. This checks
command discovery, not how a live model will respond or render the choice dialog.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    binary = shutil.which('claude')
    if not binary: raise SystemExit('Claude Code is not installed on this machine.')
    expanded = threading.Event()
    class LocalEndpoint(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_POST(self):
            data = self.rfile.read(int(self.headers.get('Content-Length', '0')))
            if b'First interaction: show a choice' in data and b'AskUserQuestion' in data:
                expanded.set()
            self.send_response(400); self.send_header('Content-Type','application/json'); self.end_headers()
            self.wfile.write(b'{"type":"error","error":{"type":"invalid_request_error","message":"Discovery check complete; no inference performed."}}')
    with tempfile.TemporaryDirectory(prefix='novel-discovery-') as tmp:
        base = Path(tmp); home = base/'home'; home.mkdir(); cfg = home/'.claude'; book = base/'book folder'; book.mkdir()
        # Do not forward real credentials, settings, or proxy configurations.
        env = {k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','LANG') if k in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home), TMPDIR=tmp, TEMP=tmp, TMP=tmp, CLAUDE_CONFIG_DIR=str(cfg), ANTHROPIC_API_KEY='local-registry-test-only', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_TELEMETRY='1', DISABLE_AUTOUPDATER='1')
        subprocess.run([sys.executable,'-IB',str(ROOT/'install.py'),'--client','claude'],cwd=book,env=env,check=True,stdout=subprocess.DEVNULL)
        server = ThreadingHTTPServer(('127.0.0.1',0),LocalEndpoint)
        threading.Thread(target=server.serve_forever,daemon=True).start(); env['ANTHROPIC_BASE_URL']='http://127.0.0.1:'+str(server.server_port)
        try:
            process=subprocess.run([binary,'--setting-sources','user,project','--strict-mcp-config','--no-session-persistence','--output-format','stream-json','--verbose','-p','/novel-to-comics'],env=env,cwd=book,capture_output=True,text=True,timeout=40)
        finally:
            server.shutdown();server.server_close()
        events=[json.loads(line) for line in process.stdout.splitlines() if line.startswith('{')]
        init=next((m for m in events if m.get('subtype')=='init'),{})
        if not (all('novel-to-comics' in init.get(k,[]) for k in ('skills','slash_commands')) and expanded.is_set()):
            raise SystemExit('The installed personal skill was not both listed and expanded by this Claude Code version.')
        print('PASS: native Claude Code listed the personal skill and /novel-to-comics, and expanded the installed picker instructions from an unrelated book folder; no paid inference.')

if __name__=='__main__': main()
