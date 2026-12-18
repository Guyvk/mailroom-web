"""The Getting started list (simple start a1, a14, a15). Tenant-scoped; every query filters by user_id.

The state lives in the user's existing preferences row (key `start`, prefs.py): no table of its own.
Only an account made after this change carries it (`start_begin`, at its first sign-in), so an older account
sees no list, no new default and no change to its morning mail, buckets or time zone (invariant 32).
Nothing here touches a mailbox, sends or logs anything.
"""

from . import prefs as prefs_mod


class StartMixin:
    def start_state(self):
        """The saved Getting started state, or None for an account that never had one."""
        return self.prefs().get("start")

    def start_is_new(self) -> bool:
        st = self.start_state()
        return bool(st and st["new"])

    def start_begin(self):
        """First sign-in of a brand-new account: mark it as new. The morning mail stays OFF until the person
        says yes (a14); the starter set for such an account leaves Music industry out (a15). Safe to repeat."""
        if self.user.is_demo or self.start_state() is not None:
            return
        self.set_prefs({"start": {"new": True}})
        if self.user.morning_enabled:
            self.user.morning_enabled = False
            self.db.merge(self.user)
            self.db.commit()

    def start_steps(self) -> list:
        st = self.start_state() or {"new": False, "closed": False, "skipped": [], "morning": ""}
        skipped = set(st["skipped"])
        has_box = bool(self.mailboxes())
        morning_done = bool(st["morning"]) or not st["new"]     # an older account already has its own morning setting
        steps = [
            dict(id="connect", title="Connect a mailbox", done=has_box, href="/mailboxes/new", cta="Connect",
                 text="Mailroom reads your mail and changes nothing in it."),
            dict(id="morning", title="Morning mail", done=morning_done, href="/settings", cta="Settings",
                 text=("A short mail on weekdays with the people waiting longest. "
                       + ("You said yes." if st["morning"] == "yes" else "You said no." if st["morning"] == "no"
                          else "Do you want it?" if st["new"] else "You can change it in Settings."))),
            dict(id="sets", title="Starter sets", done=bool(self.pack_runs()), href="/start", cta="Choose",
                 text="Buckets and tags for your kind of work. You see what they add first."),
            dict(id="password", title="A password", done=bool(self.user.password_hash), href="/settings?password=1",
                 cta="Set one", text="Optional. Log in without waiting for an email."),
        ]
        for s in steps:
            s["skipped"] = s["id"] in skipped and not s["done"]
            s["open"] = not s["done"] and not s["skipped"]
        return steps

    def start_card(self):
        """The steps for the card on the Digest, or None (not a new account, closed, or nothing left to do)."""
        st = self.start_state()
        if not st or not st["new"] or st["closed"] or self.user.is_demo:
            return None
        steps = self.start_steps()
        return steps if any(s["open"] for s in steps) else None

    def start_skip(self, step: str):
        if step not in prefs_mod.START_STEPS:
            raise ValueError("unknown step")
        st = dict(self.start_state() or {"new": False, "closed": False, "skipped": [], "morning": ""})
        st["skipped"] = sorted(set(st["skipped"]) | {step}, key=prefs_mod.START_STEPS.index)
        self.set_prefs({"start": st})

    def start_close(self):
        st = dict(self.start_state() or {"new": False, "closed": False, "skipped": [], "morning": ""})
        st["closed"] = True
        self.set_prefs({"start": st})

    def start_morning(self, answer: str, zone_guess: str = ""):
        """The one yes/no question (a14). Yes switches the morning mail on, in the time zone the browser reported
        while the zone is still untouched; no leaves it off. Either way it is not asked again."""
        from . import morning                     # late: morning imports the scope
        if answer not in ("yes", "no"):
            raise ValueError("bad answer")
        st = dict(self.start_state() or {"new": False, "closed": False, "skipped": [], "morning": ""})
        st["morning"] = answer
        self.set_prefs({"start": st})
        zone = self.user.timezone or "UTC"
        if answer == "yes" and zone == "UTC" and morning.valid_zone(zone_guess):
            zone = zone_guess
        self.update_morning(answer == "yes", self.user.morning_time or "08:00", zone)
