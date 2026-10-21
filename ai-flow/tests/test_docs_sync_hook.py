import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

FLOW = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_docs_sync", FLOW / "hooks" / "check_docs_sync.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                          text=True).stdout.strip()


class DocsSyncHookTests(unittest.TestCase):
    def test_lag_counts_commits_and_scopes_after_marker(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _git(root, "init", "-q")
            _git(root, "config", "user.email", "t@t")
            _git(root, "config", "user.name", "t")
            (root / "a.txt").write_text("a", encoding="utf-8")
            _git(root, "add", "-A")
            _git(root, "commit", "-qm", "base")
            base = _git(root, "rev-parse", "HEAD")
            marker = root / hook.MARKER_REL
            marker.parent.mkdir(parents=True)
            marker.write_text(f"# comment\n{base}\n", encoding="utf-8")
            self.assertEqual(hook.read_marker(root), base)
            self.assertEqual(hook.docs_lag(root, base), (0, []))

            for i, subject in enumerate(("feat(m25-x): a", "fix(trainer,booster): b", "plain")):
                (root / "a.txt").write_text(str(i), encoding="utf-8")
                _git(root, "commit", "-qam", subject)
            self.assertEqual(hook.docs_lag(root, base), (3, ["booster", "m25-x", "trainer"]))
            self.assertIsNone(hook.docs_lag(root, "0" * 40))


if __name__ == "__main__":
    unittest.main()
