"""Off-server copies of the encrypted backups, on S3-compatible EU object storage.

Off until all of OFFSITE_ENDPOINT, OFFSITE_BUCKET, OFFSITE_ACCESS_KEY and OFFSITE_SECRET_KEY are
set (OFFSITE_REGION defaults to "eu-central-1", OFFSITE_PREFIX to "mailroom/"). Only files that
are already encrypted by backup.py (AES-256-GCM, key from BACKUP_PASSPHRASE) ever leave the
server: the storage provider sees opaque bytes. The same 30-day rotation applies there, so the
promise "deleted data is gone from backups after 30 days" holds for this copy too.

A small AWS Signature V4 client over urllib (path-style addressing), so no extra dependency.
Logs carry counts and exception class names only; the keys are never logged.
"""

import hashlib
import hmac
import logging
import os
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlparse
import urllib.error
import urllib.request

log = logging.getLogger("mailroom_web.offsite")

KEEP_DAYS = 30
SERVICE = "s3"


class OffsiteError(Exception):
    """The message is safe to print (no keys, no bucket contents)."""


@dataclass(frozen=True)
class OffsiteConfig:
    endpoint: str
    bucket: str
    access_key: str
    secret_key: str
    region: str = "eu-central-1"
    prefix: str = "mailroom/"
    allow_http: bool = False


def from_env(env=None):
    env = os.environ if env is None else env
    vals = {k: (env.get(f"OFFSITE_{k.upper()}") or "").strip()
            for k in ("endpoint", "bucket", "access_key", "secret_key", "region", "prefix")}
    if not (vals["endpoint"] and vals["bucket"] and vals["access_key"] and vals["secret_key"]):
        return None
    allow_http = (env.get("OFFSITE_ALLOW_HTTP") or "").strip().lower() in ("1", "true", "yes")
    scheme = urlparse(vals["endpoint"]).scheme
    if scheme != "https" and not (allow_http and scheme == "http"):
        raise OffsiteError("OFFSITE_ENDPOINT must start with https://")
    prefix = vals["prefix"] or "mailroom/"
    if not prefix.endswith("/"):
        prefix += "/"
    return OffsiteConfig(vals["endpoint"].rstrip("/"), vals["bucket"], vals["access_key"], vals["secret_key"],
                         vals["region"] or "eu-central-1", prefix.lstrip("/"), allow_http)


# --- AWS Signature Version 4 ----------------------------------------------------------------

def _hmac(key, msg):
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def _enc(s, safe=""):
    return quote(s, safe="-_.~" + safe)


def sign(method, path, query, headers, payload_hash, access_key, secret_key, region, amz_date):
    """The Authorization header value. `headers` must hold host, x-amz-content-sha256 and
    x-amz-date (lower-case names) plus anything else to be signed."""
    canon_query = "&".join(f"{_enc(k)}={_enc(v)}" for k, v in sorted(query.items()))
    names = sorted(headers)
    canon_headers = "".join(f"{n}:{' '.join(str(headers[n]).split())}\n" for n in names)
    signed = ";".join(names)
    canonical = "\n".join([method, _enc(path, "/"), canon_query, canon_headers, signed, payload_hash])
    day = amz_date[:8]
    scope = f"{day}/{region}/{SERVICE}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = _hmac(_hmac(_hmac(_hmac(("AWS4" + secret_key).encode(), day), region), SERVICE), "aws4_request")
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed}, Signature={sig}"


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class S3:
    def __init__(self, cfg: OffsiteConfig, timeout=300):
        self.cfg, self.timeout = cfg, timeout

    def _request(self, method, key="", query=None, body_path=None, extra=None):
        c = self.cfg
        u = urlparse(c.endpoint)
        path = f"{u.path.rstrip('/')}/{c.bucket}" + (f"/{key}" if key else "")
        payload = file_sha256(body_path) if body_path else hashlib.sha256(b"").hexdigest()
        now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = {"host": u.netloc, "x-amz-content-sha256": payload, "x-amz-date": now}
        auth = sign(method, path, query or {}, headers, payload, c.access_key, c.secret_key, c.region, now)
        qs = "&".join(f"{_enc(k)}={_enc(v)}" for k, v in sorted((query or {}).items()))
        url = f"{u.scheme}://{u.netloc}{_enc(path, '/')}" + (f"?{qs}" if qs else "")
        req = urllib.request.Request(url, method=method, headers={
            "x-amz-content-sha256": payload, "x-amz-date": now, "Authorization": auth, **(extra or {})})
        fh = None
        if body_path:
            fh = open(body_path, "rb")
            req.data = fh
            req.add_header("Content-Length", str(os.path.getsize(body_path)))
        try:
            return urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            raise OffsiteError(f"The storage answered {e.code}.") from None
        except (urllib.error.URLError, OSError) as e:
            raise OffsiteError(f"Could not reach the storage ({type(e).__name__}).") from None
        finally:
            if fh:
                fh.close()

    def put_file(self, key, path):
        with self._request("PUT", key, body_path=path):
            pass

    def remove_object(self, key):
        with self._request("DELETE", key):
            pass

    def get_file(self, key, dest):
        with self._request("GET", key) as r, open(dest, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)

    def list(self, prefix):
        """[(key, size)] under the prefix."""
        out, token = [], None
        while True:
            q = {"list-type": "2", "prefix": prefix}
            if token:
                q["continuation-token"] = token
            with self._request("GET", "", q) as r:
                root = ET.fromstring(r.read())
            ns = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
            for item in root.findall(f"{ns}Contents"):
                out.append((item.findtext(f"{ns}Key"), int(item.findtext(f"{ns}Size") or 0)))
            if (root.findtext(f"{ns}IsTruncated") or "").lower() == "true":
                token = root.findtext(f"{ns}NextContinuationToken")
                if not token:
                    raise OffsiteError("The storage gave an incomplete list of backups.")
            else:
                return out
        return out


# --- what the backup commands use ---------------------------------------------------------------

def _backups(client, cfg):
    from .backup import NAME_RE
    found = []
    for key, size in client.list(cfg.prefix):
        name = key[len(cfg.prefix):]
        m = NAME_RE.match(name)
        if m and "/" not in name:
            found.append((datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc), name, size))
    return sorted(found)


def sync(directory, cfg, now=None, keep_days=KEEP_DAYS, client=None) -> dict:
    """Upload local backups the storage does not have yet; delete remote ones past the rotation.
    Returns counts. Local files are never changed here."""
    from .backup import list_backups
    now = now or datetime.now(timezone.utc)
    client = client or S3(cfg)
    remote = {name: size for _, name, size in _backups(client, cfg)}
    uploaded = 0
    for when, path in list_backups(directory):
        if now - when > timedelta(days=keep_days):
            continue                                              # too old to be worth copying
        if remote.get(path.name) != path.stat().st_size:         # missing or half-uploaded earlier
            client.put_file(cfg.prefix + path.name, path)
            uploaded += 1
    deleted = 0
    for when, name, _ in _backups(client, cfg):
        if now - when > timedelta(days=keep_days):
            client.remove_object(cfg.prefix + name)
            deleted += 1
    log.info("offsite sync uploaded=%d deleted=%d", uploaded, deleted)
    return {"uploaded": uploaded, "deleted": deleted}


def list_names(cfg, client=None):
    """File names of the off-server backups, oldest first."""
    return [name for _, name, _ in _backups(client or S3(cfg), cfg)]


def fetch_latest(cfg, dest_dir, client=None, name=None) -> Path:
    """Download the newest off-server backup (or the one called `name`) into dest_dir."""
    client = client or S3(cfg)
    found = _backups(client, cfg)
    if name:
        found = [f for f in found if f[1] == name]
        if not found:
            raise OffsiteError("That backup is not on the off-server storage (see: backup fetch --list).")
    if not found:
        raise OffsiteError("There is no backup on the off-server storage.")
    when, name, size = found[-1]
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / (name + ".part")
    client.get_file(cfg.prefix + name, tmp)
    if tmp.stat().st_size != size:
        tmp.unlink(missing_ok=True)
        raise OffsiteError("The download was cut short.")
    final = dest / name
    tmp.replace(final)
    return final


def drill(cfg, passphrase, database_url, client=None) -> dict:
    """The restore drill: fetch the newest off-server copy, decrypt it and restore it into a
    scratch database. Proves the copy on the storage is complete and the passphrase opens it."""
    from .backup import verify_backup
    with tempfile.TemporaryDirectory() as tmp:
        path = fetch_latest(cfg, tmp, client)
        counts = verify_backup(path, passphrase, database_url, prefix="mailroom_drill_test_")
    return {"backup": path.name, **counts}
