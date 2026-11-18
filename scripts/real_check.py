#!/usr/bin/env python3
"""Read-only check of real mailboxes. See mailroom_web/realcheck.py.

Environment, per mailbox NAME (letters and digits):
  REAL_<NAME>_IMAP_HOST, _IMAP_PORT (993), _USER, _PASSWORD, _SMTP_HOST, _SMTP_PORT (587)
Prints counts and timings only. Exit 0 = ok, 1 = failed or a forbidden command was attempted.
Run it only in the separate routine that holds the credentials, never in the builder.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mailroom_web.realcheck import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
