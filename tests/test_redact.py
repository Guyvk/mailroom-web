import pytest

from mailroom_web.redact import describe, redact

SECRETS = [
    ("Your password: Hunter2!x", "Hunter2!x", "password"),
    ("my wachtwoord is Zonnebloem99", "Zonnebloem99", "password"),
    ('pwd = "correct horse battery"', "correct horse battery", "password"),
    ("PIN 4821 for the card", "4821", "password"),
    ("Your verification code is 482913", "482913", "code"),
    ("Security code: 123-456 expires soon", "123-456", "code"),
    ("482913 is your code for Acme", "482913", "code"),
    ("Pay to NL91 ABNA 0417 1643 00 please", "ABNA 0417 1643 00", "iban"),
    ("IBAN: GB82WEST12345698765432", "WEST12345698765432", "iban"),
    ("Card 4111 1111 1111 1111 exp 12/29", "4111 1111 1111 1111", "card"),
    ("card 5500-0000-0000-0004", "5500-0000-0000-0004", "card"),
    ("BSN: 123456782 graag", "123456782", "id"),
    ("SSN 078-05-1120", "078-05-1120", "id"),
    ("key sk-ant-api03-abcdefghijklmnop1234", "sk-ant-api03-abcdefghijklmnop1234", "key"),
    ("Authorization: Bearer abcdEFGH1234.ijkl-5678", "abcdEFGH1234.ijkl-5678", "key"),
    ("token ghp_abcdefghijklmnopqrstuvwxyz0123", "ghp_abcdefghijklmnopqrstuvwxyz0123", "key"),
    ("see a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7", "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7", "key"),
    ("Reset: https://x.example/reset?token=abc123&u=1", "abc123", "link"),
    ("open https://x.example/m/AbCdEfGhIjKlMnOpQrStUvWx12/ now", "AbCdEfGhIjKlMnOpQrStUvWx12", "link"),
]


@pytest.mark.parametrize("text,secret,kind", SECRETS)
def test_secrets_are_removed_and_counted(text, secret, kind):
    out, counts = redact(text)
    assert secret not in out, out
    assert counts.get(kind, 0) >= 1, (counts, out)


def test_ordinary_text_is_left_alone():
    text = ("Hi Sam, can we meet on 12 March at 14:30? The invoice 2026-0417 for EUR 1,250.00 "
            "is attached. Call me on 06 1234 5678 or see https://example.com/about. Thanks!")
    out, counts = redact(text)
    assert out == text and counts == {}


def test_invalid_numbers_are_not_mistaken_for_cards_or_ibans():
    out, counts = redact("order 1234 5678 9012 3456 and NL00 ABNA 0000 0000 00")
    assert counts == {} and "1234 5678 9012 3456" in out


def test_multiple_and_mixed_secrets():
    out, counts = redact("password: abc12345 and card 4111111111111111, code 112233 ok")
    assert counts == {"password": 1, "card": 1, "code": 1}
    assert "abc12345" not in out and "4111111111111111" not in out and "112233" not in out
    assert out.count("[removed:") == 3


def test_redaction_is_idempotent_and_handles_empty():
    once, _ = redact("password: abc12345")
    twice, counts = redact(once)
    assert twice == once and counts == {}
    assert redact("") == ("", {}) and redact(None) == ("", {})


def test_describe_in_plain_words():
    assert describe({}) == ""
    assert describe({"card": 1}) == "1 card number"
    assert describe({"password": 2, "card": 1}) == "2 passwords and 1 card number"
    assert describe({"password": 1, "code": 2, "iban": 1}) == "1 password, 2 codes and 1 bank account number"
