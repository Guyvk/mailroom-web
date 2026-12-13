"""Sort one inbound message into a simple bucket. Rules, not a model.

Adapted from the single-user Mailroom: the owner-specific lists (music and
product domains, hand-kept threads, corrections) are gone. What is left is
generic and inspectable: the first rule that hits wins, and the reason is
shown so a wrong file can be traced.
"""

import re

BUCKETS = {
    "people": "People",
    "money": "Money & admin",
    "security": "Security alerts",
    "events": "Events & invitations",
    "newsletters": "Newsletters",
    "automated": "Automated",
}

# The six general piles shown on Today. "automated" mail goes in Other.
PILES = {
    "people": "People",
    "money": "Money",
    "security": "Security",
    "events": "Events",
    "newsletters": "Newsletters",
    "other": "Other",
}
_PILE_OF_BUCKET = {"automated": "other"}


def pile_for(bucket):
    return _PILE_OF_BUCKET.get(bucket, bucket if bucket in PILES else "other")


# Addresses that send but never receive.
NOREPLY_RE = re.compile(
    r"^(no-?reply|do-?not-?reply|noreply|donotreply|bounce|mailer-daemon|"
    r"postmaster|notifications?|alerts?|automated|auto-?confirm)@|"
    r"@(reply|bounces?|mailer|notifications?)\.", re.I)

# Role addresses: a desk, not a person. One mail to support@ is a ticket;
# two or more is a conversation.
ROLE_RE = re.compile(
    r"^(support|info|help|contact|hello|billing|sales|admin|office|"
    r"service|team|hi)@", re.I)
ROLE_MINIMUM = 2

# Keyword lists copied from the Mac app (mailroom/classify.py MONEY_RE,
# SECURITY_RE, EVENT_RE).
MONEY_RE = re.compile(
    r"payment|invoice|receipt|betaling|ontvangstbewijs|factuur|"
    r"unsuccessful|failed|overschrijving|belasting|\bbill\b|"
    r"segurança social|autoridade tribut|declaração|"
    r"subscription|billing|refund|fatura", re.I)
SECURITY_RE = re.compile(
    r"security alert|new login|login attempt|two-factor|2fa|"
    r"verification code|password reset|suspicious|action required|"
    r"unusual activity|inloggegevens|account.*(?:preserve|restrict)", re.I)
EVENT_RE = re.compile(
    r"registration|rsvp|invit|you're invited|ticket|line-?up|"
    r"festival|session #|gather|programma|weekend|tonight|"
    r"see you in|doors open|guestlist", re.I)


# Music and Product, copied from the Mac (mailroom/classify.py MUSIC_RE, MUSIC_DOMAINS, PRODUCT_DOMAINS). Only the generic
# ones: the owner's own labels, venues and bank are left out. They are used ONLY by the starter piles "Music industry"
# and "Product & service mail" that a NEW account gets (invariant 32), never by classify() above, so an existing
# account's sorting is untouched.
MUSIC_RE = re.compile(
    r"vinyl|bandcamp|release|album|\bEP\b|remix|label|"
    r"pitchfork|juno|dj\b|track|mastering|"
    r"spotify|soundcloud|beatport|playlist", re.I)
MUSIC_DOMAINS = {"lists.juno.co.uk", "pitchfork.com", "eml.condenast.com", "ghost.io"}
PRODUCT_DOMAINS = {
    "dropbox.com", "drop.cobrand.com", "otter.ai", "mail.anthropic.com", "framer.com", "mail.instagram.com",
    "fathom.video", "email.apple.com", "accounts.google.com", "google.com", "googlemail.com", "updates.otter.ai",
    "marketing.otter.ai", "email.openai.com", "id.apple.com", "shopify.com",
}
_NOT_YET_PILED = ("people", "newsletters", "automated")      # security, money and events outrank both (Mac order)


def is_music(bucket, from_addr, subject, preview):
    if bucket not in _NOT_YET_PILED:
        return False
    domain = (from_addr or "").lower().rpartition("@")[2]
    return domain in MUSIC_DOMAINS or bool(MUSIC_RE.search(f"{subject or ''} {preview or ''}"))


def is_product(bucket, from_addr, subject, preview):
    if bucket not in _NOT_YET_PILED or is_music(bucket, from_addr, subject, preview):
        return False
    return (from_addr or "").lower().rpartition("@")[2] in PRODUCT_DOMAINS


def is_noreply(address):
    return bool(address and NOREPLY_RE.search(address))


def is_correspondent(address, sent_count):
    """Have you written to this address, and is it a person to write to?"""
    if not address or is_noreply(address) or not sent_count:
        return False
    if ROLE_RE.search(address):
        return sent_count >= ROLE_MINIMUM
    return True


def classify(from_addr, subject, body_text, bulk):
    """Return (bucket_id, reason)."""
    text = f"{subject or ''} {(body_text or '')[:300]}"
    # Same order as the Mac app (mailroom/classify.py 300-317): security,
    # money and events are matched BEFORE list mail and no-reply senders, so
    # a no-reply account alert is Security and a "payment failed" list mail
    # is Money. Security before money: "action required" on a card is both.
    if SECURITY_RE.search(text):
        return "security", "looks like an account alert"
    if MONEY_RE.search(text):
        return "money", "mentions a payment, invoice or bill"
    if EVENT_RE.search(text):
        return "events", "looks like an invitation"
    if bulk:
        return "newsletters", "sender declares it as list mail"
    if is_noreply(from_addr):
        return "automated", "sent from a no-reply address"
    return "people", "no list or automated markers"
