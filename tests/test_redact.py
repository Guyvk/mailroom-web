import pytest

from mailroom_web.redact import describe, redact

SECRETS = [
    ("Your password: Hunter2!x", "Hunter2!x", "password"),
    ("my wachtwoord is Zonnebloem99", "Zonnebloem99", "password"),
    ('pwd = "correct horse battery"', "correct horse battery", "password"),
    ("PIN 4821 for the card", "4821", "code"),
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
    assert counts.get("password") and counts.get("card") == 1
    assert "abc12345" not in out and "4111111111111111" not in out and "112233" not in out
    out2, counts2 = redact("Card 4111111111111111. Your code is 112233. Also password: abc12345")
    assert counts2 == {"card": 1, "code": 1, "password": 1} and out2.count("[removed:") == 3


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


# --- found by review: more realistic layouts and wordings ----------------------

LEAKS = [
    ("The password for the wifi is Zomer2024!", "Zomer2024!"),
    ("Your temporary password has been set to Xy7$kLm2", "Xy7$kLm2"),
    ("Passwort lautet Sommer2024", "Sommer2024"),
    ("Subject: Password reset: Hunter2", "Hunter2"),
    ("Your PIN code is 4821", "4821"),
    ("password: Secret 99 extra words", "extra words"),
    ("Password:\nHunter2!x", "Hunter2!x"),
    ("Your new password\n\nHunter2!x", "Hunter2!x"),
    ("Your code:\n482913", "482913"),
    ("Your one-time passcode\n\n   482913", "482913"),
    ("passwords: Xy7$kLm2", "Xy7$kLm2"),
    ("pw: Secret99", "Secret99"),
    ("passwd: Secret99", "Secret99"),
    ("Kennwort: Secret99", "Secret99"),
    ("mdp: Secret99", "Secret99"),
    ("pincode: 4821", "4821"),
    ("Je pincode is 4821", "4821"),
    ("Use Xy7$kLm2 as your password", "Xy7$kLm2"),
    ("Login: jan / Welkom01!", "Welkom01!"),
    ("Password: ab", "ab"),
    ("password: [Secret99]", "Secret99"),
    ("Uw verificatiecode is 482913", "482913"),
    ("Use 482913 to sign in", "482913"),
    ("Enter 482913 to verify your account", "482913"),
    ("2FA: 482913", "482913"),
    ("Your code is AB12CD", "AB12CD"),
    ("Backup code abcd-efgh-ijkl", "abcd-efgh-ijkl"),
    ("Verification code: 123456789", "123456789"),
    ("Login code 12345678901", "12345678901"),
    ("Recovery codes: 1234 5678, 2345 6789", "2345 6789"),
    ("CVV: 123", "123"),
    ("cvc 987", "987"),
    ("Je code: 4829-1356", "1356"),
    ("Code: G-482913", "482913"),
    ("https://example.com/reset/abc123def456", "abc123def456"),
    ("https://example.com/r/AbCdEf123456", "AbCdEf123456"),
    ("https://example.com/login#token=abc123456", "abc123456"),
    ("https://example.com/confirm?confirmation_token=abcdef123", "abcdef123"),
    ("https://example.com/x?resetToken=abc123456", "abc123456"),
    ("https://example.com/verify?t=abc123def", "abc123def"),
    ("http://example.com/invite?c=9d8f7a6b5c", "9d8f7a6b5c"),
    ("https://user:hunter2@example.com/path", "hunter2"),
    ("www.example.com/reset?token=abc123456", "abc123456"),
    ("example.com/reset?token=abc123456", "abc123456"),
    ("https://example.com/unsub?e=jan@example.com", "jan@example.com"),
    ("aws secret wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI"),
    ("api key: abcdefghijklmnopqrstuvwx", "abcdefghijklmnopqrstuvwx"),
    ("API key: 9f8e7d6c5b4a3f2e1d0c", "9f8e7d6c5b4a3f2e1d0c"),
    ("token: abcdefghijklmnop", "abcdefghijklmnop"),
    ("secret: s3cr3tvalue", "s3cr3tvalue"),
    ("client_secret=abc123def456", "abc123def456"),
    ("Authorization: Bearer abc.def.ghi", "abc.def.ghi"),
    ("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\nBKcwggSjAgEAAoIBAQC7\n-----END PRIVATE KEY-----",
     "BKcwggSjAgEAAoIBAQC7"),
    ("NL91-ABNA-0417-1643-00", "0417-1643"),
    ("card 4111.1111.1111.1111", "4111.1111"),
    ("Card 4111 1111 1111 1111", "4111"),
    ("IBAN: NL91ABNA0417164301", "0417164301"),
    ("card 4111 1111 1111 1112", "1111 1112"),
    ("account 12345678 sort code 12-34-56", "12345678"),
    ("DNI 12345678Z", "12345678Z"),
    ("Rijksregisternummer 85.07.30-033.28", "85.07.30"),
]


@pytest.mark.parametrize("text,secret", LEAKS)
def test_realistic_secrets_do_not_survive(text, secret):
    out, counts = redact(text)
    assert secret not in out, out
    assert counts, "something must be reported as removed"


def test_the_secret_is_removed_not_the_word_next_to_it():
    out, _ = redact("The password for the wifi is Zomer2024!")
    assert "Zomer2024!" not in out and "wifi" in out


@pytest.mark.parametrize("text", [
    "Please send the quarterly report by Friday 21 November.",
    "Meeting in room 4B at 14:30, postcode 1234 AB Amsterdam.",
    "See https://example.com/about and https://example.com/pricing for details.",
    "Invoice 2026-0417 totals EUR 1,250.00; call me on 06 1234 5678.",
    "I forgot to review the code in the repo; the pull request is #482.",
])
def test_ordinary_mail_is_untouched(text):
    out, counts = redact(text)
    assert out == text and counts == {}, (out, counts)


def test_secret_straddling_the_length_limit_is_still_removed():
    from mailroom_web.ai import build_request
    body = "A" * 5990 + " card 4111 1111 1111 1111 end"
    _, text, counts = build_request("s", body)
    assert "4111" not in text and counts.get("card") == 1
    assert len(text) <= 6000


def test_secrets_in_the_subject_are_removed_too():
    from mailroom_web.ai import build_request
    subj, _, counts = build_request("Your code 482913 and password: Hunter2", "hi")
    assert "482913" not in subj and "Hunter2" not in subj and counts


def test_very_long_input_is_bounded():
    out, _ = redact("x " * 500_000)
    assert len(out) <= 200_000
