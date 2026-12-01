import os
import signal
import subprocess
import time
from pathlib import Path


def run_process(argv, cwd, log, seconds, env=None):
    env = dict(os.environ if env is None else env)
    for name in ("API_KEY", "AGENT_API_KEY", "SUBAGENT_API_KEY"):
        env.pop(name, None)
    started = time.monotonic()
    with Path(log).open("w") as output:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=output,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=seconds)
            return {"returncode": code, "timed_out": False, "seconds": round(time.monotonic() - started, 3)}
        except subprocess.TimeoutExpired:
            return {"returncode": None, "timed_out": True, "seconds": round(time.monotonic() - started, 3)}
        finally:
            # Kill descendants too, even if the tool's leader exited early.
            try:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
