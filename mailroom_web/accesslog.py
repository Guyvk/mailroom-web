"""The staff access log (slice 67): every admin action, and every opening of a user's data that the user or the
user's own background jobs did not make. Fixed codes and ids only (never content, never an address).

Each user sees the rows about them under Your data ("Mailroom staff access: none" while there are none).
Site-wide admin actions (making invite codes, sending a beta invitation, starting or cancelling the end of the
service) are kept with no user. Nothing here logs to the application log either.
"""

from datetime import timedelta

from sqlalchemy import select

from .models import AccessLog, utcnow

SUPPORT_HOURS = 24

# code -> what the user reads under Your data
WORDS = {
    "support_on": "You let Mailroom support see your account for 24 hours",
    "support_off": "You ended Mailroom support's access",
    "support_view": "Mailroom support looked at your account while you allowed it",
    "feedback_shot": "Mailroom support opened the screenshot you attached to a feedback note",
    "admin_invites": "An admin made invite codes",
    "admin_beta_invite": "An admin sent a beta invitation",
    "admin_google_on": "An admin switched the Google button on for your account",
    "admin_google_off": "An admin switched the Google button off for your account",
    "admin_end": "An admin started the end of the service",
    "admin_end_cancel": "An admin cancelled the end of the service",
    # maintenance tools the server operator runs from the command line (they open the data of the account named)
    "cli_token_create": "The server operator made a sync token for your account with a command-line tool",
    "cli_setup_apply": "The server operator applied a setup file (buckets, tags) to your account with a command-line tool",
    "cli_seal": "Mailroom's encryption tool opened your stored data once to check it and seal what was stored before",
    "cli_rollback": "The server operator turned the encryption of your stored data off (to go back to an older version)",
}
STAFF = ("support", "admin", "system")


def record(db, action, actor, user_id=None, actor_id=None, now=None):
    if action not in WORDS or actor not in ("user",) + STAFF:
        raise ValueError("unknown access log entry")
    db.add(AccessLog(user_id=user_id, actor=actor, actor_id=actor_id, action=action, at=now or utcnow()))


def rows_for(db, user_id, limit=100):
    return list(db.scalars(select(AccessLog).where(AccessLog.user_id == user_id)
                           .order_by(AccessLog.at.desc(), AccessLog.id.desc()).limit(limit)))


def support_active(user, now=None) -> bool:
    return bool(user.support_until and user.support_until > (now or utcnow()))


def support_until(now):
    return now + timedelta(hours=SUPPORT_HOURS)
