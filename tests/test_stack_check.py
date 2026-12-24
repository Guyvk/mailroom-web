"""Slice 25: the nightly full-stack check runs here and fails loudly with one line."""
import os
import shutil
import stat
import subprocess
import pathlib

import pytest

ROOT = pathlib.Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "stack_check.sh"
HAVE_PG = any(os.path.exists(f"/usr/lib/postgresql/{v}/bin/initdb") for v in (14, 15, 16))


def test_script_is_executable_and_needs_no_docker_or_real_servers():
    assert SCRIPT.stat().st_mode & stat.S_IXUSR
    text = SCRIPT.read_text() + (ROOT / "scripts" / "stack_journey.py").read_text()
    assert "docker" not in text.lower()
    for step in ("alembic upgrade head", "mailroom_web.worker", "uvicorn", "/health",
                 "mailroom_web.backup backup", "mailroom_web.backup verify", "stack_journey.py"):
        assert step in text, step
    assert "STACK CHECK OK" in text and "STACK CHECK FAILED:" in text
    assert "~/Mailroom" not in text
    assert "DOMAIN_LOOKUP=0" in SCRIPT.read_text()      # the real server it starts never looks a domain up on the internet (a5)


def test_fakes_are_local_only():
    src = (ROOT / "scripts" / "stackfakes.py").read_text()
    assert '"127.0.0.1"' in src and "0.0.0.0" not in src


@pytest.mark.skipif(not HAVE_PG or not shutil.which("openssl") or not shutil.which("pg_dump"),
                    reason="needs local Postgres server binaries, openssl and pg_dump")
def test_the_whole_stack_check_passes_and_cleans_up():
    before = set(pathlib.Path("/tmp").glob("mrstack.*"))
    done = subprocess.run([str(SCRIPT)], capture_output=True, text=True, timeout=300,
                          env=dict(os.environ, HEALTH_URL="http://example.invalid/health", PAYMENT_REQUIRED="1",
                                   DATABASE_URL="postgresql+psycopg://real@prod.invalid/mailroom"))
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().endswith("STACK CHECK OK")
    assert set(pathlib.Path("/tmp").glob("mrstack.*")) == before


def test_a_missing_tool_fails_with_one_line_and_nonzero(tmp_path):
    for tool in ("mktemp", "dirname", "id", "rm", "sleep", "seq", "kill", "cat", "tail", "cut", "grep",
                 "ls", "chmod", "mkdir", "chown", "env", "bash"):
        # The system's own tools, not whatever is first on this PATH: a machine may put a wrapper script there (a
        # cloud session puts a guard named rm first) that needs tools this bare PATH lacks and adds its own error line.
        found = shutil.which(tool, path=os.defpath)
        if found:
            (tmp_path / tool).symlink_to(found)
    env = {"PATH": str(tmp_path), "HOME": str(tmp_path), "PYTHON": "/bin/true"}
    done = subprocess.run(["/bin/bash", str(SCRIPT)], capture_output=True, text=True, timeout=60, env=env)
    assert done.returncode == 1
    lines = [l for l in done.stderr.splitlines() if l.strip()]
    assert len(lines) == 1 and lines[0].startswith("STACK CHECK FAILED:")
