# Editing mailroom.studio yourself

Go to **https://mailroom.studio/edit** and log in. No code, no Claude needed.

## First time
Claude gives you a one-time setup code. Open /edit, type the code, choose a password
(10 characters or more). The code stops working after that. Lost the password? Ask Claude for a new code.

## Changing the site
1. Click **Edit Home** (or one of the other pages) on the editor's start page.
2. Click any text and type. Select words for **B**old, *I*talic or **Link**.
3. Click a button or link to change where it goes. An empty address on a link inside text removes the link.
4. Press **Save** (or Cmd+S). It is live right away.

What you can change: headings, paragraphs, the FAQ questions and answers, button and link text, and
the footer links. On the start page: **Share picture** (the picture shown when someone shares the site).
Use a picture of 1200 x 630 pixels; other sizes are cropped to fit.

Made a mistake? **History** on the start page keeps the last 40 versions of every page. **Restore**
brings one back; the version you replace is kept too.

It works on your phone too.

## Good to know
- After 5 wrong passwords, logging in waits 15 minutes. You are logged out after 8 hours.
- The text Google shows (page title and description), the form fields, new pages and new sections are
  not editable here: ask Claude.
- The FAQ "rich results" data that search engines read keeps the original wording until Claude rebuilds the site.
- The password and History are kept outside the website, in the `private` folder next to `public_html`.

## For Claude on the Mac (never done from the cloud)
1. **Before every rebuild** run `docs/site/pull-edits.sh`. It downloads `private/edits/*.json` into
   `docs/site/live-edits/`; `python3 docs/site/build.py` applies them over its own text, so a rebuild
   never wipes Guy's edits. It skips, and warns (stderr) about, an edit whose part no longer exists or whose built text changed since Guy edited it (each edit remembers a fingerprint of the original part), so an edit never lands on the wrong element; those stay in the JSON to re-apply by hand.
   Commit `live-edits/` so the cloud builder's rebuilds keep them too.
2. Pull, build and upload in one go, with no pause: anything Guy saves between the pull and the upload is put back
   to the older text on the live page (it stays in `private/edits`, so pull again and re-upload), and a share
   picture he replaced in that window would be overwritten by the Mac copy of `og.png`. Pull again right after
   uploading and, if `live-edits/` changed, rebuild and upload once more.
   Upload the files in `docs/site/upload-list.txt` (this now includes `edit/`). Never upload `private/`,
   `edit/data/` or a `setup-code.php` left over from an earlier time.
3. First time only: make a setup code, write `edit/setup-code.php` containing
   `<?php return 'SHA256-HEX-OF-THE-CODE';` (the code itself goes to Guy, not into the repo), upload it,
   and tell Guy the code. The editor deletes the file once he has chosen a password.
4. Needs PHP with the GD extension on the host (Hestia has it). Pictures are redrawn on upload.
