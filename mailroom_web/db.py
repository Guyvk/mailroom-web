"""Engine and session plumbing. Portable SQL only (SQLite dev, Postgres prod)."""

from datetime import timezone

from sqlalchemy import DateTime, create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    """Always timezone-aware UTC in Python, whatever the backend returns."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime refused; use aware UTC")
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    pass


LOCK_TIMEOUT_MS = 15000


def make_engine(url):
    kwargs = {"hide_parameters": True}        # errors must never carry bound values (emails, ids)
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool
    elif url.startswith("postgresql"):
        # Waiting for another transaction's lock ends in an error, never in a site that hangs for ever.
        kwargs["connect_args"] = {"options": f"-c lock_timeout={LOCK_TIMEOUT_MS}"}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    return engine


def make_session_factory(engine, kek=None):
    """`kek`: the key-encryption key (slice 67, crypto.load_kek); sessions without it cannot seal or open content."""
    from .crypto import KekBox
    box = kek if isinstance(kek, KekBox) or not kek else KekBox(kek)     # never shown by repr()
    return sessionmaker(bind=engine, expire_on_commit=False, info={"mr_kek": box} if box else {})


class SchemaNotReady(RuntimeError):
    pass


def init_db(engine, managed=None, kek=None):
    """Development: create tables and apply the small in-place upgrades.
    Production (SCHEMA_MANAGED=alembic): Alembic owns the schema, so nothing is
    created or altered here (that would race the migration); the app only
    refuses to start when the database has not been migrated yet."""
    import os
    from . import models  # noqa: F401  (register tables)
    if managed is None:
        managed = os.environ.get("SCHEMA_MANAGED", "").lower() == "alembic"
    if managed:
        from sqlalchemy import inspect
        if "alembic_version" not in inspect(engine).get_table_names():
            raise SchemaNotReady("The database has not been migrated. Run: alembic upgrade head")
        _check_at_head(engine)
        return
    Base.metadata.create_all(engine)
    _store_less_cleanup(engine, kek)
    _add_freshness_columns(engine)
    _add_morning_columns(engine)
    _add_login_token_columns(engine)
    _add_invite_columns(engine)
    _add_google_mail_columns(engine)
    _add_payment_columns(engine)
    _add_contact_columns(engine)


def _store_less_cleanup(engine, kek=None):
    """Databases made before "store less": add the preview column, then wipe
    stored full bodies. A no-op on a fresh or already-clean database."""
    from sqlalchemy import inspect, text
    from .models import Message
    if "preview" not in {c["name"] for c in inspect(engine).get_columns("messages")}:
        try:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE messages ADD COLUMN preview VARCHAR(200) DEFAULT ''"))
        except Exception:
            # Web and worker may start together; the other one added it first.
            if "preview" not in {c["name"] for c in inspect(engine).get_columns("messages")}:
                raise
    from . import sync
    with make_session_factory(engine, kek)() as db:
        sync.wipe_stored_bodies(db)


def _add_freshness_columns(engine):
    """Databases made before slice 6: add the mailbox freshness columns."""
    from sqlalchemy import inspect, text
    cols = {
        "months_read": "INTEGER DEFAULT 0",
        "fail_count": "INTEGER DEFAULT 0",
        "failing_since": "TIMESTAMP WITH TIME ZONE",
        "failure_mail_sent": "BOOLEAN DEFAULT FALSE",
        "operator_alerted": "BOOLEAN DEFAULT FALSE",
        "auth_type": "VARCHAR(16) DEFAULT 'password'",
    }
    have = {c["name"] for c in inspect(engine).get_columns("mailboxes")}
    added_months = False
    for name, ddl in cols.items():
        if name in have:
            continue
        try:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE mailboxes ADD COLUMN {name} {ddl}"))
            added_months = added_months or name == "months_read"
        except Exception:
            # Web and worker may start together; the other one added it first.
            if name not in {c["name"] for c in inspect(engine).get_columns("mailboxes")}:
                raise
    if added_months:
        # Mailboxes read under the old 90-day rule have three months already.
        with engine.begin() as conn:
            conn.execute(text("UPDATE mailboxes SET months_read = 3 "
                              "WHERE last_sync_at IS NOT NULL"))


def _add_morning_columns(engine):
    """Databases made before slice 9: add the user's morning-mail settings."""
    from sqlalchemy import inspect, text
    cols = {
        "password_hash": "VARCHAR(200)",
        "morning_enabled": "BOOLEAN DEFAULT TRUE",
        "morning_time": "VARCHAR(5) DEFAULT '08:00'",
        "timezone": "VARCHAR(64) DEFAULT 'UTC'",
        "morning_last_date": "VARCHAR(10)",
        "ai_enabled": "BOOLEAN DEFAULT FALSE",
        "ai_month": "VARCHAR(7)",
        "ai_count": "INTEGER DEFAULT 0",
        "export_monthly": "BOOLEAN DEFAULT FALSE",
        "export_last": "VARCHAR(7)",
        "first_today_at": "TIMESTAMP WITH TIME ZONE",
        "is_demo": "BOOLEAN DEFAULT FALSE",
        "checkin7_sent": "BOOLEAN DEFAULT FALSE",
        "checkin21_sent": "BOOLEAN DEFAULT FALSE",
        "checkin_optout": "BOOLEAN DEFAULT FALSE",
        "active_days": "INTEGER NOT NULL DEFAULT 0",
        "active_last_day": "VARCHAR(10)",
        "donate_hide_until": "TIMESTAMP WITH TIME ZONE",
    }
    have = {c["name"] for c in inspect(engine).get_columns("users")}
    for name, ddl in cols.items():
        if name in have:
            continue
        try:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {name} {ddl}"))
        except Exception:
            if name not in {c["name"] for c in inspect(engine).get_columns("users")}:
                raise


def _add_login_token_columns(engine):
    """Databases made before slice 27: the invite code typed with a sign-in request.
    Before simple-start a8: the 6-digit code that travels with the link (hash, browser binding, tries)."""
    from sqlalchemy import inspect, text
    cols = {"invite_hash": "VARCHAR(64)", "code_hash": "VARCHAR(64)", "browser_hash": "VARCHAR(64)",
            "code_tries": "INTEGER NOT NULL DEFAULT 0"}
    for name, ddl in cols.items():
        if name in {c["name"] for c in inspect(engine).get_columns("login_tokens")}:
            continue
        try:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE login_tokens ADD COLUMN {name} {ddl}"))
                if name == "browser_hash":
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_login_tokens_browser_hash ON login_tokens (browser_hash)"))
        except Exception:
            if name not in {c["name"] for c in inspect(engine).get_columns("login_tokens")}:
                raise


def _add_invite_columns(engine):
    """Databases made before slice 68: the address an invite was mailed to."""
    from sqlalchemy import inspect, text
    if "invited_email_hash" in {c["name"] for c in inspect(engine).get_columns("invite_codes")}:
        return
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE invite_codes ADD COLUMN invited_email_hash VARCHAR(64)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_invite_codes_invited_email_hash ON invite_codes (invited_email_hash)"))
    except Exception:
        if "invited_email_hash" not in {c["name"] for c in inspect(engine).get_columns("invite_codes")}:
            raise


def _add_google_mail_columns(engine):
    """Databases made before the Google mailbox button (migration 0032)."""
    from sqlalchemy import inspect, text
    wanted = (("users", "google_mail", "BOOLEAN"),
              ("invite_codes", "google_mail", "BOOLEAN NOT NULL DEFAULT FALSE"),
              ("oauth_states", "kind", "VARCHAR(16) NOT NULL DEFAULT ''"),
              ("oauth_states", "data_enc", "TEXT"))
    for table, name, ddl in wanted:
        if name in {c["name"] for c in inspect(engine).get_columns(table)}:
            continue
        try:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        except Exception:
            if name not in {c["name"] for c in inspect(engine).get_columns(table)}:
                raise


def _add_payment_columns(engine):
    """Databases made before slice 28: the Stripe payment intent on an order."""
    from sqlalchemy import inspect, text
    if "payment_ref" in {c["name"] for c in inspect(engine).get_columns("payments")}:
        return
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE payments ADD COLUMN payment_ref VARCHAR(80)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_payments_payment_ref ON payments (payment_ref)"))
    except Exception:
        if "payment_ref" not in {c["name"] for c in inspect(engine).get_columns("payments")}:
            raise


def _add_contact_columns(engine):
    """Databases made before slice 42: the contact's own "confirmed" tick."""
    from sqlalchemy import inspect, text
    if "confirmed" in {c["name"] for c in inspect(engine).get_columns("contacts")}:
        return
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE contacts ADD COLUMN confirmed BOOLEAN NOT NULL DEFAULT FALSE"))
    except Exception:
        if "confirmed" not in {c["name"] for c in inspect(engine).get_columns("contacts")}:
            raise


def _check_at_head(engine):
    """Managed mode: the database must be at the newest migration, or the new code
    would fail on a missing column or table at request time."""
    from pathlib import Path
    from sqlalchemy import text
    ini = Path(__file__).resolve().parent.parent / "alembic.ini"
    if not ini.exists():
        return                                  # installed without the migrations: nothing to compare
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ini.parent / "migrations"))
    heads = set(ScriptDirectory.from_config(cfg).get_heads())
    with engine.connect() as conn:
        current = {r[0] for r in conn.execute(text("select version_num from alembic_version"))}
    if current != heads:
        raise SchemaNotReady("The database is not at the newest migration. Run: alembic upgrade head")
