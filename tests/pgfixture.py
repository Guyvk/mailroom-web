"""A throwaway real Postgres cluster for tests (skipped when the tools are missing).

Runs initdb/pg_ctl as the `postgres` OS user (Postgres refuses to run as root),
in a temp directory, on a random local port. Nothing outside the temp dir is touched."""

import os
import shutil
import socket
import subprocess
import tempfile

import pytest

BIN = next((p for p in ("/usr/lib/postgresql/16/bin", "/usr/lib/postgresql/15/bin",
                        "/usr/lib/postgresql/14/bin") if os.path.exists(p + "/initdb")), None)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _as_postgres(cmd, **kw):
    if os.geteuid() == 0:
        cmd = ["runuser", "-u", "postgres", "--"] + cmd
    return subprocess.run(cmd, **kw)


@pytest.fixture(scope="session")
def pg_cluster():
    if BIN is None or (os.geteuid() == 0 and not shutil.which("runuser")):
        pytest.skip("no local Postgres server binaries")
    root = tempfile.mkdtemp(prefix="mrpg")
    if os.geteuid() == 0:
        import pwd
        os.chown(root, pwd.getpwnam("postgres").pw_uid, 0)
    os.chmod(root, 0o700)
    data, port = os.path.join(root, "data"), _free_port()
    try:
        done = _as_postgres([BIN + "/initdb", "-D", data, "-A", "trust", "-U", "mailroom"],
                            capture_output=True)
        if done.returncode != 0:
            pytest.skip("initdb failed here")
        done = _as_postgres([BIN + "/pg_ctl", "-D", data, "-w", "-l", os.path.join(root, "log"), "-o",
                             f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories={root} "
                             "-c fsync=off", "start"], capture_output=True)
        if done.returncode != 0:
            pytest.skip("could not start a test Postgres")
        yield {"port": port, "root": root}
    finally:
        _as_postgres([BIN + "/pg_ctl", "-D", data, "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def pg_url(pg_cluster):
    """A fresh empty database per test; returns its SQLAlchemy URL."""
    import secrets
    from sqlalchemy import create_engine, text
    name = "t_" + secrets.token_hex(4)
    base = f"postgresql+psycopg://mailroom@127.0.0.1:{pg_cluster['port']}"
    eng = create_engine(base + "/postgres", isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    yield f"{base}/{name}"
    with eng.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    eng.dispose()
