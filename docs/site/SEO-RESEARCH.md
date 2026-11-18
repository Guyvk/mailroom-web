# SEO research for mailroom.studio

As of 17 November 2026. Prepared by the site routine.

## Read this first: how far the research went

- **Pages were NOT opened.** `WebFetch` failed for every host I tried
  (getmailbird.com, blog.sanebox.com, blog.followup.cc, canarymail.io,
  mailsuite.com: "host outside the session's allowed network domains"). So
  everything below comes from **WebSearch result summaries**, not from reading
  the competitor pages themselves. Treat "what they do well" as a hypothesis from
  those summaries and check it by hand.
- No keyword-volume or difficulty numbers were available (no Search Console,
  no keyword tool). Intent and "who ranks" are judged from what the search
  engine returned for each query. Nothing here is a measured ranking.
- Vendor pages are promotional; prices are as quoted in third-party comparisons
  and may be out of date.

## The need, in the words people use

| Search phrase (tried) | Intent | What came back |
|---|---|---|
| email follow-up reminder tool / who haven't I replied to | Find a tool that flags threads awaiting a reply | SaneBox (SaneNoReplies), Mailsuite, Mailbutler, Mixmax, Titan, MailMaestro, Mail2Follow, "Followup Reminder", Zapier recipes |
| followup.cc | Navigational / "reminder by emailing an address" | FollowUp.cc own help pages, IFTTT applets, Mailbird guide |
| unified inbox multiple email accounts one view freelancers | Compare apps that merge inboxes | Mailbird (many guides), Canary Mail (freelancer use-case page), Taskip, Outplay, Apple Mail/Thunderbird/Gmail how-tos |
| email CRM for freelancers follow up tracker | Compare CRMs; many want something lighter | Mail2Follow, Prospectiz, Taskade, OnePageCRM, HubSpot free, Copper, Streak, Pipedrive, Mailbutler blog, spreadsheet templates |
| Superhuman / Spark / HEY / Fyxer follow-up | Alternatives and "best AI email assistant" lists | Geekflare, Toolradar, Superhuman's own comparison blog, Fyxer's blog |

Two different needs hide inside "follow-up":

1. **Chasing others**: "I sent it, they never answered" (Mailsuite, SaneNoReplies,
   Mixmax, Superhuman Auto Reminders, FollowUp.cc).
2. **Owing others**: "someone wrote to me and I have not replied". This is
   what Mailroom does today ("waiting on you"). It is less crowded in the
   results I saw; the competitors mostly sell (1).

**Honesty point for the copy:** Mailroom v1 covers (2). "Waiting for *their*
reply" is not in v1 (the build plan lists it after the beta). The site must not
promise it.

## Competitors and what they seem to do well

(From search summaries only; see the caveat above.)

- **SaneBox**: a dedicated blog post on follow-up. One folder collects sent
  messages that got no answer. Strong long-form "how to never forget a follow-up".
  Source: https://blog.sanebox.com/sanebox-email-follow-up (appeared in results; not opened).
- **Mailsuite**: a features page "follow-up reminders" with a concrete example
  (no reply in 72 hours -> reminder). Specific, number-led. Source:
  https://mailsuite.com/en/features/follow-up-reminders (not opened).
- **FollowUp.cc**: the idea fits in one sentence (put `2days@followup.cc` in
  Bcc), works from any mail client, 14-day trial. Help centre pages rank for its
  own name. Source: https://blog.followup.cc/help-with/using-reminders/ (not opened).
- **Mailbird / Canary Mail**: a long tail of guides: "how freelancers should
  manage email", "what is a unified inbox", "managing multiple email accounts".
  Canary has a use-case page "email app for freelancers with multiple clients".
  They win the *unified inbox* query by sheer page count. Sources:
  https://www.getmailbird.com/how-freelancers-should-manage-emails-efficiently/ ,
  https://canarymail.io/use-cases/email-app-for-freelancers-with-multiple-clients (not opened).
- **Superhuman / Fyxer / Spark / HEY**: appear in "best AI email assistant" and
  "alternatives" lists, mostly written by the vendors themselves. Quoted prices
  (third-party, unverified): Superhuman about $25-33 per user per month; Fyxer from
  $22.50 per month; HEY about $99 per year. Sources:
  https://blog.superhuman.com/fyxer-vs-superhuman/ ,
  https://postmake.io/alternatives/hey , https://geekflare.com/guides/best-ai-email-assistants/ (not opened).
  Sources disagree on whether Spark has a follow-up tool; do not make claims about it.
- **Streak / OnePageCRM / Copper / HubSpot**: own the "email CRM" query. Freelancers
  often find these heavy; a spreadsheet template also ranks. Sources:
  https://www.mailbutler.io/blog/email/how-crm-help-freelancers/ ,
  https://www.onepagecrm.com/crm-solution/freelancers (not opened).

Take-aways for Mailroom's pages:
- Be concrete (numbers, one example), like Mailsuite and FollowUp.cc.
- One page per question, with the question as the title, like Mailbird's guides.
- A fixed price once is a real differentiator against the monthly prices above.
  Do not name competitors' prices on the site; they are unverified and change.
- Do not write "vs Competitor" pages until someone has checked the competitor's
  current features by hand.

## Recommendation

**Main keyword theme (home page):** *email follow-up across several inboxes*:
"who do I owe a reply to". Title: "Mailroom: see who you owe a reply to, across all your mailboxes".
Phrases in headings and body: follow-up tracker, unanswered emails, who haven't I
replied to, multiple mailboxes, one list.

**Supporting pages (4), plain HTML, one question each:**

1. `/who-have-i-not-replied-to/`: "How to see who you haven't replied to".
   Intent: informational, high match with the product's real job.
2. `/email-follow-up-reminders/`: "Email follow-up reminders: bring a message back on the right day".
   Intent: tool-seeking; explains "Later" and the morning mail; honest that v1 is
   about replies you owe.
3. `/multiple-inboxes-one-view/`: "Several email accounts, one view". Intent:
   comparing unified inboxes; positions a follow-up desk as the thing beside
   your mail app, not another mail app.
4. `/email-for-freelancers/`: "Email follow-up for freelancers with 2 to 5 mailboxes".
   Intent: the first buyers; also catches "email CRM for freelancers" seekers
   who want something lighter, without claiming CRM features.

(Not built: comparison pages and an "alternatives" page, for the reason above.)

## Technical notes applied

Unique title and description per page, canonical, Open Graph and Twitter tags,
JSON-LD (SoftwareApplication with an EUR 50 Offer, Organization, FAQPage),
sitemap, robots, 404, clean URLs, no trackers, no web fonts (system font
stack) for speed.

## To do by hand (needs network access this routine did not have)

- Open the competitor pages above and check the "what they do well" notes.
- Look at Google Search Console after launch; the real queries will beat this guess.
- Check search volume for the four supporting-page titles in a keyword tool.
