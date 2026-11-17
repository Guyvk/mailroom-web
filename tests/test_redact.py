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
    from mailroom_web.ai import AiError, build_request
    subj, _, counts = build_request("Invoice for card 4111 1111 1111 1111", "hi")
    assert "4111" not in subj and counts
    with pytest.raises(AiError):                    # mentions a password: refused outright
        build_request("Your code 482913 and password: Hunter2", "hi")


def test_very_long_input_is_bounded():
    out, _ = redact("x " * 500_000)
    assert len(out) <= 200_000


# --- second review: nothing private may reach the AI, whatever the wording ---------
import time

from mailroom_web.ai import AiError, build_request

# (text, secret that must never appear in what is sent)
NEVER_SENT = [
    ("Hello,\r\n\r\nYour temporary password:\r\nXk9#mP2$vL\r\n\r\nYour verification code\r\n483920\r\n\r\nBye\r\n", "Xk9#mP2$vL"),
    ("Password:\r\nXk9#mP2$vL\r\n", "Xk9#mP2$vL"),
    ("Code\r\n483920", "483920"),
    ("Enter this code to sign in:\n\n483920\n\nIt expires in 10 minutes", "483920"),
    ("Your verification code is\n483920", "483920"),
    ("Use the code below to sign in.\n\n483920", "483920"),
    ("<p>Your verification code is</p><h1>483920</h1>", "483920"),
    ("483920 is je verificatiecode", "483920"),
    ("483920 ist Ihr Bestätigungscode", "483920"),
    ("483920 es tu código de verificación", "483920"),
    ("483920 é o seu código de verificação", "483920"),
    ("483920 est votre code de vérification", "483920"),
    ("Your OTP for transaction of INR 5,000 is 483920. Do not share.", "483920"),
    ("Tu código: 483920", "483920"),
    ("Código: 483920", "483920"),
    ("Su código es 483920", "483920"),
    ("Seu código é 483920", "483920"),
    ("Your code is ABCD-EFGH", "ABCD-EFGH"),
    ("Confirmation code: XKCDQ", "XKCDQ"),
    ("Your login code for Slack is JQK-R7M", "JQK-R7M"),
    ("License key: ABCDE-FGHIJ-KLMNO-PQRST", "ABCDE-FGHIJ-KLMNO-PQRST"),
    ("wachtwoord Welkom123", "Welkom123"),
    ("password Welkom123", "Welkom123"),
    ("Passwort Welkom123", "Welkom123"),
    ("contraseña Verano2024", "Verano2024"),
    ("senha Verao2024", "Verao2024"),
    ("mot de passe Ete2024x", "Ete2024x"),
    ("You can log in with username jan and password Zomer2024!", "Zomer2024!"),
    ("Inloggen kan met gebruikersnaam jan en wachtwoord Zomer2024!", "Zomer2024!"),
    ("Zugangsdaten: Benutzername max, Passwort Sommer2024!", "Sommer2024!"),
    ("I changed the password to Xk9#mP2$vL yesterday", "Xk9#mP2$vL"),
    ("password \"Xk9#mP2$vL\"", "Xk9#mP2$vL"),
    ("pass: hunter2", "hunter2"),
    ("PW hunter2", "hunter2"),
    ("p/w: hunter2", "hunter2"),
    ("Credentials are jan / hunter2", "hunter2"),
    ("Pass\u200bword: Xk9#mP2$vL", "Xk9#mP2$vL"),
    ("Het wachtwoord is nu Welkom123", "Welkom123"),
    ("The password is now Welkom123", "Welkom123"),
    ("Das Passwort ist jetzt Welkom123", "Welkom123"),
    ("Le mot de passe est maintenant Ete2024x", "Ete2024x"),
    ("The password you chose (Xk9#mP2$vL) is weak", "Xk9#mP2$vL"),
    ("Password: red and blue 99", "blue 99"),
    ("Password: Mijn Hond Rex 12", "Rex 12"),
    ("Su clave es Verano2024!", "Verano2024!"),
    ("Sua palavra-passe: Verao2024!", "Verao2024!"),
    ("A sua senha é Verao2024!", "Verao2024!"),
    ("Das Passwort für das WLAN heißt Sommer2024!", "Sommer2024!"),
    ("Recovery codes:\n1234-5678\n8765-4321\nabcd-efgh", "8765-4321"),
    ("Your backup codes are below.\n\n1. 1234 5678\n2. 8765 4321", "8765 4321"),
    ("Seed phrase: witch collapse practice feed shame open despair creek road again ice least", "witch collapse"),
    ("My recovery phrase is witch collapse practice feed shame open despair", "witch collapse"),
    ("Kontonummer 1234567890, BLZ 37040044", "1234567890"),
    ("Konto: 1234567890 BLZ: 37040044", "37040044"),
    ("Acct # 000123456789", "000123456789"),
    ("numéro de compte 12345678901", "12345678901"),
    ("cuenta 12345678901", "12345678901"),
    ("Número de cuenta: 2100 0418 45 0200051332", "0200051332"),
    ("NIB 000201231234567890154", "000201231234567890154"),
    ("Personalausweisnummer L01X00T47", "L01X00T47"),
    ("Sozialversicherungsnummer 12 345678 A 123", "345678"),
    ("numéro de sécurité sociale 1 85 05 78 006 084 36", "006 084"),
    ("número de pasaporte XDA123456", "XDA123456"),
    ("numéro de passeport 12AB34567", "12AB34567"),
    ("driver's license D1234567", "D1234567"),
    ("My social is 078-05-1120", "078-05-1120"),
    ("aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI"),
    ("here it is wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI"),
    ("glpat-AbCdEfGhIjKlMnOpQrSt", "AbCdEfGhIjKlMnOpQrSt"),
    ("SG.abcdEFGHijklMNOP.qrstUVWXyz0123456789abcd", "abcdEFGHijklMNOP"),
    ("the token is abc123def456", "abc123def456"),
    ("api key abc123def456", "abc123def456"),
    ("postgres://app:s3cretpw@db.example.com:5432/prod", "s3cretpw"),
    ("mongodb+srv://app:s3cretpw@cluster0.example.net/db", "s3cretpw"),
    ("ftp://user:hunter2@files.example.com/x", "hunter2"),
    ("https://example.com/reset?t=abc12", "abc12"),
    ("https://example.com/reset/ab12cd34", "ab12cd34"),
    ("https://example.com/invite/abcdefghijkl", "abcdefghijkl"),
    ("https://example.com/s/abcdefghijklmnop", "abcdefghijklmnop"),
    ("https://www.dropbox.com/s/abcdefghijklmno/file.pdf?dl=0", "abcdefghijklmno"),
    ("https://1drv.ms/u/s!AbCdEfGh", "AbCdEfGh"),
    ("Unsubscribe <https://list.example.com/u/abcdefghijkl>", "abcdefghijkl"),
    ("https://zoom.us/j/1234567890?pwd=abc", "1234567890"),
    ("cvv: 123, exp 04/27", "123"),
]


@pytest.mark.parametrize("text,secret", NEVER_SENT)
def test_private_content_never_reaches_the_ai(text, secret):
    try:
        subj, clean, _ = build_request("Re: hello", text)
    except AiError:
        return                              # refused outright: also fine, nothing is sent
    assert secret not in clean and secret not in subj, clean


QUOTED_THREADS = [
    "Thanks, will do.\n\nLe lun. 3 nov. 2026 à 10:00, Jean <jean@example.com> a écrit :\n\nTHE-OLD-SECRET plan",
    "Thanks.\n\nEl lun, 3 nov 2026 a las 10:00, Juan (<j@example.com>) escribió:\nTHE-OLD-SECRET plan",
    "Thanks.\n\nEm seg., 3 de nov. de 2026 às 10:00, João <j@example.com> escreveu:\nTHE-OLD-SECRET plan",
    "Thanks.\n\nVan: Jan <jan@example.com>\nVerzonden: maandag\nAan: mij\nOnderwerp: x\n\nTHE-OLD-SECRET plan",
    "Thanks.\n\n________________________________\nVon: Max <max@example.com>\nGesendet: Montag\n\nTHE-OLD-SECRET plan",
    "Thanks.\n\nOn Mon, 3 Nov 2026 at 10:00, Jan Jansen <jan@example.com>\nwrote:\n\nTHE-OLD-SECRET plan",
    "Thanks.\r\n\r\nOn Mon, 3 Nov 2026, Sam wrote:\r\n> THE-OLD-SECRET plan\r\n",
    "Thanks.\n\n-----Original Message-----\nFrom: A\nTHE-OLD-SECRET plan",
]


@pytest.mark.parametrize("text", QUOTED_THREADS)
def test_earlier_messages_in_the_thread_are_left_out_in_any_language(text):
    _, clean, _ = build_request("Re: plan", text)
    assert "THE-OLD-SECRET" not in clean and clean.startswith("Thanks")


def test_a_line_starting_with_from_in_ordinary_prose_is_not_a_quote_marker():
    _, clean, _ = build_request("quotes", "Hi,\nI got two quotes.\nFrom: 1 December we can start\nPrice is 500.\n")
    assert "Price is 500" in clean


@pytest.mark.parametrize("text", [
    "a." * 100_000, "a.b" * 66_666, "1-" * 100_000, "1." * 100_000, "\n" * 200_000,
    "password " * 22_000, "code " * 40_000, "-----BEGIN PRIVATE KEY-----" * 7_000,
    "http://" * 28_000, "a@" * 100_000, " " * 200_000, "x" * 200_000, "9" * 200_000, "9 " * 100_000,
    "On " * 60_000, "From: " * 30_000, "> " * 100_000, "_" * 200_000, "pin " * 50_000,
])
def test_adversarial_input_is_processed_quickly(text):
    start = time.monotonic()
    try:
        build_request("s", text)
    except AiError:
        pass
    redact(text)
    assert time.monotonic() - start < 3.0


@pytest.mark.parametrize("text", [
    "Please send the quarterly report by Friday 21 November.",
    "Meeting in room 4B at 14:30, postcode 1234 AB Amsterdam.",
    "See https://example.com/about and https://example.com/pricing for details.",
    "Invoice 2026-0417 totals EUR 1,250.00; call me on 06 1234 5678.",
    "The code review is planned for 2026, and Verification of the 2025 accounts is done.",
    "The discount code is SAVE20 until 30 November. Zip code 90210, the area code is 020.",
    "The pin on the map is wrong.",
])
def test_ordinary_mail_still_gets_through_unchanged(text):
    _, clean, counts = build_request("hello", text)
    assert clean == text.strip() and counts == {}, (clean, counts)
