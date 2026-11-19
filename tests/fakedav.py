"""A fake CardDAV server for tests: a function with the transport signature. Records every call."""

VCARDS = [
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Dana Dav\r\nEMAIL:dana@dav.example\r\nTEL:+31 6 1234 5678\r\nORG:Dav BV\r\nEND:VCARD",
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Eli Dav\r\nEMAIL:eli@dav.example\r\nEND:VCARD",
]


def _multi(*responses):
    return ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:carddav">'
            + "".join(responses) + "</d:multistatus>").encode()


class FakeDav:
    def __init__(self, cards=None, user="me", password="app-pass-123", xml_bomb=False):
        self.cards, self.user, self.password = cards or VCARDS, user, password
        self.calls, self.xml_bomb = [], xml_bomb

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if self.password == "":
            return 401, b""
        if self.xml_bomb:
            return 207, b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
        body = body.decode() if isinstance(body, bytes) else body
        if method == "PROPFIND" and "current-user-principal" in body:
            return 207, _multi('<d:response><d:href>/</d:href><d:propstat><d:prop><d:current-user-principal>'
                               '<d:href>/principals/me/</d:href></d:current-user-principal></d:prop>'
                               '</d:propstat></d:response>')
        if method == "PROPFIND" and "addressbook-home-set" in body:
            return 207, _multi('<d:response><d:href>/principals/me/</d:href><d:propstat><d:prop>'
                               '<c:addressbook-home-set><d:href>/books/</d:href></c:addressbook-home-set>'
                               '</d:prop></d:propstat></d:response>')
        if method == "PROPFIND":
            return 207, _multi('<d:response><d:href>/books/main/</d:href><d:propstat><d:prop><d:resourcetype>'
                               '<d:collection/><c:addressbook/></d:resourcetype></d:prop></d:propstat></d:response>'
                               '<d:response><d:href>/books/</d:href><d:propstat><d:prop><d:resourcetype>'
                               '<d:collection/></d:resourcetype></d:prop></d:propstat></d:response>')
        if method == "REPORT":
            return 207, _multi(*[f'<d:response><d:href>/books/main/{i}.vcf</d:href><d:propstat><d:prop>'
                                 f'<c:address-data>{v}</c:address-data></d:prop></d:propstat></d:response>'
                                 for i, v in enumerate(self.cards)])
        return 405, b""
