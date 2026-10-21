"""The runner must finish a task when the agent exits, even if the agent left a child (a dev server)
holding the output pipe, and must stop that child (decision log D30, hung run 2026-10-20)."""

import importlib.util
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path


_RUN_TASKS = Path(__file__).resolve().parents[1] / "run_tasks.py"
_spec = importlib.util.spec_from_file_location("run_tasks_reap", _RUN_TASKS)
_run_tasks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_run_tasks)

MARKER = "<promise>COMPLETE</promise>"

# The agent starts a long-lived child that inherits stdout, records its PID, prints the marker, exits.
FAKE_AGENT = """import subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open(sys.argv[1], "w").write(str(child.pid))
print("%s", flush=True)
""" % MARKER

# The agent itself hangs past the timeout, after starting the same kind of child.
HANGING_AGENT = """import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open(sys.argv[1], "w").write(str(child.pid))
print("working", flush=True)
time.sleep(120)
"""


def _alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000 | 0x00100000, False, pid)
        if not handle:
            return False
        try:
            # WAIT_TIMEOUT (0x102) means the process is still running.
            return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # A reaped-but-unwaited zombie still answers kill(0); check its state.
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return True


def _wait_dead(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.1)
    return not _alive(pid)


class AgentProcessReapTests(unittest.TestCase):
    def _invoke(self, script: str, timeout: int) -> tuple[bool, float, int]:
        with tempfile.TemporaryDirectory() as tmp:
            agent_file = Path(tmp) / "agent.py"
            agent_file.write_text(script, encoding="utf-8")
            pid_file = Path(tmp) / "child.pid"
            agent = {"command": f'"{sys.executable}" "{agent_file}" "{pid_file}"'}
            started = time.monotonic()
            ok = _run_tasks._invoke(
                "test", [], lambda: "prompt", agent, "model", MARKER, timeout,
                dry_run=False, ctx={}, strict=False, repo_root=Path(tmp), ensure_changelog=False,
            )
            elapsed = time.monotonic() - started
            return ok, elapsed, int(pid_file.read_text())

    def test_Invoke_AgentLeavesChildHoldingPipe_CompletesAndStopsChild(self):
        ok, elapsed, child = self._invoke(FAKE_AGENT, timeout=60)

        self.assertTrue(ok)
        self.assertLess(elapsed, 30)
        self.assertTrue(_wait_dead(child), f"agent child {child} survived the task")

    def test_Invoke_AgentTimesOut_FailsAndStopsChild(self):
        ok, elapsed, child = self._invoke(HANGING_AGENT, timeout=5)

        self.assertFalse(ok)
        self.assertLess(elapsed, 30)
        self.assertTrue(_wait_dead(child), f"agent child {child} survived the timeout")


if __name__ == "__main__":
    unittest.main()
