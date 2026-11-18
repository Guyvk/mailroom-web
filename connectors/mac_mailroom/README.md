# Mac Mailroom -> Mailroom web connector

Pushes the contacts and opportunities (projects) of the single-user Mailroom on the owner's Mac to the
owner's account on Mailroom web, and saves what was changed on the web so the Mac app can apply it later.
**The Mac app itself is not changed**, and the connector only ever opens its database read-only
(`file:...?mode=ro` plus `PRAGMA query_only`). Python standard library only.

What goes over the wire: contacts and opportunities (the fields in `docs/mac-mailroom/schema.sql` that the
web app has a place for). No mail, no mailbox passwords, nothing else. Output of the script is counts only,
never names or addresses.

## Install (for Claude on the Mac, once Guy has said yes)

1. Make a token: sign in to the web app, Settings > Connected apps > "Make a token" (name: Mailroom on my
   Mac), or on the server: `python -m mailroom_web.tokens create --email <address> --name "Mailroom on my Mac"`.
   The token is shown once.
2. Put it in the Keychain (never in a file or a chat):
   `security add-generic-password -s mailroom-web-sync -a "$USER" -w` (it asks for the token).
   Or set `MAILROOM_WEB_TOKEN` in the environment of the job.
3. Look first, nothing is sent: `python3 connectors/mac_mailroom/sync.py --dry-run`.
4. Run it once: `python3 connectors/mac_mailroom/sync.py`.
5. Every 15 minutes: copy `com.mailroom.web-sync.plist` to `~/Library/LaunchAgents/`, replace `__HOME__`,
   then `launchctl load ~/Library/LaunchAgents/com.mailroom.web-sync.plist`.

State is in `~/.config/mailroom-web-sync/state.json` (what was pushed last); changes pulled from the web are
in `web-changes.json` there. To push everything again, delete `state.json`.

## Rules

- A record changed on the web after its last push is **not** overwritten. It shows in the web app under
  Settings > Connected apps with both versions and a "use this one" choice.
- Contacts match the web app's own contacts by email (no duplicates).
- Never run it against anything but the owner's own Mac database and the owner's own account.
