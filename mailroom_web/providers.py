"""What Mailroom knows about the common mail providers, in plain words.

Nothing here touches the network or a mailbox: it is text, host names and
ports for the Connect screen, plus a translator from technical connection
errors to sentences a person can act on.
"""

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Provider:
    key: str
    name: str
    imap_host: str = ""
    imap_port: int = 993
    smtp_host: str = ""
    smtp_port: int = 587
    username_hint: str = "Your full email address"
    steps: tuple = ()
    uses_app_password: bool = True
    microsoft: bool = False
    links: tuple = ()          # (label, url) of the provider's own pages, shown as buttons
    # The two-step add screen (screen 1: get the code at the provider, screen 2: paste it). All plain text.
    screen_title: str = ""     # "Connect your Gmail"
    intro: str = ""            # one line above the drawing
    pic: tuple = ()            # (what you type, the button you press, an example code): drawn in HTML/CSS
    caption: str = ""          # one line under the drawing
    button: tuple = ()         # (label, url): the one main button on screen 1
    code_label: str = ""       # label of the field on screen 2
    placeholder: str = ""      # example shown in the empty field
    code_pattern: str = ""     # what a whole code looks like once spaces and hyphens are removed (a regex)
    code_len: int = 16
    trouble: tuple = ()        # (question, answer, ((label, url), ...)) under "no code shown?"
    grey: str = ""             # the one grey line on screen 2
    refused: str = ""          # shown when the provider says no to the code


# Google opens whichever account the browser used first, so a code could be made for the wrong mailbox. The account chooser
# always asks which one. No address is put in the link.
_GOOGLE = "https://accounts.google.com/AccountChooser?continue="
GOOGLE_CODES = _GOOGLE + "https://myaccount.google.com/apppasswords"
GOOGLE_TWO_STEP = _GOOGLE + "https://myaccount.google.com/signinoptions/twosv"

PROVIDERS = {p.key: p for p in [
    Provider(
        "gmail", "Gmail", "imap.gmail.com", 993, "smtp.gmail.com", 587,
        "Your full Gmail address",
        ("Turn on 2-Step Verification for your Google account (Google account, Security).",
         "Open myaccount.google.com/apppasswords with this same address, type Mailroom as the name and press Create.",
         "Google shows 16 letters. Copy them and paste them below as the password. "
         "Spaces do not matter."),
        screen_title="Connect your Gmail",
        intro="Google gives you a code of 16 letters, just for Mailroom. It takes a minute.",
        pic=("Mailroom", "Create", "abcd efgh ijkl mnop"),
        caption="Choose this same address at Google. Type Mailroom. Press Create. Copy the 16 letters.",
        button=("Get the code at Google", GOOGLE_CODES),
        code_label="The 16 letters from Google", placeholder="abcd efgh ijkl mnop", code_pattern="[a-z]{16}",
        trouble=("Google shows no code?",
                 "Then 2-Step Verification is off. Turn it on (Google asks for your phone), then get the code again.",
                 (("Turn on 2-Step Verification", GOOGLE_TWO_STEP),
                  ("Get the code at Google", GOOGLE_CODES))),
        grey="Mailroom reads your mail and sends only replies you confirm. Delete the code at Google to cut Mailroom off.",
        refused="Google did not accept that code. Copy all 16 letters and paste again. Your normal Google password does not work here.",
        links=(("Turn on 2-Step Verification", GOOGLE_TWO_STEP),
               ("Make a Google app password", GOOGLE_CODES),
               ("Google's help page", "https://support.google.com/accounts/answer/185833"))),
    Provider(
        "icloud", "iCloud Mail", "imap.mail.me.com", 993, "smtp.mail.me.com", 587,
        "Your iCloud address, like name@icloud.com",
        ("Go to account.apple.com and sign in.",
         "Open Sign-In and Security, then App-Specific Passwords.",
         "Press the plus button, type Mailroom as the name, and copy the password Apple "
         "shows. Paste it below."),
        screen_title="Connect your iCloud Mail",
        intro="Apple gives you a password just for Mailroom. It takes a minute.",
        pic=("Mailroom", "Create", "abcd-efgh-ijkl-mnop"),
        caption="Open Sign-In and Security, then App-Specific Passwords. Type Mailroom. Press Create. Copy the password.",
        button=("Open Apple's page", "https://account.apple.com"),
        code_label="The password from Apple", placeholder="abcd-efgh-ijkl-mnop", code_pattern="[a-z]{16}",
        trouble=("Apple shows no such page?",
                 "Then Two-Factor Authentication is off for your Apple Account. Turn it on, then make the password again.",
                 (("Open your Apple Account", "https://account.apple.com"),)),
        grey="Mailroom reads your mail and sends only replies you confirm. Delete the password at Apple to cut Mailroom off.",
        refused="Apple did not accept that password. Copy all of it, with the hyphens, and paste again. Your normal Apple password does not work here.",
        links=(("Open your Apple Account", "https://account.apple.com"),
               ("Apple's help page", "https://support.apple.com/en-us/102654"))),
    Provider(
        "yahoo", "Yahoo Mail", "imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465,
        "Your full Yahoo address",
        ("Go to your Yahoo account, Security.",
         "Choose Generate app password (or Manage app passwords), type Mailroom as the "
         "name and press Generate.",
         "Copy the password Yahoo shows and paste it below."),
        screen_title="Connect your Yahoo Mail",
        intro="Yahoo gives you a password just for Mailroom. It takes a minute.",
        pic=("Mailroom", "Generate", "abcd efgh ijkl mnop"),
        caption="Type Mailroom. Press Generate. Copy the password.",
        button=("Open Yahoo's page", "https://login.yahoo.com/myaccount/security/app-password"),
        code_label="The password from Yahoo", placeholder="abcd efgh ijkl mnop", code_pattern="[a-z0-9]{16}",
        trouble=("Yahoo shows no such page?",
                 "Then two-step sign-in may be off. Turn it on in your Yahoo account security, then make the password again.",
                 (("Open Yahoo account security", "https://login.yahoo.com/myaccount/security/"),)),
        grey="Mailroom reads your mail and sends only replies you confirm. Delete the password at Yahoo to cut Mailroom off.",
        refused="Yahoo did not accept that password. Copy all of it and paste again. Your normal Yahoo password does not work here.",
        links=(("Make a Yahoo app password", "https://login.yahoo.com/myaccount/security/app-password"),
               ("Yahoo's help page", "https://help.yahoo.com/kb/SLN15241.html"))),
    Provider(
        "fastmail", "Fastmail", "imap.fastmail.com", 993, "smtp.fastmail.com", 465,
        "Your full Fastmail address",
        ("In Fastmail open Settings, then Privacy & Security, then Integrations.",
         "Press New app password. Name it Mailroom and allow Mail (IMAP/POP/SMTP).",
         "Copy the password Fastmail shows and paste it below."),
        screen_title="Connect your Fastmail",
        intro="Fastmail gives you a password just for Mailroom. It takes a minute.",
        pic=("Mailroom", "Create", "abcd efgh ijkl mnop"),
        caption="Press New app password. Type Mailroom. Allow mail. Copy the password.",
        button=("Open Fastmail's page", "https://app.fastmail.com/settings/security"),
        code_label="The password from Fastmail", placeholder="abcd efgh ijkl mnop", code_pattern="[a-z0-9]{16}",
        trouble=("Fastmail shows no such page?",
                 "Open Settings, then Privacy & Security, then Integrations, and press New app password.",
                 (("Open Fastmail Privacy & Security", "https://app.fastmail.com/settings/security"),)),
        grey="Mailroom reads your mail and sends only replies you confirm. Delete the password at Fastmail to cut Mailroom off.",
        refused="Fastmail did not accept that password. Copy all of it and paste again. Your normal Fastmail password does not work here.",
        links=(("Open Fastmail Privacy & Security", "https://app.fastmail.com/settings/security"),
               ("Fastmail's help page", "https://www.fastmail.help/hc/en-us/articles/360058752854"))),
    Provider(
        "other", "Your own domain or another provider", "", 993, "", 587,
        "Usually your full email address",
        ("Look in your provider's help pages for the server settings (they often call them IMAP and SMTP). They list the incoming "
         "server name and port (the port is usually 993).",
         "If your provider offers app passwords, make one called Mailroom and use it "
         "below. Otherwise use your mailbox password.",
         "The outgoing server is only needed to send replies from Mailroom. You can "
         "leave it empty and add it later."),
        uses_app_password=False),
    Provider("microsoft", "Outlook, Hotmail or Microsoft 365", uses_app_password=False,
             microsoft=True),
]}

_DOMAINS = {
    "gmail": {"gmail.com", "googlemail.com"},
    "icloud": {"icloud.com", "me.com", "mac.com"},
    "fastmail": {"fastmail.com", "fastmail.fm"},
}
_MS_RE = re.compile(r"^(outlook|hotmail|live|msn)\.[a-z.]+$")
_YAHOO_RE = re.compile(r"^(yahoo|ymail|rocketmail)\.[a-z.]+$")
MICROSOFT_HOSTS = ("outlook.office365.com", "outlook.office.com", "office365.com",
                   "outlook.com", "hotmail.com", "live.com")


def detect(email: str) -> str:
    """The provider key for an email address ("other" when unsure)."""
    domain = (email or "").rsplit("@", 1)[-1].strip().lower()
    for key, domains in _DOMAINS.items():
        if domain in domains:
            return key
    if _YAHOO_RE.match(domain):
        return "yahoo"
    if _MS_RE.match(domain):
        return "microsoft"
    return "other"


_SPACELESS_HOSTS = {"imap.gmail.com": "gmail", "imap.mail.me.com": "icloud", "imap.mail.yahoo.com": "yahoo",
                    "imap.fastmail.com": "fastmail"}


def clean_app_password(password: str, imap_host: str = "", username: str = "") -> str:
    """Gmail, iCloud, Yahoo and Fastmail app passwords never hold a space, but Google shows its 16 letters in four
    groups of four, so a pasted one carries spaces: take every space out before testing and saving. Any other
    provider's password is left exactly as typed (a space can be part of it)."""
    host = (imap_host or "").strip().lower().rstrip(".")
    if host in _SPACELESS_HOSTS:
        return re.sub(r"\s+", "", password or "")
    return password


def is_microsoft_host(host: str) -> bool:
    host = (host or "").strip().lower().rstrip(".")
    return any(host == h or host.endswith("." + h) for h in MICROSOFT_HOSTS)


APP_PASSWORD_NOTE = (
    "An app password opens your whole mailbox, the same as your normal password "
    "would. Mailroom uses it to read your mail and changes nothing in it. Only when "
    "you write a reply and press Send does it send that one message and file a copy "
    "in your Sent folder. The password is stored encrypted, and you can delete it "
    "at your provider at any time to cut Mailroom off.")


def key_for_host(host: str) -> str:
    """The provider key a server name belongs to ("other" when it is none of the presets)."""
    host = (host or "").strip().lower().rstrip(".")
    for p in PROVIDERS.values():
        if host and host in (p.imap_host, p.smtp_host):
            return p.key
    return "other"


def _login_refused(host: str, adding: bool = False) -> str:
    """What to do when the server said no to the login, for the provider this server belongs to. `adding` is the
    two-step Add a mailbox screen, which talks about the code the person just pasted."""
    lead = "The server did not accept that username and password. "
    key = key_for_host(host)
    if adding and key in ("gmail", "icloud", "yahoo", "fastmail"):
        return PROVIDERS[key].refused
    if key == "gmail":
        return (lead + "Gmail needs an app password (the 16 letters Google shows you), not your everyday "
                "Google password. With a work or school Google account your administrator may have "
                "switched app passwords off: ask them, or connect another mailbox.")
    if key in ("icloud", "yahoo", "fastmail"):
        return (lead + f"{PROVIDERS[key].name} needs an app password, not your everyday password. "
                "Make a new one and paste it here.")
    if not (host or "").strip():
        return (lead + "Use your full email address as the username. Gmail, iCloud, Yahoo and Fastmail need "
                "an app password, not your everyday password.")
    return (lead + "Use your full email address as the username and check the password. If your provider "
            "offers app passwords, use one of those.")


REENTER = " Open Mailboxes and enter the password again."


def plain_sync_error(raw: str, host: str = "") -> str:
    """b3: what the person sees for a mailbox the worker could not read (Digest, Settings > Warnings, the mails).
    Same plain wording as the mailbox form (`plain_error`), never the server's own words, with a next step.
    Pure text: no logging, nothing from `raw` is repeated except through `plain_error`'s own patterns."""
    text = (raw or "").strip()
    if not text:
        return ""
    if "Could not reach Microsoft" in text:
        return "Mailroom could not reach Microsoft just now. It will try again."
    if "Could not reach Google" in text:
        return "Mailroom could not reach Google just now. It will try again."
    if "Sign in with Google again" in text:
        return "Google asks you to sign in again. Open Mailboxes and press Sign in with Google."
    if "Sign in with Google is switched off" in text:
        return "Sign in with Google is switched off just now, so Mailroom cannot read this mailbox."
    if "Sign in with Microsoft again" in text or (is_microsoft_host(host) and "the login" in text):
        return "Microsoft asks you to sign in again. Open Mailboxes and press Sign in with Microsoft again."
    if "saved password cannot be read" in text or "rejected the login" in text or "refused the login" in text:
        base = ("The saved password cannot be read." if "saved password" in text
                else plain_error(text, host).rstrip())
        return base + REENTER
    if text.startswith("Unexpected problem"):
        return ("Mailroom could not read this mailbox just now. It will try again. "
                "If it keeps failing, open Mailboxes and check the details.")
    out = plain_error(text, host)
    if out.startswith("That did not work"):
        return "Mailroom could not read this mailbox. Open Mailboxes and check the details, or try again later."
    return out + " Open Mailboxes to fix it."


def plain_error(raw: str, host: str = "", adding: bool = False) -> str:
    """Turn a technical test-connection message into a sentence to act on.
    Never echoes server text (it can contain names or addresses). `host` is the incoming server the
    user typed (or the preset): it only picks the advice for a refused login."""
    text = (raw or "").strip()
    outgoing = text.startswith("Incoming mail works, but")
    if outgoing:
        return ("Incoming mail works, but the outgoing (sending) server did not accept "
                "the login or could not be reached. You can leave the outgoing server "
                "empty and add it later. Without it you can read mail here but not send "
                "replies.")
    text = re.sub(r"^Incoming mail:\s*", "", text)
    m = re.search(r"cannot find a server called (\S+)", text)
    if m:
        return f"We cannot find a server called {m.group(1)}. Check how it is spelled."
    if "private network" in text:
        return "That server address points inside a private network, which is not allowed."
    if "rejected the login" in text or "refused the login" in text:
        return _login_refused(host, adding)
    m = re.search(r"could not connect to (\S+?):(\d+)", text)
    if m and key_for_host(host) != "other":
        return (f"Mailroom could not reach {PROVIDERS[key_for_host(host)].name} just now. "
                "Check your internet and try again in a minute.")
    if m:
        return (f"Mailroom could not reach {m.group(1)} on port {m.group(2)}. Check the "
                "server name and the port (993 is usual for incoming mail).")
    return "That did not work. Check the details and try again."
