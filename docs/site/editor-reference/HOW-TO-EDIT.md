# Editing guyvankoolwijk.nl

## Putting the site online (once)

Upload everything in this folder to `public_html` of guyvankoolwijk.nl, except:

- `HOW-TO-EDIT.md` (this file)
- the folder `edit/tools` (only needed on this Mac)

Then open https://guyvankoolwijk.nl/edit right away, type the setup code from
`~/guyvankoolwijk-site-SETUP-CODE.txt` and choose your password (10+ characters).
The setup code stops working after that. Delete the code file afterwards.

## Changing the site

1. Go to https://guyvankoolwijk.nl/edit and log in.
2. Click **Edit Home**, **Edit About**, **Edit Music** or **Edit PressRounds**.
3. Change things on the page itself:
   - **Text:** click it and type. Select words for Bold, Italic, Mark (green highlight) or Link.
   - **A link or button:** click it to change where it goes. An empty address removes the link.
   - **Photos:** hover and click **Replace photo**. Big photos are made web-sized for you.
     **Description** is the text for screen readers and search engines.
   - **Lists** (projects, tags, brands, venues, services, links): hover an item for
     ↑ ↓ to move it, **Copy** to add a new one below (then type over it), **Remove** to delete it.
   - **SoundCloud players:** **Change track** and paste the link from SoundCloud.
4. Press **Save** (or Cmd+S). It is live right away.

Made a mistake? On the editor's start page, **History** keeps the last 40 saved versions.
**Restore** brings one back; the version you replace is kept too.

## Good to know

- **PressRounds** (guyvankoolwijk.nl/pressrounds) is edited like the other pages: headlines, texts,
  buttons, menu and footer links, the top announcement bar, the lists (ticks, rules, numbers,
  "what it is not", the three steps, integrations, stamps), and the loose texts in the drawn app
  screens (bubbles, panel texts). Fixed: the six loop tab names and the tables and side menu inside
  the app screens. The tabs stop moving on their own while you edit: click a tab to edit its panel. The file is `pressrounds.html`; `/pressrounds/` shows it via `.htaccess`.

- Page titles and the text Google shows are not editable here yet. Ask Claude.
- New pages or new sections: ask Claude. The editor changes what is there.
- The password and the history live outside the website, in Hestia's `private` folder.
- After 5 wrong passwords, logging in is blocked for 15 minutes.
