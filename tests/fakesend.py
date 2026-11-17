"""A fake transport with the same two methods as sender.RealTransport."""
from mailroom_web.sender import SendRefused, SendUncertain


class FakeTransport:
    def __init__(self):
        self.sent = []            # (params, message, recipients)
        self.copies = []          # (params, raw)
        self.send_error = None    # exception instance to raise
        self.file_error = None

    def send(self, params, message, recipients):
        if self.send_error:
            raise self.send_error
        self.sent.append((params, message, list(recipients)))

    def file_copy(self, params, raw):
        if self.file_error:
            raise self.file_error
        self.copies.append((params, raw))
        return "Sent"
