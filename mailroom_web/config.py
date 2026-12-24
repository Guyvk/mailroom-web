"""Settings, read from the environment. Nothing here has a secret default."""

import os
from dataclasses import dataclass, field


class ConfigError(RuntimeError):
    pass


def _bool(value, default=False):
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    secret_key: str
    database_url: str = "sqlite:///./mailroom_web.db"
    base_url: str = "http://localhost:8000"
    mail_backend: str = "console"          # console | smtp
    mail_from: str = "Mailroom <no-reply@localhost>"
    mail_smtp_host: str = ""
    mail_smtp_port: int = 587
    mail_smtp_user: str = ""
    mail_smtp_password: str = ""
    # Product limits and windows.
    mailbox_limit: int = 6                 # fair use, per user
    history_months: int = 12               # how much history is read, a month per pass
    retention_days: int = 365              # "12 months"
    digest_days: int = 14
    waiting_days: int = 30
    backup_days: int = 30                  # backups of deleted data are gone after this
    magic_link_minutes: int = 240          # a sign-in link works once, for 4 hours (owner decision 21 Nov)
    magic_link_per_window: int = 5         # requests per email per window
    magic_link_window_minutes: int = 15    # the rate-limit window (not the link's life)
    session_days: int = 30
    # Replies: seconds between pressing Send and the hand-off to SMTP.
    undo_seconds: int = 30
    # Worker.
    sync_interval_seconds: int = 180
    max_backoff_seconds: int = 3600        # a failing mailbox is retried at most this rarely
    stale_after_seconds: int = 3600        # failed / not synced for this long: tell people
    # AI drafts (off until ANTHROPIC_API_KEY is set; each user also switches it on).
    anthropic_api_key: str = ""
    ai_model: str = "claude-sonnet-5-5"
    ai_monthly_limit: int = 100
    ai_sort_monthly_limit: int = 200       # AI_SORT_MONTHLY_LIMIT: sorted messages a month on Mailroom's AI (separate from drafts)
    # Sign in with Microsoft (OAuth2). Off until MS_CLIENT_ID is set.
    ms_client_id: str = ""
    ms_client_secret: str = ""
    ms_tenant: str = "common"
    # Google Contacts import (slice 37, read-only). Hidden until both are set.
    google_client_id: str = ""
    google_client_secret: str = ""
    # "Continue with Google" on login/join (slice google-login). Off until Guy added the redirect URI
    # https://app.mailroom.studio/login/google/callback to the OAuth client: GOOGLE_LOGIN=1.
    google_login: bool = False
    # Google Contacts import asks a sensitive scope (Google must verify the app first), so on a server it has its own
    # switch, off unless GOOGLE_CONTACTS=1: setting the client for log-in must not show it.
    google_contacts: bool = True
    # "Sign in with Google" for a Gmail mailbox (googlemail.py), only for people with users.google_mail. On whenever the
    # Google client is configured; GOOGLE_MAIL=0 switches it off everywhere.
    google_mail: bool = True
    # Payment (slice 15). Off until PAYMENT_REQUIRED=1; then an account needs a paid
    # order (Stripe webhook) or an invite code before anything but Your data works.
    payment_required: bool = False
    stripe_webhook_secret: str = ""
    checkout_url: str = ""
    carbon_views: tuple = ()               # CARBON_VIEWS (default "today,crm,pipeline" when the env var is absent; "" turns all off): finished /m/ views that replace the old pages (today, contacts, projects, settings)
    signup_mode: str = "invite"            # SIGNUP_MODE: "invite" (a new address needs an invite code) or "open"
    waitlist_url: str = "https://mailroom.studio/#join"   # WAITLIST_URL: where "invite-only" sends people
    # Waitlist signups on the site get a beta invite at once (POST /waitlist/invite from site/join.php).
    # Since 21 Dec 2026 sales are open: public free invites are OFF unless WAITLIST_AUTO_INVITE is 1/true/yes/on.
    waitlist_auto_invite: bool = False
    friends_link: bool = True              # FRIENDS_LINK=0 turns the private /kelp-can-try page into a 404
    donate_url: str = ""                   # DONATE_URL: Stripe "customer chooses the price" Payment Link (empty: no chip-in note)
    donate_link_id: str = ""               # DONATE_LINK_ID: its plink_ id, so the webhook can tell a donation from an order
    waitlist_invites_per_day: int = 50     # WAITLIST_INVITES_PER_DAY: flood guard for the public door
    demo_enabled: bool = True              # "Try the demo": throw-away accounts with made-up mail
    demo_max: int = 200                    # at most this many demo accounts at once
    payment_currency: str = "EUR"
    price_cents: int = 5000                # EUR 50 excluding VAT; a paid order must be at least this
    payment_accept_test: bool = False      # test-mode orders never unlock a real account
    operator_email: str = ""
    state_dir: str = ""                    # STATE_DIR: heartbeat, alert state (alerts off while empty)
    backup_dir: str = ""                   # BACKUP_DIR: where the backup status is read from
    health_url: str = ""                   # HEALTH_URL (default BASE_URL + /health)
    offsite_on: bool = False               # all OFFSITE_* storage settings are present
    support_email: str = "support@mailroom.studio"   # where the Help contact form goes (SUPPORT_EMAIL)
    admin_emails: tuple = ()               # who may open /admin (ADMIN_EMAILS, comma separated)               # optional: alert mail when a mailbox is stale
    # Connecting to loopback/private addresses is refused unless this is on
    # (dev and tests only): a hosted app that dials any host:port a customer
    # types is otherwise a way into the private network.
    allow_private_hosts: bool = False
    domain_lookup: bool = True             # DOMAIN_LOOKUP=0 turns off the work-address lookup (a5): only the domain is sent, see domainlookup.py
    # Slice 67: the key-encryption key lives in its own file (never in the env file, the repo or a backup).
    kek_file: str = "/etc/mailroom/kek"     # KEK_FILE
    allow_dev_kek: bool = False             # ALLOW_DEV_KEK=1: development/tests only, derive the KEK from the secret
    extra: dict = field(default_factory=dict)

    @property
    def ai_configured(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def ms_configured(self) -> bool:
        return bool(self.ms_client_id)

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def google_mail_on(self) -> bool:
        return self.google_mail and self.google_configured

    @property
    def secure_cookies(self) -> bool:
        return self.base_url.lower().startswith("https://")


def load_settings(env=None) -> Settings:
    env = os.environ if env is None else env
    secret = env.get("MAILROOM_SECRET_KEY", "")
    if len(secret) < 16 or "change-me" in secret.lower():
        raise ConfigError(
            "MAILROOM_SECRET_KEY must be set to a random string of at least "
            "16 characters (try: python -c 'import secrets;"
            "print(secrets.token_urlsafe(32))')")
    if _bool(env.get("PAYMENT_REQUIRED")) and not env.get("STRIPE_WEBHOOK_SECRET", "").strip():
        raise ConfigError("PAYMENT_REQUIRED=1 needs STRIPE_WEBHOOK_SECRET (otherwise nobody could ever pay).")
    return Settings(
        secret_key=secret,
        database_url=env.get("DATABASE_URL", Settings.database_url),
        base_url=env.get("BASE_URL", Settings.base_url).rstrip("/"),
        mail_backend=env.get("MAIL_BACKEND", "console").lower(),
        mail_from=env.get("MAIL_FROM", Settings.mail_from),
        mail_smtp_host=env.get("MAIL_SMTP_HOST", ""),
        mail_smtp_port=int(env.get("MAIL_SMTP_PORT", "587")),
        mail_smtp_user=env.get("MAIL_SMTP_USER", ""),
        mail_smtp_password=env.get("MAIL_SMTP_PASSWORD", ""),
        sync_interval_seconds=int(env.get("SYNC_INTERVAL_SECONDS", "180")),
        undo_seconds=max(0, int(env.get("UNDO_SECONDS", "30"))),
        anthropic_api_key=env.get("ANTHROPIC_API_KEY", "").strip(),
        ai_model=env.get("AI_MODEL", "").strip() or Settings.ai_model,
        ai_sort_monthly_limit=max(0, int(env.get("AI_SORT_MONTHLY_LIMIT", "200") or 200)),
        ms_client_id=env.get("MS_CLIENT_ID", "").strip(),
        ms_client_secret=env.get("MS_CLIENT_SECRET", "").strip(),
        ms_tenant=env.get("MS_TENANT", "common").strip() or "common",
        google_client_id=env.get("GOOGLE_CLIENT_ID", "").strip(),
        google_client_secret=env.get("GOOGLE_CLIENT_SECRET", "").strip(),
        google_login=_bool(env.get("GOOGLE_LOGIN"), False),
        google_contacts=_bool(env.get("GOOGLE_CONTACTS"), False),
        google_mail=env.get("GOOGLE_MAIL", "1").strip().lower() not in ("0", "false", "no", "off"),
        payment_required=_bool(env.get("PAYMENT_REQUIRED")),
        stripe_webhook_secret=env.get("STRIPE_WEBHOOK_SECRET", "").strip(),
        payment_currency=(env.get("PAYMENT_CURRENCY", "EUR").strip().upper() or "EUR"),
        price_cents=int(env.get("PRICE_CENTS", "5000")),
        payment_accept_test=_bool(env.get("PAYMENT_ACCEPT_TEST")),
        checkout_url=env.get("CHECKOUT_URL", "").strip(),
        carbon_views=tuple(v for v in (x.strip().lower() for x in env.get("CARBON_VIEWS", "today,crm,pipeline").split(",")) if v),
        signup_mode="open" if env.get("SIGNUP_MODE", "").strip().lower() == "open" else "invite",
        waitlist_url=env.get("WAITLIST_URL", "").strip() or Settings.waitlist_url,
        waitlist_auto_invite=env.get("WAITLIST_AUTO_INVITE", "").strip().lower() in ("1", "true", "yes", "on"),
        friends_link=env.get("FRIENDS_LINK", "1").strip().lower() not in ("0", "false", "no", "off"),
        donate_url=env.get("DONATE_URL", "").strip(),
        donate_link_id=env.get("DONATE_LINK_ID", "").strip(),
        waitlist_invites_per_day=int(env.get("WAITLIST_INVITES_PER_DAY", "50") or 50),
        demo_enabled=env.get("DEMO_ENABLED", "1").strip() != "0",
        demo_max=int(env.get("DEMO_MAX", "200") or 200),
        operator_email=env.get("OPERATOR_EMAIL", "").strip(),
        state_dir=env.get("STATE_DIR", "").strip(),
        backup_dir=env.get("BACKUP_DIR", "").strip(),
        health_url=env.get("HEALTH_URL", "").strip(),
        offsite_on=all(env.get(k, "").strip() for k in (
            "OFFSITE_ENDPOINT", "OFFSITE_BUCKET", "OFFSITE_ACCESS_KEY", "OFFSITE_SECRET_KEY")),
        support_email=env.get("SUPPORT_EMAIL", "").strip() or Settings.support_email,
        admin_emails=tuple(e.strip().lower() for e in env.get("ADMIN_EMAILS", "").split(",") if e.strip()),
        allow_private_hosts=_bool(env.get("ALLOW_PRIVATE_HOSTS")),
        domain_lookup=env.get("DOMAIN_LOOKUP", "1").strip().lower() not in ("0", "false", "no", "off"),
        # A KEK_FILE that is set must exist (no fallback). Unset: the standard path, or none with ALLOW_DEV_KEK.
        kek_file=(env["KEK_FILE"].strip() if env.get("KEK_FILE", "").strip() else
                  ("" if _bool(env.get("ALLOW_DEV_KEK")) else Settings.kek_file)),
        allow_dev_kek=_bool(env.get("ALLOW_DEV_KEK")),
    )
