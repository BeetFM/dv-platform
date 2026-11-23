import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from scripts.qualification import compute_budget
from scripts.qualification.compute_budget import Limits

ROOT = Path(__file__).resolve().parents[2]


@skipUnless(sys.platform == "linux" and hasattr(os, "pidfd_open"), "Linux benchmark supervisor")
class ComputeBudgetTests(TestCase):
    def execute(self, root, code, *, wall=5, cpu=4, memory=256):
        output = root / "execution"
        command = [
            sys.executable,
            "-m",
            "scripts.qualification.compute_budget",
            "--wall-seconds",
            str(wall),
            "--cpu-seconds",
            str(cpu),
            "--memory-mb",
            str(memory),
            "--threads",
            "1",
            "--cwd",
            str(root),
            "--output",
            str(output),
            "--",
            sys.executable,
            "-c",
            code,
        ]
        environment = {**os.environ, "API_KEY": "fixture-credential-must-not-reach-benchmark"}
        process = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=15)
        self.assertTrue((output / "execution.json").is_file(), process.stderr)
        record = json.loads((output / "execution.json").read_text())
        self.assertEqual(process.returncode, 0 if record["status"] == "passed" else 1, process.stderr)
        self.assertEqual(record["remaining_processes"], [])
        self.assertFalse(record["signoff_approved"])
        return record, output

    def test_finished_descendant_cpu_is_charged_and_credentials_are_removed(self):
        child = "import time; started=time.process_time()\nwhile time.process_time()-started < 0.12: pass"
        code = (
            "import os,subprocess,sys\nassert 'API_KEY' not in os.environ\n"
            f"for _ in range(2): subprocess.run([sys.executable,'-c',{child!r}],check=True)\n"
            "print('completed descendants')"
        )
        with TemporaryDirectory() as directory:
            result, output = self.execute(Path(directory), code)
            self.assertEqual(result["status"], "passed")
            self.assertGreaterEqual(result["accounting"]["cpu_seconds"], 0.24)
            self.assertIn("completed descendants", (output / "stdout.log").read_text())

    def test_nonzero_exit_retains_output_and_is_not_success(self):
        with TemporaryDirectory() as directory:
            result, output = self.execute(Path(directory), "print('partial evidence'); raise SystemExit(3)")
            self.assertEqual(result["status"], "command_failed")
            self.assertEqual(result["returncode"], 3)
            self.assertIn("partial evidence", (output / "stdout.log").read_text())

    def test_wall_deadline_kills_and_reaps_a_detached_grandchild_that_ignores_term(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / "detached.pid"
            child = (
                "import os,signal,time\nfrom pathlib import Path\n"
                "signal.signal(signal.SIGTERM,signal.SIG_IGN)\n"
                f"Path({str(pid_file)!r}).write_text(str(os.getpid()))\ntime.sleep(60)"
            )
            code = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}],start_new_session=True); time.sleep(60)"
            result, _ = self.execute(root, code, wall=0.7)
            self.assertEqual(result["status"], "wall_budget_exhausted")
            self.assertGreaterEqual(result["accounting"]["reaped_processes"], 2)
            self.assertFalse(Path("/proc", pid_file.read_text()).exists())

    def test_cpu_budget_is_total_across_multiple_live_children(self):
        child = "while True: pass"
        code = (
            "import subprocess,sys\n"
            f"children=[subprocess.Popen([sys.executable,'-c',{child!r}]) for _ in range(2)]\n"
            "for child in children: child.wait()"
        )
        with TemporaryDirectory() as directory:
            result, _ = self.execute(Path(directory), code, cpu=0.4)
            self.assertEqual(result["status"], "cpu_budget_exhausted")
            self.assertGreaterEqual(result["accounting"]["cpu_seconds"], 0.4)

    def test_successful_parent_cannot_leave_a_detached_child_running(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / "orphan.pid"
            child = f"import os,time; from pathlib import Path; Path({str(pid_file)!r}).write_text(str(os.getpid())); time.sleep(60)"
            code = (
                "import subprocess,sys,time\nfrom pathlib import Path\n"
                f"subprocess.Popen([sys.executable,'-c',{child!r}],start_new_session=True)\n"
                f"while not Path({str(pid_file)!r}).exists(): time.sleep(0.01)"
            )
            result, _ = self.execute(root, code)
            self.assertEqual(result["status"], "descendants_remained")
            self.assertEqual(result["returncode"], 0)
            self.assertFalse(Path("/proc", pid_file.read_text()).exists())

    def test_memory_budget_counts_concurrent_children(self):
        child = "import time; data=bytearray(120*1024*1024); time.sleep(60)"
        code = (
            "import subprocess,sys\n"
            f"children=[subprocess.Popen([sys.executable,'-c',{child!r}]) for _ in range(2)]\n"
            "for child in children: child.wait()"
        )
        with TemporaryDirectory() as directory:
            result, _ = self.execute(Path(directory), code)
            self.assertEqual(result["status"], "memory_budget_exhausted")
            self.assertGreater(result["accounting"]["peak_rss_kib"], 256 * 1024)

    def test_invalid_budgets_are_rejected(self):
        for limits in (
            Limits(0, 1, 256, 1),
            Limits(float("inf"), 1, 256, 1),
            Limits(1, float("nan"), 256, 1),
            Limits(True, 1, 256, 1),
            Limits(1, -1, 256, 1),
            Limits(1, 1, 0, 1),
            Limits(1, 1, True, 1),
            Limits(1, 1, 256, True),
            Limits(1, 1, 256, 10**6),
        ):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                limits.validate()

    def test_worker_policy_validation_does_not_require_supervisor_pidfds(self):
        for module, name in ((os, "pidfd_open"), (signal, "pidfd_send_signal")):
            with TemporaryDirectory() as directory, self.subTest(missing=name), patch.object(module, name):
                delattr(module, name)
                limits = Limits(1, 1, 256, 1)
                limits.validate()
                output = Path(directory) / "execution"
                with patch.object(compute_budget.subprocess, "Popen") as execute:
                    with self.assertRaisesRegex(ValueError, "pidfds"):
                        compute_budget.run((sys.executable, "-c", "raise SystemExit(99)"), ROOT, output, limits)
                    execute.assert_not_called()
                self.assertFalse(output.exists())

    def test_supervision_without_proc_is_rejected_before_native_execution(self):
        with TemporaryDirectory() as directory, patch.object(Path, "is_file", return_value=False):
            output = Path(directory) / "execution"
            with patch.object(compute_budget.subprocess, "Popen") as execute:
                with self.assertRaisesRegex(ValueError, "/proc"):
                    compute_budget.run(
                        (sys.executable, "-c", "raise SystemExit(99)"), ROOT, output, Limits(1, 1, 256, 1)
                    )
                execute.assert_not_called()
            self.assertFalse(output.exists())
