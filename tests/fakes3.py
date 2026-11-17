"""A tiny S3-compatible server for tests: path-style PUT/GET/DELETE/list, and it really checks the
AWS Signature V4 and the payload hash of every request, so a wrong secret or a damaged upload fails."""
import hashlib
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlparse

from mailroom_web.offsite import sign

ACCESS, SECRET, BUCKET = "AKIATESTKEY", "test-secret-key-abcdef", "mailroom-backups"


class FakeS3:
    def __init__(self, page_size=1000, access=ACCESS, secret=SECRET):
        self.objects, self.page_size = {}, page_size
        self.requests, self.rejected = [], 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _auth(self, body):
                u = urlparse(self.path)
                auth = self.headers.get("Authorization", "")
                m = re.match(r"AWS4-HMAC-SHA256 Credential=([^/]+)/(\d{8})/([^/]+)/s3/aws4_request, "
                             r"SignedHeaders=([^,]+), Signature=([0-9a-f]+)$", auth)
                payload = self.headers.get("x-amz-content-sha256", "")
                if not m or m.group(1) != access or payload != hashlib.sha256(body).hexdigest():
                    return False
                hdrs = {n: self.headers.get(n, "") for n in m.group(4).split(";")}
                want = sign(self.command, unquote(u.path), dict(parse_qsl(u.query)), hdrs, payload,
                            access, secret, m.group(3), self.headers["x-amz-date"])
                return want == auth

            def _go(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                outer.requests.append((self.command, self.path))
                if not self._auth(body):
                    outer.rejected += 1
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                u = urlparse(self.path)
                parts = unquote(u.path).lstrip("/").split("/", 1)
                key = parts[1] if len(parts) > 1 else ""
                if self.command == "PUT":
                    outer.objects[key] = body
                    return self._reply(200, b"")
                if self.command == "DELETE":
                    outer.objects.pop(key, None)
                    return self._reply(204, b"")
                if key:
                    if key not in outer.objects:
                        return self._reply(404, b"")
                    return self._reply(200, outer.objects[key])
                q = dict(parse_qsl(u.query))
                keys = sorted(k for k in outer.objects if k.startswith(q.get("prefix", "")))
                start = int(q.get("continuation-token", 0))
                page = keys[start:start + outer.page_size]
                more = start + outer.page_size < len(keys)
                xml = ('<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                       f'<IsTruncated>{"true" if more else "false"}</IsTruncated>'
                       + (f"<NextContinuationToken>{start + outer.page_size}</NextContinuationToken>" if more else "")
                       + "".join(f"<Contents><Key>{k}</Key><Size>{len(outer.objects[k])}</Size></Contents>" for k in page)
                       + "</ListBucketResult>")
                self._reply(200, xml.encode())

            def _reply(self, code, data):
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_PUT = do_DELETE = _go

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def env(self, **over):
        env = {"OFFSITE_ENDPOINT": self.url, "OFFSITE_BUCKET": BUCKET, "OFFSITE_ACCESS_KEY": ACCESS,
               "OFFSITE_SECRET_KEY": SECRET, "OFFSITE_ALLOW_HTTP": "1"}
        env.update(over)
        return env

    def close(self):
        self.server.shutdown()
        self.server.server_close()
