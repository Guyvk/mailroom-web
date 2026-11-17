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

MONEY_RE = re.compile(
    r"payment|invoice|receipt|factuur|rechnung|betaling|zahlung|"
    r"\bbill\b|billing|subscription|refund|overdue|tax\b", re.I)
SECURITY_RE = re.compile(
    r"security alert|new login|login attempt|two-factor|2fa|"
    r"verification code|password reset|suspicious|unusual activity|"
    r"sign-?in (?:attempt|from)", re.I)
EVENT_RE = re.compile(
    r"registration|rsvp|you're invited|invitation|\bticket|webinar|"
    r"doors open|guestlist|calendar invite|meeting at", re.I)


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
    if bulk:
        return "newsletters", "sender declares it as list mail"
    if is_noreply(from_addr):
        return "automated", "sent from a no-reply address"
    if SECURITY_RE.search(text):
        return "security", "looks like an account alert"
    if MONEY_RE.search(text):
        return "money", "mentions a payment, invoice or bill"
    if EVENT_RE.search(text):
        return "events", "looks like an invitation"
    return "people", "no list or automated markers"
