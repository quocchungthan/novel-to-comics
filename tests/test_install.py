"""Test actual installed copies without ever touching the caller's real skills."""
from zipfile import ZipFile
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name); self.home = self.base/'personal home'; self.home.mkdir()
        self.bookdir = self.base/'A folder of books'; self.bookdir.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)); self.env.pop('CLAUDE_CONFIG_DIR',None)
        self.checkout = self.base/'downloaded repo'; self.checkout.mkdir()
        shutil.copy2(ROOT/'install.py',self.checkout/'install.py')
        shutil.copytree(ROOT/'skills',self.checkout/'skills', ignore=shutil.ignore_patterns('__pycache__'))

    def invoke(self, script, *args):
        return subprocess.run([sys.executable,'-IB',str(script),*args],cwd=self.bookdir,env=self.env,stdin=subprocess.DEVNULL,capture_output=True,text=True)

    def install(self,client,*args,ok=True):
        res=self.invoke(self.checkout/'install.py','--client',client,*args)
        self.assertEqual(res.returncode==0,ok,res.stdout+res.stderr)
        return res

    def test_destinations_and_idempotence(self):
        for client,folder in [('claude','.claude'),('codex','.agents'),('copilot','.copilot')]:
            self.install(client);loc=self.home/folder/'skills'/'novel-to-comics'
            self.assertTrue((loc/'comics.py').is_file()); self.assertTrue((loc/'docs/art-direction.md').is_file())
            skill=(loc/'SKILL.md').read_text(encoding='utf-8');self.assertIn('user-invocable: true',skill);self.assertIn('AskUserQuestion',skill)
            self.assertIn('Already installed',self.install(client).stdout);self.install(client,'--check')

    def test_install_then_make_in_original_folder_without_checkout(self):
        self.install('claude');shutil.rmtree(self.checkout)
        skill=self.home/'.claude/skills/novel-to-comics';builder=skill/'comics.py'
        book=self.bookdir/'一 stormy night.TXT';book.write_text('# Fog\nA lamp flickered.\n\n# Shore\nThe tide turned.',encoding='utf-8')
        # A noninteractive assistant may not silently pick the scope.
        self.assertNotEqual(self.invoke(builder).returncode,0)
        args=('--scope','pilot','--pilot-count','1');res=self.invoke(builder,*args);self.assertEqual(res.returncode,0,res.stderr)
        work=self.bookdir/'novel-to-comics-work';reports=list(work.rglob('last-run.json'));self.assertEqual(len(reports),1)
        report=reports[0];job=json.loads(report.read_bytes());self.assertEqual(job['status'],'needs_art');self.assertFalse(job.get('reader'));self.assertFalse(list(work.rglob('*.html')))
        self.assertFalse((skill/'novel-to-comics-work').exists());self.assertTrue((report.parent/'art-queue.json').is_file())
        board=report.parent/'boards/c001.json';directed=json.loads(board.read_bytes());directed['panels'][0]['alt']='A gold lamp flickers against the blue-black fog.';board.write_text(json.dumps(directed))
        (report.parent/'art/c001-p001.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 60"><path fill="#182e44" d="M0 0h96v60H0z"/><path fill="#f1b04e" d="M40 15h16l-2 22H42z"/></svg>')
        res=self.invoke(builder,*args);self.assertEqual(res.returncode,0,res.stderr);pending=json.loads(report.read_bytes());self.assertEqual(pending['status'],'needs_visual_review')
        group=json.loads(Path(pending['next_batch']).read_bytes())['tasks'][0];self.assertIn('<img ',Path(group['sheet']).read_text(encoding='utf-8'))
        # Simulated human review for this installed CLI fixture; nothing self-approves at build time.
        review=self.invoke(skill/'press_quality.py','--workspace',pending['workspace'],'--group',group['group'],'--fingerprint',group['fingerprint'],'--human-reviewed','--notes','c001-p001: the gold taper narrows against a dark blue field in this test plate.')
        self.assertEqual(review.returncode,0,review.stderr)
        res=self.invoke(builder,*args);self.assertEqual(res.returncode,0,res.stderr);ready=json.loads(report.read_bytes());self.assertEqual(ready['status'],'ready');reader=Path(ready['reader']);self.assertIn('A lamp flickered.',reader.read_text(encoding='utf-8'));self.assertTrue((reader.parent/'art/c001-p001.svg').is_file());self.assertTrue(ready['source_text_verified']);self.assertEqual(ready['chapters_rendered'],1)

        with ZipFile(ready['reader_zip']) as z:
            self.assertEqual(set(z.namelist()),{'comic/index.html','comic/contents.html','comic/press.css','comic/folio.svg','comic/art/c001-p001.svg'})
            self.assertEqual(z.read('comic/index.html'),reader.read_bytes())

    def test_existing_personal_skill_is_not_overwritten(self):
        loc=self.home/'.agents/skills/novel-to-comics';loc.mkdir(parents=True);f=loc/'SKILL.md';f.write_text('my own skill')
        self.install('codex',ok=False);self.assertEqual(f.read_text(),'my own skill')

    def test_optional_foundry_install_and_unmanaged_protection(self):
        self.install('copilot','--with-foundry-media')
        loc=self.home/'.copilot/skills/foundry-media'
        self.assertTrue((loc/'SKILL.md').is_file());self.assertTrue((loc/'generate.py').is_file())
        self.install('copilot','--with-foundry-media','--check')
        (loc/'SKILL.md').write_text('local edit')
        (self.checkout/'skills/foundry-media/SKILL.md').write_text('upstream change')
        self.install('copilot','--with-foundry-media',ok=False)
        self.assertEqual((loc/'SKILL.md').read_text(),'local edit')

    def test_managed_update_preserves_backup_and_refuses_local_edits(self):
        self.install('copilot');loc=self.home/'.copilot/skills/novel-to-comics';entry=loc/'SKILL.md';original=entry.read_bytes()
        src=self.checkout/'skills/novel-to-comics/SKILL.md';src.write_bytes(original+b'\nrevision\n');self.install('copilot');self.assertEqual(entry.read_bytes(),src.read_bytes());self.assertTrue(any(p.read_bytes()==original for p in (self.home/'.copilot/novel-to-comics-backups').glob('*/SKILL.md')))
        entry.write_text('Local edit.');self.install('copilot',ok=False);self.assertEqual(entry.read_text(),'Local edit.')

    def test_custom_claude_config_and_offline_demo(self):
        shutil.rmtree(self.checkout/'skills/foundry-media')
        cfg=self.base/'custom config';self.env['CLAUDE_CONFIG_DIR']=str(cfg);self.install('claude')
        self.assertFalse((cfg/'skills/foundry-media').exists())
        res=self.invoke(cfg/'skills/novel-to-comics/comics.py','--demo','--scope','whole');self.assertEqual(res.returncode,0,res.stderr)
        job=json.loads(next(self.bookdir.rglob('last-run.json')).read_bytes());self.assertEqual(job['status'],'ready');self.assertEqual(job['supplied_illustrations'],5)
