"""Field encryption at rest (slice 67): every user's content is sealed with that user's own data key.

Keys
  * KEK (key-encryption key): 32 random bytes in a separate file (`KEK_FILE`, default /etc/mailroom/kek,
    root:mailroom 0640, a regular file, not a symlink; made only by deploy/setup.sh). Never in the repo, the env
    file, the database or a backup. Development only (ALLOW_DEV_KEK=1, refused for Postgres, https or
    SCHEMA_MANAGED=alembic): derived from MAILROOM_SECRET_KEY instead.
  * DEK (data key): 32 random bytes per user, stored only wrapped by the KEK (AES-256-GCM, bound to the user id)
    in `user_keys`. The wrapped DEK is part of the database, so backups hold it too (wrapped): a backup opens with
    the KEK file. Deleting the account deletes the DEK from the live database; backups that still hold it age out
    after the backup retention (30 days). Rotating the KEK only re-wraps the DEKs (they stay the same), so an old
    KEK plus an old database copy still opens that copy.

Values
  * Text: "mre1:" + base64url(nonce 12 bytes | AES-256-GCM ciphertext+tag). A fresh random 96-bit nonce per
    value; the associated data binds the value to its user id and to its table and column, so a sealed value
    copied into another user's row or another column does not open.
  * Bytes (screenshots): b"MRE1" + nonce + ciphertext, same binding.
  * Blind index (equality lookups such as "which contact has this address"): HMAC-SHA256 with a key derived
    from the user's DEK and the column name, so the same address hashes differently for each user.

How it is applied
  The ORM does it, so routes and scopes keep working with plain Python strings:
  * before a row is INSERTed or UPDATEd, changed content columns are sealed (and blind indexes filled);
    right after, the plaintext is put back on the in-memory object;
  * when a row is loaded, content columns are opened ONLY when the session has unlocked that user for
    reading (`unlock`), which TenantScope does for the signed-in user, and the worker does for the user whose
    own job it runs. Anything else (the admin page, a system pass) gets `Sealed` placeholders that refuse to
    turn into text, so a missed path fails loudly instead of showing content.
  * a guard type on every content column refuses to send plaintext to the database at all (also for a
    WHERE comparison or a Core UPDATE that bypassed the ORM): content cannot reach the disk unsealed.
  Rows written before this slice hold plaintext (no prefix) and still read; `python -m mailroom_web.encrypt_existing`
  seals them in batches (dry run and rollback included).

Nothing here logs; errors carry no values.
"""

import base64
import hashlib
import hmac
import os
import re
import stat
import sys
from datetime import datetime, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import LargeBinary, String, Text, event, insert, select
from sqlalchemy.orm import Session, attributes, object_session
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.types import TypeDecorator

PREFIX = "mre1:"
BPREFIX = b"MRE1"
_TOKEN_RE = re.compile(r"^mre1:[A-Za-z0-9_-]{38,}={0,2}$")
NONCE = 12

# Set by tests/conftest.py only: test code (never app code) may read rows without unlocking first.
TEST_READER = False


class CryptoError(RuntimeError):
    """A sealed value could not be opened (wrong key, wrong owner, damaged). Never carries the value."""


class ContentLocked(RuntimeError):
    """Content of a user whose data was not unlocked in this session was used as text."""


class PlaintextRefused(ValueError):
    """Plain content was about to be written to (or compared in) an encrypted column."""


class KekMissing(RuntimeError):
    pass


# --- the key-encryption key ---------------------------------------------------------------------------------
def _hkdf(key: bytes, info: str, salt: bytes = b"mailroom-web-v1") -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info.encode()).derive(key)


def parse_kek(raw: bytes) -> bytes:
    """A KEK file holds 32 bytes as 64 hex characters or base64 (a trailing newline is fine)."""
    text = raw.strip()
    for decode in (lambda t: bytes.fromhex(t.decode()), lambda t: base64.b64decode(t, validate=True),
                   lambda t: base64.urlsafe_b64decode(t)):
        try:
            key = decode(text)
        except Exception:
            continue
        if len(key) == 32:
            return key
    raise KekMissing("The key file must hold 32 random bytes (64 hex characters or base64).")


def read_kek_file(path: str) -> bytes:
    """Open the key file without following a symlink and check the opened file itself (fstat, so nothing can be
    swapped in between): a regular file that nobody but its owner can write and that others cannot read
    (root:mailroom 0640 or stricter)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as e:
        raise KekMissing(f"The key file {path} cannot be opened ({type(e).__name__}); it must be a regular file, "
                         "not a symlink.")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise KekMissing(f"{path} is not a regular file.")
        if st.st_mode & (stat.S_IROTH | stat.S_IWOTH | stat.S_IWGRP):
            raise KekMissing(f"{path} can be read by everyone or written by others; it must be root:mailroom 0640.")
        with os.fdopen(fd, "rb") as f:
            fd = None
            return parse_kek(f.read(4096))
    finally:
        if fd is not None:
            os.close(fd)


def dev_kek_refused(settings) -> str:
    """Why a derived (development) KEK may not be used here, or "" when it may."""
    url = (getattr(settings, "database_url", "") or "").lower()
    if not url.startswith("sqlite"):
        return "ALLOW_DEV_KEK is for a development SQLite database only (this one is not SQLite)."
    if (getattr(settings, "base_url", "") or "").lower().startswith("https://"):
        return "ALLOW_DEV_KEK is refused on an https site: use a key file."
    if os.environ.get("SCHEMA_MANAGED", "").strip().lower() == "alembic":
        return "ALLOW_DEV_KEK is refused when SCHEMA_MANAGED=alembic (a real server): use a key file."
    return ""


def load_kek(settings) -> bytes:
    """The KEK from KEK_FILE. A KEK_FILE that is set must exist: there is no fallback. Only when no file is set and
    ALLOW_DEV_KEK is on (a development SQLite database, never https or SCHEMA_MANAGED=alembic) is one derived
    from the secret."""
    path = getattr(settings, "kek_file", "") or ""
    if path:
        if not os.path.lexists(path):
            raise KekMissing(f"No key file at {path}. A new server gets one from deploy/setup.sh; on a server that "
                             "already has data, put back the saved copy (docs/OPERATIONS.md). Without it nothing "
                             "stored can be read.")
        return read_kek_file(path)
    if getattr(settings, "allow_dev_kek", False):
        why = dev_kek_refused(settings)
        if why:
            raise KekMissing(why)
        return _hkdf(settings.secret_key.encode(), "dev-kek")
    raise KekMissing("No key file (KEK_FILE is empty). Run deploy/setup.sh, or set ALLOW_DEV_KEK=1 on a "
                     "development machine.")


class KekMismatch(KekMissing):
    """The key file is not the one that wrapped the data keys in this database."""


class KekBox:
    """Holds the KEK in a session factory's info without ever showing it (repr, logs, tracebacks)."""
    __slots__ = ("_k",)

    def __init__(self, kek: bytes):
        self._k = bytes(kek)

    def get(self) -> bytes:
        return self._k

    def __repr__(self):
        return "<kek>"

    __str__ = __repr__


def verify_kek(connection, kek: bytes):
    """Refuse a KEK that did not wrap the data keys already in this database (wrong or new key file on a
    database with data): compares fingerprints, then really unwraps one key. A database with no keys passes."""
    tbl = _user_keys_table()
    ids = {r[0] for r in connection.execute(select(tbl.c.kek_id).distinct())}
    if not ids:
        return
    if ids != {kek_id(kek)}:
        raise KekMismatch("The key file does not match the data keys in this database (wrong key file?). "
                          "Nothing was changed. Put back the key file this database was sealed with.")
    row = connection.execute(select(tbl.c.user_id, tbl.c.wrapped).limit(1)).first()
    try:
        unwrap_dek(kek, row[0], row[1])
    except CryptoError:
        raise KekMismatch("The key file cannot open the data keys in this database. Nothing was changed.")


def new_kek_text() -> str:
    return os.urandom(32).hex()


def kek_id(kek: bytes) -> str:
    """A short public fingerprint of a KEK (which key wrapped a DEK); reveals nothing about the key."""
    return hmac.new(kek, b"mailroom-kek-id", hashlib.sha256).hexdigest()[:16]


def wrap_dek(kek: bytes, user_id: int, dek: bytes) -> str:
    nonce = os.urandom(NONCE)
    ct = AESGCM(kek).encrypt(nonce, dek, f"mailroom-dek|user:{int(user_id)}".encode())
    return "k1:" + base64.urlsafe_b64encode(nonce + ct).decode()


def unwrap_dek(kek: bytes, user_id: int, wrapped: str) -> bytes:
    if not wrapped.startswith("k1:"):
        raise CryptoError("unknown data key format")
    try:
        raw = base64.urlsafe_b64decode(wrapped[3:])
        return AESGCM(kek).decrypt(raw[:NONCE], raw[NONCE:], f"mailroom-dek|user:{int(user_id)}".encode())
    except (InvalidTag, ValueError):
        raise CryptoError("data key cannot be opened (wrong key file or wrong owner)")


# --- one user's keys ------------------------------------------------------------------------------------------
class Ring:
    """One user's unwrapped keys, held only in a session's memory."""
    __slots__ = ("user_id", "_aead", "_bidx")

    def __init__(self, user_id: int, dek: bytes):
        self.user_id = int(user_id)
        self._aead = AESGCM(_hkdf(dek, "content-v1"))
        self._bidx = _hkdf(dek, "blind-index-v1")

    def _aad(self, label: str) -> bytes:
        return f"mailroom|{label}|user:{self.user_id}".encode()

    def seal(self, label: str, text: str) -> str:
        nonce = os.urandom(NONCE)
        ct = self._aead.encrypt(nonce, text.encode("utf-8"), self._aad(label))
        return PREFIX + base64.urlsafe_b64encode(nonce + ct).decode()

    def open(self, label: str, token: str) -> str:
        try:
            raw = base64.urlsafe_b64decode(token[len(PREFIX):])
            return self._aead.decrypt(raw[:NONCE], raw[NONCE:], self._aad(label)).decode("utf-8")
        except (InvalidTag, ValueError):
            raise CryptoError("a sealed value cannot be opened")

    def seal_bytes(self, label: str, data: bytes) -> bytes:
        nonce = os.urandom(NONCE)
        return BPREFIX + nonce + self._aead.encrypt(nonce, bytes(data), self._aad(label))

    def open_bytes(self, label: str, blob: bytes) -> bytes:
        try:
            blob = bytes(blob)
            return self._aead.decrypt(blob[4:4 + NONCE], blob[4 + NONCE:], self._aad(label))
        except (InvalidTag, ValueError):
            raise CryptoError("a sealed value cannot be opened")

    def bidx(self, label: str, value: str) -> str:
        return hmac.new(self._bidx, f"{label}|{normalise(label, value)}".encode("utf-8"), hashlib.sha256).hexdigest()


# Blind indexes over email addresses match case-insensitively (trimmed, lower case), whoever calls bidx().
ADDRESS_LABELS = frozenset({"contact_emails.email", "contacts.email", "sender_rules.address", "pile_rules.address"})


def normalise(label: str, value: str) -> str:
    return value.strip().lower() if label in ADDRESS_LABELS else value


def is_token(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX) and bool(_TOKEN_RE.match(value))


def is_sealed_bytes(value) -> bool:
    return isinstance(value, (bytes, bytearray, memoryview)) and bytes(value[:4]) == BPREFIX


class Sealed:
    """What a content column holds when the row was loaded without its owner's key. It refuses to become text."""
    __slots__ = ("token",)

    def __init__(self, token):
        self.token = token

    def _refuse(self, *a, **k):
        raise ContentLocked("this content belongs to a user whose data is not unlocked here")

    __str__ = __bool__ = __len__ = __iter__ = __eq__ = __ne__ = __hash__ = __contains__ = _refuse
    __add__ = __radd__ = __getitem__ = __lt__ = __gt__ = __format__ = __bytes__ = _refuse

    def __getattr__(self, name):
        self._refuse()

    def __repr__(self):
        return "<sealed>"


# --- guard types for the content columns ------------------------------------------------------------------------
_EMPTY = ("", "[]", "{}")


class SealedText(TypeDecorator):
    """A content column: TEXT in the database, and only sealed values (or "") may be bound to it."""
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None or value in _EMPTY:      # "", and the empty JSON a wipe writes, say nothing
            return value
        if isinstance(value, Sealed):
            return value.token
        if is_token(value):
            return value
        raise PlaintextRefused("plain content cannot be written to or compared with an encrypted column")


_BIDX_RE = re.compile(r"^[0-9a-f]{64}$")


class BlindIndex(TypeDecorator):
    """A blind index column: only 64 hex characters (an HMAC) may be bound to it, never the value itself."""
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None or _BIDX_RE.match(value):
            return value
        raise PlaintextRefused("a blind index column takes only an HMAC; use crypto.bidx()")


class SealedBytes(TypeDecorator):
    impl = LargeBinary
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None or value == b"":
            return value
        if isinstance(value, Sealed):
            return value.token
        if is_sealed_bytes(value):
            return bytes(value)
        raise PlaintextRefused("plain content cannot be written to an encrypted column")


# --- per-session keyring ----------------------------------------------------------------------------------------
def _info(session):
    return session.info


def _kek(session) -> bytes:
    kek = session.info.get("mr_kek")
    if isinstance(kek, KekBox):
        kek = kek.get()
    if not kek:
        raise KekMissing("this session has no key file configured")
    return kek


def _user_keys_table():
    from .models import UserKey
    return UserKey.__table__


def ring_for(session, user_id, connection=None) -> Ring:
    """The user's keys for this session: loaded (or, the first time ever, created) and cached in session.info.
    Writing and computing blind indexes need only this; reading content also needs `unlock`."""
    rings = session.info.setdefault("mr_rings", {})
    uid = int(user_id)
    ring = rings.get(uid)
    if ring is not None:
        return ring
    kek = _kek(session)
    tbl = _user_keys_table()
    conn = connection if connection is not None else session.connection()
    row = conn.execute(select(tbl.c.wrapped).where(tbl.c.user_id == uid)).first()
    if row is None:
        dek = os.urandom(32)
        conn.execute(insert(tbl).values(user_id=uid, wrapped=wrap_dek(kek, uid, dek), kek_id=kek_id(kek),
                                        created_at=datetime.now(timezone.utc)))
        # made in the caller's transaction: if that rolls back, the key never existed, so forget it (see below)
        session.info.setdefault("mr_new", set()).add(uid)
    else:
        dek = unwrap_dek(kek, uid, row[0])
    ring = rings[uid] = Ring(uid, dek)
    return ring


def peek_ring(session, user_id):
    """The user's keys if they already have a data key, else None. Never creates one (dry runs)."""
    uid = int(user_id)
    ring = session.info.get("mr_rings", {}).get(uid)
    if ring is not None:
        return ring
    tbl = _user_keys_table()
    row = session.connection().execute(select(tbl.c.wrapped).where(tbl.c.user_id == uid)).first()
    if row is None:
        return None
    ring = session.info.setdefault("mr_rings", {})[uid] = Ring(uid, unwrap_dek(_kek(session), uid, row[0]))
    return ring


@event.listens_for(Session, "after_soft_rollback")
def _forget_uncommitted_keys(session, previous_transaction):
    """A data key inserted in a transaction that rolled back was never stored: drop it from this session, so nothing
    is ever sealed with it. The next use loads (or makes) the key again, inside the new transaction."""
    for uid in session.info.pop("mr_new", set()):
        session.info.get("mr_rings", {}).pop(uid, None)


@event.listens_for(Session, "after_commit")
def _keys_are_stored(session):
    session.info.pop("mr_new", None)


def store_new_key(session):
    """Commit a data key that was only just made, before the request opens a second session for the same user:
    that one would wait for this transaction, and this request for that one, for ever (18 Dec 2026)."""
    if session.info.get("mr_new") and not (session.new or session.dirty or session.deleted):
        session.commit()


@event.listens_for(Session, "after_transaction_end")
def _end_of_transaction(session, transaction):
    """Whatever ended the outermost transaction without a commit (close, a failed flush, an error), a key made in it
    was not stored: forget it. After a commit `mr_new` is already empty, so nothing is dropped."""
    if transaction.parent is None:
        _forget_uncommitted_keys(session, transaction)


def unlock(session, user_id) -> Ring:
    """Allow this session to open the user's content: only TenantScope (the signed-in user) and the worker
    (that user's own background job) call this. Objects already loaded sealed are opened now."""
    ring = ring_for(session, user_id)
    session.info.setdefault("mr_read", set()).add(int(user_id))
    for obj in list(session.identity_map.values()):
        spec = SPECS.get(type(obj))
        if spec and obj.__dict__.get("user_id") == ring.user_id:
            _open_all(obj, spec, ring)
    return ring


def readable(session, user_id) -> bool:
    return int(user_id) in session.info.get("mr_read", ())


def bidx(session, user_id, label, value) -> str:
    """The blind index of `value` for an equality lookup in `label` (e.g. "contact_emails.email")."""
    return ring_for(session, user_id).bidx(label, value)


def forget(session, user_id):
    """After the account is deleted: drop its keys from this session."""
    session.info.get("mr_rings", {}).pop(int(user_id), None)
    session.info.get("mr_read", set()).discard(int(user_id))


# --- the ORM wiring ---------------------------------------------------------------------------------------------
class Spec:
    def __init__(self, table, text=(), binary=(), blind=None, derived=None):
        self.table = table
        self.text = tuple(text)                   # content columns (str)
        self.binary = tuple(binary)               # content columns (bytes)
        self.blind = dict(blind or {})            # source column -> its blind index column
        self.derived = dict(derived or {})        # column stored only as a blind index -> (source column, fn)

    def label(self, col):
        return f"{self.table}.{col}"


SPECS: dict = {}


def _test_caller() -> bool:
    """True when the first frame outside SQLAlchemy and this module belongs to the test suite (TEST_READER only)."""
    f = sys._getframe(2)
    here = __file__
    while f is not None:
        fn = f.f_code.co_filename
        if fn != here and "sqlalchemy" not in fn and not fn.startswith("<"):
            return f"{os.sep}tests{os.sep}" in fn
        f = f.f_back
    return False


def _read_ring(session, uid):
    if session is None or uid is None:
        return None
    if readable(session, uid):
        return ring_for(session, uid)
    if TEST_READER and session.info.get("mr_kek") and _test_caller():
        return ring_for(session, uid)
    return None


def _open_all(obj, spec, ring, only=None):
    d = obj.__dict__
    for col in spec.text:
        if only is not None and col not in only:
            continue
        v = d.get(col)
        if isinstance(v, Sealed):
            v = v.token
        if is_token(v):
            set_committed_value(obj, col, ring.open(spec.label(col), v) if ring else Sealed(v))
    for col in spec.binary:
        if only is not None and col not in only:
            continue
        v = d.get(col)
        if isinstance(v, Sealed):
            v = v.token
        if is_sealed_bytes(v):
            set_committed_value(obj, col, ring.open_bytes(spec.label(col), v) if ring else Sealed(bytes(v)))
    for col, (src, fn) in spec.derived.items():
        s = d.get(src)
        if ring is not None and isinstance(s, str):
            set_committed_value(obj, col, fn(s))


def _session_of(target, context):
    return getattr(context, "session", None) or object_session(target)


def _on_load(target, context):
    spec = SPECS[type(target)]
    _open_all(target, spec, _read_ring(_session_of(target, context), target.__dict__.get("user_id")))


def _on_refresh(target, context, attrs):
    spec = SPECS[type(target)]
    _open_all(target, spec, _read_ring(_session_of(target, context), target.__dict__.get("user_id")),
              only=None if attrs is None else set(attrs) | set(spec.derived))


def _stash(target):
    return attributes.instance_state(target).info.setdefault("mr_plain", {})


def _seal_for_write(mapper, connection, target, insert_):
    spec = SPECS[type(target)]
    session = object_session(target)
    uid = target.__dict__.get("user_id")
    if session is None or uid is None:
        raise PlaintextRefused("content rows need an owner before they are written")
    d = target.__dict__
    stash = _stash(target)
    rings = []

    def ring_():            # only when something is really sealed (a row with no content change needs no key)
        if not rings:
            rings.append(ring_for(session, uid, connection))
        return rings[0]

    if insert_:            # a non-empty Python default (e.g. "[]") would otherwise reach the database unsealed
        for col in spec.text:
            if d.get(col) is None:
                dflt = mapper.columns[col].default
                if dflt is not None and dflt.is_scalar and dflt.arg not in (None, ""):
                    setattr(target, col, dflt.arg)

    def changed(col):
        if insert_:
            return col in d
        return attributes.get_history(target, col).has_changes()

    for col in spec.text + spec.binary:
        if not changed(col):
            continue
        v = d.get(col)
        if isinstance(v, Sealed):
            stash[col] = v                     # written back exactly as it was, and still sealed in memory after
            setattr(target, col, v.token)
            continue
        if v is None or v == "" or v == b"":
            continue
        stash[col] = v
        if col in spec.binary:
            setattr(target, col, ring_().seal_bytes(spec.label(col), v))
        else:
            setattr(target, col, ring_().seal(spec.label(col), v))
    for src, bcol in spec.blind.items():
        if not changed(src):
            continue
        plain = stash.get(src, d.get(src))
        if isinstance(plain, Sealed):
            continue
        setattr(target, bcol, ring_().bidx(spec.label(src), plain) if plain else None)
    for col, (src, fn) in spec.derived.items():
        if not changed(col):
            continue
        v = d.get(col)
        if v:
            stash[col] = v
            setattr(target, col, ring_().bidx(spec.label(col), v))


def _before_insert(mapper, connection, target):
    _seal_for_write(mapper, connection, target, True)


def _before_update(mapper, connection, target):
    _seal_for_write(mapper, connection, target, False)


def _after_write(mapper, connection, target):
    stash = attributes.instance_state(target).info.pop("mr_plain", None)
    for col, v in (stash or {}).items():
        set_committed_value(target, col, v)


def register(cls, **kw):
    spec = SPECS[cls] = Spec(cls.__tablename__, **kw)
    event.listen(cls, "load", _on_load)
    event.listen(cls, "refresh", _on_refresh)
    event.listen(cls, "before_insert", _before_insert)
    event.listen(cls, "before_update", _before_update)
    event.listen(cls, "after_insert", _after_write)
    event.listen(cls, "after_update", _after_write)
    return spec


def open_value(session, user_id, label, value):
    """Open one value read by a column query (only for an unlocked user). Plain legacy text is returned as is."""
    if not is_token(value):
        return value
    if not readable(session, user_id):
        raise ContentLocked("this content belongs to a user whose data is not unlocked here")
    return ring_for(session, user_id).open(label, value)
