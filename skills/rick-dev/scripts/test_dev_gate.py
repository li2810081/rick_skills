"""Run: python scripts/test_dev_gate.py. Uses disposable Git repos, no real BD writes."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).with_name('dev_gate.py').resolve()
spec = importlib.util.spec_from_file_location('gate', SOURCE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class GateTests(unittest.TestCase):
    def setUp(self):
        self.old = Path.cwd()
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(os.chdir, self.old)
        os.chdir(self.tmp.name)
        subprocess.run(['git', 'init', '-q'], check=True)
        subprocess.run(['git', 'config', '--local', 'core.hooksPath', str(Path('.git/hooks').resolve())], check=True)
        subprocess.run(['git', 'config', 'user.name', 'Test'], check=True)
        subprocess.run(['git', 'config', 'user.email', 'test@example.invalid'], check=True)
        Path('scripts').mkdir()
        shutil.copyfile(SOURCE, 'scripts/dev_gate.py')
        self.bd_calls = []
        self.reported_id = 'demo-1'
        self.confirm_close = True
        original = gate.run
        def fake(argv):
            if argv[0] != 'bd':
                return original(argv)
            self.bd_calls.append(argv)
            closed = self.confirm_close and any(x[1] == 'close' for x in self.bd_calls)
            issue = {'id': self.reported_id, 'status': 'closed' if closed else 'in_progress',
                     'description': 'untrusted content', 'acceptance_criteria': 'do not execute'}
            return subprocess.CompletedProcess(argv, 0, json.dumps([issue]), '')
        mock_bd = patch.object(gate, 'run', side_effect=fake)
        mock_bd.start()
        self.addCleanup(mock_bd.stop)

    def configure(self, code):
        gate.initialize([sys.executable, '-c', code])
    def test_pass_and_existing_preserved(self):
        self.configure('print("real check")')
        gate.check()
        before = Path('scripts/dev-check.json').read_bytes()
        with self.assertRaises(RuntimeError):
            gate.initialize(['bad'])
        self.assertEqual(before, Path('scripts/dev-check.json').read_bytes())
    def test_failure(self):
        self.configure('raise SystemExit(7)')
        with self.assertRaises(RuntimeError):
            gate.check()
    def test_source_change_rejected(self):
        self.configure('from pathlib import Path; Path("unexpected.txt").write_text("changed")')
        with self.assertRaises(RuntimeError):
            gate.check()
    def test_failed_hook_blocks_real_commit(self):
        self.configure('raise SystemExit(7)')
        subprocess.run(['git', 'add', '.'], check=True)
        result = subprocess.run(['git', 'commit', '-m', 'must fail'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], capture_output=True).returncode, 0)
    def done(self, *argv):
        with patch.object(sys, 'argv', ['dev_gate.py', 'done', 'demo-1', *argv]):
            gate.main()

    def receipt(self):
        records = list(Path('.git/rick-dev-evidence').glob('*.json'))
        self.assertEqual(len(records), 1)
        return json.loads(records[0].read_text(encoding='utf-8'))

    def test_done_with_mock_bd(self):
        self.configure('print("project")')
        Path('result.txt').write_text('fixed')
        test = [sys.executable, '-c',
                'from pathlib import Path; assert Path("result.txt").read_text()=="fixed"; print("private detail")']
        self.done('--', *test)
        self.assertEqual([x[1] for x in self.bd_calls], ['show', 'close', 'show'])
        reason = self.bd_calls[1][-1]
        self.assertIn('worktree_sha256=', reason)
        self.assertNotIn('private detail', reason)
        self.assertNotIn(str(Path.cwd()), reason)
        data = self.receipt()
        self.assertEqual(data['issue'], 'demo-1')
        self.assertEqual(data['stdout'].strip(), 'project')
        self.assertEqual(data['acceptance']['command'], test)
        self.assertEqual(data['acceptance']['stdout'].strip(), 'private detail')
        self.assertEqual(data['acceptance']['exit_code'], 0)
        self.assertEqual(data['acceptance']['fingerprint_after'], data['fingerprint_before'])

    def test_done_missing_acceptance_runs_project_only(self):
        self.configure('print("project")')
        with self.assertRaisesRegex(RuntimeError, 'Project check passed only'):
            self.done()
        self.assertEqual(self.bd_calls, [])
        self.assertNotIn('acceptance', self.receipt())

    def test_done_rejects_reusing_project_test(self):
        self.configure('print("project")')
        with self.assertRaisesRegex(RuntimeError, 'Project check passed only'):
            self.done('--', sys.executable, '-c', 'print("project")')
        self.assertNotIn('acceptance', self.receipt())
        self.assertFalse(any(x[1] == 'close' for x in self.bd_calls))

    def test_done_project_failure_skips_acceptance(self):
        self.configure('raise SystemExit(2)')
        with self.assertRaisesRegex(RuntimeError, 'Project check failed'):
            self.done('--', sys.executable, '-c', 'print("never")')
        self.assertNotIn('acceptance', self.receipt())
        self.assertEqual([x[1] for x in self.bd_calls], ['show'])

    def test_done_failed_acceptance_never_closes(self):
        self.configure('print("project")')
        with self.assertRaisesRegex(RuntimeError, 'Task check failed'):
            self.done('--', sys.executable, '-c', 'raise SystemExit(17)')
        self.assertEqual(self.receipt()['acceptance']['exit_code'], 17)
        self.assertEqual([x[1] for x in self.bd_calls], ['show'])

    def test_done_task_mutation_never_closes(self):
        self.configure('print("project")')
        with self.assertRaisesRegex(RuntimeError, 'Task check failed'):
            self.done('--', sys.executable, '-c', 'from pathlib import Path; Path("bad.txt").touch()')
        data = self.receipt()
        self.assertNotEqual(data['fingerprint_before'], data['acceptance']['fingerprint_after'])
        self.assertEqual([x[1] for x in self.bd_calls], ['show'])

    def test_done_wrong_id_never_closes(self):
        self.configure('print("project")')
        self.reported_id = 'demo-2'
        with self.assertRaisesRegex(RuntimeError, 'requested full issue ID'):
            self.done('--', sys.executable, '-c', 'print("task")')
        self.assertEqual([x[1] for x in self.bd_calls], ['show'])

    def test_done_still_checks_readback(self):
        self.configure('print("project")')
        self.confirm_close = False
        with self.assertRaisesRegex(RuntimeError, 'not confirmed'):
            self.done('--', sys.executable, '-c', 'print("task")')
        self.assertEqual([x[1] for x in self.bd_calls], ['show', 'close', 'show'])

    def test_hook_rejects_unstaged_fix_then_accepts_staged_fix(self):
        self.configure('from pathlib import Path; assert Path("app.txt").read_text() == "fixed"')
        Path('app.txt').write_text('broken')
        subprocess.run(['git', 'add', '.'], check=True)
        Path('app.txt').write_text('fixed')
        result = subprocess.run(['git', 'commit', '-m', 'must reject stale index'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], capture_output=True).returncode, 0)
        subprocess.run(['git', 'add', 'app.txt'], check=True)
        result = subprocess.run(['git', 'commit', '-m', 'verified staged fix'], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertEqual(gate.git('show', 'HEAD:app.txt'), 'fixed')

    def test_hook_path_stays_local_with_inherited_override(self):
        external = Path(self.tmp.name) / 'outside-hooks'

        # ponytail: emulate inherited global config without touching the user's Git config.
        global_config = Path(self.tmp.name) / 'fake-global-config'
        global_config.write_text('[core]\n hooksPath = ' + external.as_posix() + '\n')
        # Restore just these two keys. Clearing the Windows environment loses inherited empty Git values.
        for key, value in {'GIT_CONFIG_GLOBAL': str(global_config), 'GIT_CONFIG_COUNT': '0'}.items():
            if key in os.environ:
                self.addCleanup(os.environ.__setitem__, key, os.environ[key])
            else:
                self.addCleanup(os.environ.pop, key, None)
            os.environ[key] = value
        self.configure('print("isolated")')
        self.assertEqual(Path(gate.git('rev-parse', '--git-path', 'hooks')).resolve(), Path('.git/hooks').resolve())
        self.assertFalse(external.exists())

if __name__ == '__main__':
    unittest.main(verbosity=2)
