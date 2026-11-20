#!/usr/bin/env python3
"""Apply a setup file (categories and tag colours) to one account. Dry run by default; --apply writes.
  scripts/apply_setup.py --email you@example.com --file docs/mac-mailroom/guy-setup.json [--apply]
Prints counts only. Undo: Start again > the setup step."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mailroom_web.setupfile import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
