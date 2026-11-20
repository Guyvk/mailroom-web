"""Slice 18: deploy/setup.sh and deploy/update.sh, run for real against a scratch directory.

There is no Docker and no root here, so the system commands (apt-get, useradd, systemctl, ufw,
Postgres, curl, pip, alembic) are stand-ins that keep a log and a little state. Everything else is
real: bash, git (a local origin with release tags), the encrypted backup and restore of a SQLite
database, file permissions, and the idempotency of a second run."""
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SETUP, UPDATE = ROOT / "deploy" / "setup.sh", ROOT / "deploy" / "update.sh"
BAD_TAG = "v2026.03.01"


def script(path, body):
    path.write_text("#!/usr/bin/env bash\n" + textwrap.dedent(body))
    path.chmod(0o755)


def make_stubs(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    state = d / "state"
    state.mkdir(exist_ok=True)
    for name in ("apt-get", "useradd", "ufw", "chown"):
        script(d / name, f'echo "{name} $*" >> "$STUB_LOG"\n')
    script(d / "id", f'''
        if [ "$1" = "-u" ]; then echo 0; exit 0; fi
        [ -f "{state}/user-$1" ]
    ''')
    script(d / "useradd", f'echo "useradd $*" >> "$STUB_LOG"; touch "{state}/user-${{@: -1}}"\n')
    script(d / "systemctl", 'echo "systemctl $*" >> "$STUB_LOG"\n')
    script(d / "curl", '''
        if [ -n "$BAD_TAG" ] && [ "$(git -C "$APP_DIR" describe --tags --exact-match HEAD 2>/dev/null)" = "$BAD_TAG" ]; then exit 22; fi
        echo '{"status":"ok"}'
    ''')
    # runuser: postgres means a pretend psql, anything else just runs the command
    script(d / "runuser", f'''
        user="$2"; shift 3
        if [ "$user" = "postgres" ]; then
          sql="${{@: -1}}"
          [ "$sql" = "-" ] && sql="$(cat)"
          echo "psql $sql" >> "$STUB_LOG"
          case "$sql" in
            *"FROM pg_roles"*) [ -f "{state}/role" ] && echo 1;;
            *"FROM pg_database"*) [ -f "{state}/db" ] && echo 1;;
            "CREATE ROLE"*) touch "{state}/role";;
            "CREATE DATABASE"*) touch "{state}/db";;
          esac
          exit 0
        fi
        echo "runuser $user $*" >> "$STUB_LOG"
        exec "$@"
    ''')
    script(d / "sshd", f'cat "$SSHD_OUT" 2>/dev/null\n')
    script(d / "python-stub", '''
        # python3 -m venv DIR  ->  a venv whose pip and alembic are stand-ins
        mkdir -p "$3/bin"
        printf '#!/usr/bin/env bash\\necho "pip $*" >> "$STUB_LOG"\\n[ -z "$FAIL_PIP" ]\\n' > "$3/bin/pip"
        printf '#!/usr/bin/env bash\\necho "alembic $*" >> "$STUB_LOG"\\n[ -z "$FAIL_MIGRATE" ] || exit 1\\n[ -z "$DB_FILE" ] || %s -c "import sqlite3;c=sqlite3.connect(\\\\"$DB_FILE\\\\");c.execute(\\\\"update t set v=\\\\\\\\\\\\"migrated\\\\\\\\\\\\"\\\\");c.commit()"\\n' "''' + sys.executable + '''" > "$3/bin/alembic"
        chmod +x "$3/bin/pip" "$3/bin/alembic"
        printf '#!/usr/bin/env bash\\nexec "%s" "$@"\\n' "''' + sys.executable + '''" > "$3/bin/python"
        chmod +x "$3/bin/python"
    ''')
    return d


def git(*args, cwd, **kw):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}, **kw)


@pytest.fixture
def box(tmp_path):
    """A pretend server: stand-in commands, a local origin with three release tags."""
    stubs = make_stubs(tmp_path / "stubs")
    origin = tmp_path / "origin"
    origin.mkdir()
    git("init", "-q", "-b", "main", cwd=origin)
    shutil.copytree(ROOT / "mailroom_web", origin / "mailroom_web", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "deploy", origin / "deploy")
    shutil.copy(ROOT / "requirements.txt", origin / "requirements.txt")
    for tag in ("v2026.01.01", "v2026.02.01", BAD_TAG):
        (origin / "VERSION").write_text(tag)
        git("add", "-A", cwd=origin)
        git("commit", "-q", "-m", tag, cwd=origin)
        git("tag", tag, cwd=origin)
    b = type("Box", (), {})()
    b.tmp, b.stubs, b.origin = tmp_path, stubs, origin
    b.log = tmp_path / "stub.log"
    b.log.write_text("")
    b.etc, b.app, b.backups = tmp_path / "etc", tmp_path / "opt" / "mailroom", tmp_path / "backups"
    b.env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "STUB_LOG": str(b.log),
             "ETC_DIR": str(b.etc), "APP_DIR": str(b.app), "BACKUP_DIR": str(b.backups),
             "SKIP_OS_CHECK": "1", "PYTHON": str(stubs / "python-stub"), "SRC_REPO": str(origin),
             "REPO_URL": str(origin), "SSHD_OUT": str(tmp_path / "sshd.out"), "DOMAIN": "app.example.test", "HEALTH_URL": "http://stub/health"}
    return b


def log_lines(box):
    return box.log.read_text().splitlines()


# --- setup.sh ---------------------------------------------------------------------------------

def setup(box, *args, **extra):
    return subprocess.run(["bash", str(SETUP), *args], env={**box.env, **extra}, capture_output=True,
                          text=True, timeout=120)


def test_setup_builds_a_running_server_and_is_safe_to_run_again(box):
    r = setup(box, "v2026.01.01")
    assert r.returncode == 0, r.stderr + r.stdout
    env_file = box.etc / "mailroom" / "env"
    text = env_file.read_text()
    assert "BASE_URL=https://app.example.test" in text and "SCHEMA_MANAGED=alembic" in text
    assert "change-me" not in text and len(dict(l.split("=", 1) for l in text.splitlines() if "=" in l)["MAILROOM_SECRET_KEY"]) >= 32
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o640
    assert (box.app / "VERSION").read_text() == "v2026.01.01"
    caddy = (box.etc / "caddy" / "Caddyfile").read_text()
    assert "app.example.test {" in caddy and "reverse_proxy 127.0.0.1:8000" in caddy
    for unit in ("mailroom-web.service", "mailroom-worker.service", "mailroom-backup.timer", "mailroom-watchdog.timer"):
        assert (box.etc / "systemd" / "system" / unit).exists()
    assert "Restart=always" in (box.etc / "systemd" / "system" / "mailroom-web.service").read_text()
    assert (box.etc / "apt" / "apt.conf.d" / "20auto-upgrades").exists()
    assert (box.etc / "logrotate.d" / "mailroom").exists()
    log = log_lines(box)
    # the firewall lets SSH in before it is switched on
    ufw = [l for l in log if l.startswith("ufw")]
    assert ufw.index("ufw allow 22/tcp") < ufw.index("ufw --force enable")
    assert "ufw allow 80/tcp" in ufw and "ufw allow 443/tcp" in ufw
    assert any(l.startswith("apt-get install") and "unattended-upgrades" in l and "caddy" in l for l in log)
    assert sum("CREATE ROLE" in l for l in log) == 1 and "CREATE ROLE mailroom LOGIN CREATEDB" in "\n".join(log)
    assert any(l.startswith("alembic upgrade head") for l in log)
    assert any(l.startswith("systemctl enable --now mailroom-web.service mailroom-worker.service") for l in log)
    # a second run changes nothing that matters
    before = env_file.read_bytes()
    box.log.write_text("")
    r2 = setup(box, "v2026.01.01")
    assert r2.returncode == 0, r2.stderr + r2.stdout
    assert env_file.read_bytes() == before                         # the settings file is never rewritten
    log2 = "\n".join(log_lines(box))
    assert "useradd" not in log2 and "CREATE ROLE" not in log2 and "CREATE DATABASE" not in log2
    assert "daemon-reload" not in log2 and "reload-or-restart" not in log2    # nothing changed, nothing restarted


def test_setup_never_prints_the_secrets(box):
    r = setup(box)
    text = (box.etc / "mailroom" / "env").read_text()
    for line in text.splitlines():
        k, _, v = line.partition("=")
        if k in ("MAILROOM_SECRET_KEY", "BACKUP_PASSPHRASE", "DATABASE_URL"):
            assert v and v not in r.stdout + r.stderr


def test_setup_refuses_other_systems_and_bad_input(box):
    (box.etc).mkdir(parents=True, exist_ok=True)
    (box.etc / "os-release").write_text('ID=fedora\nVERSION_ID=40\nPRETTY_NAME="Fedora"\n')
    env = {k: v for k, v in box.env.items() if k != "SKIP_OS_CHECK"}
    r = subprocess.run(["bash", str(SETUP)], env=env, capture_output=True, text=True)
    assert r.returncode == 1 and "Debian 12 or Ubuntu 24.04" in r.stderr
    (box.etc / "os-release").write_text('ID=ubuntu\nVERSION_ID="24.04"\n')
    assert subprocess.run(["bash", str(SETUP)], env=env, capture_output=True, text=True).returncode == 0
    assert setup(box, "not-a-tag").returncode == 1
    assert setup(box, DOMAIN="bad domain;rm").returncode == 1


def test_setup_stops_when_the_server_does_not_answer(box):
    script(box.stubs / "curl", "exit 22\n")
    script(box.stubs / "sleep", "exit 0\n")
    r = setup(box)
    assert r.returncode == 1 and "did not answer" in r.stderr


# --- update.sh ---------------------------------------------------------------------------------

@pytest.fixture
def live(box):
    """A running install at v2026.01.01 with a SQLite database that holds 'before'."""
    box.app.parent.mkdir(parents=True)
    git("clone", "-q", str(box.origin), str(box.app), cwd=box.tmp)
    git("checkout", "-q", "v2026.01.01", cwd=box.app)
    (box.app / "venv" / "bin").mkdir(parents=True)
    subprocess.run([str(box.stubs / "python-stub"), "-m", "venv", str(box.app / "venv")], env=box.env, check=True)
    db = box.tmp / "app.db"
    con = sqlite3.connect(db)
    con.execute("create table t (v text)")
    con.execute("insert into t values ('before')")
    con.execute("create table users (id integer)")
    con.execute("create table mailboxes (id integer)")
    con.commit()
    con.close()
    (box.etc / "mailroom").mkdir(parents=True)
    (box.etc / "mailroom" / "env").write_text(
        f"MAILROOM_SECRET_KEY={'k' * 32}\nBACKUP_PASSPHRASE=a-long-test-passphrase\nDATABASE_URL=sqlite:///{db}\n")
    kek = box.etc / "mailroom" / "kek"                    # slice 67: the key file the server already has
    kek.write_text(os.urandom(32).hex())
    kek.chmod(0o640)
    box.db = db
    box.env.update({"RUN_AS": "", "DB_FILE": str(db), "BAD_TAG": BAD_TAG, "HEALTH_TRIES": "2", "HEALTH_WAIT": "0",
                    "SERVICES": "web.service worker.service", "SYSTEMCTL": "systemctl", "PYTHONPATH": ""})
    return box


def update(box, tag, **extra):
    return subprocess.run(["bash", str(UPDATE), tag], env={**box.env, **extra}, capture_output=True,
                          text=True, timeout=120)


def head_tag(box):
    return git("-c", f"safe.directory={box.app}", "describe", "--tags", "--exact-match", "HEAD",
               cwd=box.app).stdout.strip()


def value(box):
    con = sqlite3.connect(box.db)
    try:
        return con.execute("select v from t").fetchone()[0]
    finally:
        con.close()


def test_update_backs_up_installs_migrates_restarts_and_checks(live):
    r = update(live, "v2026.02.01")
    assert r.returncode == 0, r.stderr + r.stdout
    assert head_tag(live) == "v2026.02.01"
    assert len(list(live.backups.glob("mailroom-*.bak"))) >= 1
    log = log_lines(live)
    i = lambda s: next(n for n, l in enumerate(log) if l.startswith(s))
    assert i("systemctl stop web.service") < i("alembic upgrade head") < i("systemctl start web.service")
    assert value(live) == "migrated"                              # the migration really ran


def test_update_rolls_back_code_and_database_when_the_health_check_fails(live):
    r = update(live, BAD_TAG)
    assert r.returncode == 1, r.stderr + r.stdout
    assert head_tag(live) == "v2026.01.01"                          # old code is back
    assert value(live) == "before"                                  # the migration was undone by the restore
    assert "Rolled back" in r.stderr and "did NOT happen" in r.stderr
    starts = [l for l in log_lines(live) if l.startswith("systemctl start")]
    assert len(starts) == 4                                         # started after the update and after the rollback


def test_update_rolls_back_when_the_migration_fails(live):
    r = update(live, "v2026.02.01", FAIL_MIGRATE="1")
    assert r.returncode == 1 and "migration failed" in r.stderr
    assert head_tag(live) == "v2026.01.01" and value(live) == "before"


def test_update_never_makes_a_key_file_and_stops_without_one(live):
    (live.etc / "mailroom" / "kek").unlink()
    r = update(live, "v2026.02.01")
    assert r.returncode == 2 and "No key file" in r.stderr and "Nothing was changed" in r.stderr
    assert not (live.etc / "mailroom" / "kek").exists()
    assert head_tag(live) == "v2026.01.01" and value(live) == "before"
    assert not any(l.startswith("systemctl stop") for l in log_lines(live))


def test_update_rolls_back_when_the_install_fails(live):
    r = update(live, "v2026.02.01", FAIL_PIP="1")
    assert r.returncode in (1, 3)
    assert head_tag(live) == "v2026.01.01" and value(live) == "before"


def test_update_to_a_tag_that_does_not_exist_changes_nothing(live):
    r = update(live, "v2030.01.01")
    assert r.returncode == 1 and "no release" in r.stderr.lower()
    assert head_tag(live) == "v2026.01.01" and value(live) == "before"
    assert not any("systemctl stop" in l for l in log_lines(live))        # the running service was never touched


def test_update_refuses_a_badly_named_tag_before_doing_anything(live):
    for bad in ("main", "v1", "v2026.02.01; rm -rf /", ""):
        r = update(live, bad)
        assert r.returncode == 2, bad
    assert list(live.backups.glob("mailroom-*.bak")) == []
    assert head_tag(live) == "v2026.01.01"


def test_update_stops_before_any_change_when_the_backup_fails(live):
    r = update(live, "v2026.02.01", BACKUP_DIR="/proc/nope/backups")
    assert r.returncode == 1 and "backup failed" in r.stderr.lower()
    assert head_tag(live) == "v2026.01.01" and value(live) == "before"
    assert log_lines(live)[-1].startswith("systemctl start")               # stopped for the backup, started again


def test_update_when_already_on_the_tag_just_checks_health(live):
    r = update(live, "v2026.01.01")
    assert r.returncode == 0 and "Already on" in r.stdout
    assert not any(l.startswith("alembic") for l in log_lines(live))


def test_scripts_are_executable_and_the_web_unit_always_restarts():
    for s in (SETUP, UPDATE):
        assert os.access(s, os.X_OK)
        assert subprocess.run(["bash", "-n", str(s)]).returncode == 0
    assert "Restart=always" in (ROOT / "deploy" / "systemd" / "mailroom-web.service").read_text()
    assert "Restart=always" in (ROOT / "deploy" / "systemd" / "mailroom-worker.service").read_text()


def test_update_stops_the_services_before_the_backup_so_nothing_is_lost_on_rollback(live):
    update(live, BAD_TAG)
    log = log_lines(live)
    first_stop = next(n for n, l in enumerate(log) if l.startswith("systemctl stop"))
    assert first_stop < min(n for n, l in enumerate(log) if l.startswith("pip") or l.startswith("alembic"))
    assert len(list(live.backups.glob("mailroom-*.bak"))) == 1


def test_scripts_work_when_root_runs_git_in_a_folder_owned_by_the_service_user(live):
    for dirpath, dirs, files in os.walk(live.app):
        for n in dirs + files:
            os.lchown(os.path.join(dirpath, n), 65534, 65534)
    os.chown(live.app, 65534, 65534)
    r = update(live, "v2026.02.01")
    assert r.returncode == 0, r.stderr
    assert head_tag(live) == "v2026.02.01"


def test_setup_on_an_installed_server_does_not_silently_change_versions(box):
    assert setup(box, "v2026.01.01").returncode == 0
    r = setup(box, "v2026.02.01")
    assert r.returncode == 1 and "update.sh" in r.stderr
    assert (box.app / "VERSION").read_text() == "v2026.01.01"
    assert setup(box, "v2026.01.01").returncode == 0                 # same version again is fine


def test_setup_allows_every_ssh_port_including_ones_set_in_drop_in_files(box):
    (box.tmp / "sshd.out").write_text("port 2222\nport 22022\nlistenaddress 0.0.0.0\n")
    box.env["SSHD"] = str(box.stubs / "sshd")
    assert setup(box).returncode == 0
    ufw = [l for l in log_lines(box) if l.startswith("ufw")]
    assert "ufw allow 2222/tcp" in ufw and "ufw allow 22022/tcp" in ufw and "ufw allow 22/tcp" not in ufw
    assert max(i for i, l in enumerate(ufw) if l.startswith("ufw allow")) < ufw.index("ufw --force enable")


def test_setup_falls_back_to_the_config_files_for_the_ssh_port(box):
    (box.etc / "ssh" / "sshd_config.d").mkdir(parents=True)
    (box.etc / "ssh" / "sshd_config").write_text("Include /etc/ssh/sshd_config.d/*.conf\n")
    (box.etc / "ssh" / "sshd_config.d" / "50-cloud.conf").write_text("Port 2200\nPort 2201\n")
    box.env["SSHD"] = "/nonexistent/sshd"
    assert setup(box).returncode == 0
    ufw = [l for l in log_lines(box) if l.startswith("ufw")]
    assert "ufw allow 2200/tcp" in ufw and "ufw allow 2201/tcp" in ufw


def test_no_secret_is_ever_on_a_command_line(box):
    assert setup(box).returncode == 0
    secrets = [l.partition("=")[2] for l in (box.etc / "mailroom" / "env").read_text().splitlines()
               if l.startswith(("MAILROOM_SECRET_KEY", "BACKUP_PASSPHRASE"))]
    password = (box.etc / "mailroom" / "env").read_text().split("mailroom:")[1].split("@")[0]
    # the stand-in logs every command the script ran as another user, and the SQL it was given
    cmdlines = [l for l in log_lines(box) if l.startswith("runuser")]
    assert cmdlines and not any(x in l for l in cmdlines for x in secrets + ["postgresql+psycopg", "DATABASE_URL"])
    assert not any(password in l for l in cmdlines)


def test_setup_recovers_when_the_settings_file_was_lost_after_the_role_was_made(box):
    assert setup(box).returncode == 0
    (box.etc / "mailroom" / "env").unlink()                          # e.g. an earlier run stopped half way
    box.log.write_text("")
    r = setup(box)
    assert r.returncode == 0, r.stderr
    log = "\n".join(log_lines(box))
    assert "ALTER ROLE mailroom PASSWORD" in log and "CREATE ROLE" not in log
    assert (box.etc / "mailroom" / "env").exists()


def test_setup_on_an_existing_install_never_mints_a_key_file_it_cannot_justify(box):
    assert setup(box, "v2026.01.01").returncode == 0
    kek = box.etc / "mailroom" / "kek"
    assert kek.exists() and stat.S_IMODE(kek.stat().st_mode) == 0o640          # a fresh install gets one
    kek.unlink()
    r = setup(box, "v2026.01.01")             # settings exist, key file gone, database cannot be asked (stand-in)
    assert r.returncode == 1 and "no key file was made" in r.stderr
    assert not kek.exists()
