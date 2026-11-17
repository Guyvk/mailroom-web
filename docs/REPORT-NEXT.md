# Notes for the next update mail to Guy

(Delete this content once a mail has gone out.)

## New since the last mail (17 Nov, 17:42)
- Slice 4 Waiting on you: merged earlier (#6).
- Slice 5 Today screen: merged (#7). One page with Waiting on you, Back today, a quiet summary line, six piles, Done / Later / Reply, keys.
- Slice 6 Fresh mail: merged (#8). Syncs every ~3 minutes with backoff, "checked 3 minutes ago", "3 of 12 months read", a plain mail to the user after an hour of trouble, an operator alert.
- Slice 7 Connect flow: merged (#9). Provider-by-provider steps for Gmail, iCloud, Yahoo, Fastmail, own domain, plain error messages.
- Slice 8 Sign in with Microsoft: built against fakes (see PR); it only works for real after question 1.

## Questions
1. Microsoft sign-in needs an Azure app registration (ask at start of slice 8). Steps: portal.azure.com > App registrations > New registration; name Mailroom; "Accounts in any organizational directory and personal Microsoft accounts"; redirect URI (Web) https://app.mailroom.studio/mailboxes/microsoft/callback; add API permissions (Microsoft Graph delegated: openid, email, offline_access; Office 365 Exchange Online delegated: IMAP.AccessAsUser.All, SMTP.Send); create a client secret. Then put MS_CLIENT_ID and MS_CLIENT_SECRET (and MS_TENANT=common) into the routine's environment settings on claude.ai, never into a mail. Publisher verification can follow before the beta. Default if no answer: keep the button switched off ("Not set up yet").
- Slice 6-9 merged (#8-#11). Slice 10 AI draft: built, with a strict "refuse when in doubt" rule (messages about passwords, codes, cards, keys never go to the AI); needs ANTHROPIC_API_KEY in the routine environment on claude.ai only when you want it live (not needed to build). The AI cleaner is pattern based and cannot be perfect; please keep it off for real customers until you are happy, or say "AI stays off for the beta".
- Slice 11 Your data merged (#13); slice 12 legal pages (drafts) built. Question: please have the four legal pages reviewed by your accountant/lawyer before the beta, and send me (by reply) the details to fill in: contact address, company name/country, server host, mail service, payment provider. Default: placeholders stay.
- Slice 13 admin merged (#15): set ADMIN_EMAILS to your address. Slice 14 ready to host built (health check, migrations, Docker/systemd files, encrypted 30-day backups with a restore test, tested on a real Postgres). To go live I need from you: (1) an EU server account (Hetzner or Infomaniak) and the server's address, (2) DNS: an A record for app.mailroom.studio to that address, (3) the SMTP details of a transactional mail service for the MAIL_* settings. Put secrets only in the routine environment on claude.ai or on the server, never by mail. Default: nothing goes live.
