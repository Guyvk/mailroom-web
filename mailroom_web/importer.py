"""Import (slice 37): read a file, a pasted list, a vCard or a contacts account into plain
records. Pure functions: no database, no network, nothing logged. Files are parsed in
memory and never stored; the matching and saving is in tenant.py (TenantScope).

A contact record is a dict: name, emails (list), phone, org_name, job_title, links,
location, tags, notes, row. A project record has title, contact_email, contact_name,
org_name, stage, outcome, next_step, due, notes, row.
"""

import csv
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime

from . import classify, contacts as contacts_mod, projects as projects_mod

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
MAX_PER_DAY = 10
UNDO_DAYS = 30
MAX_UNCOMPRESSED = 60 * 1024 * 1024       # xlsx zip-bomb guard
MAX_ZIP_RATIO = 200
MAX_COLS = 200


class ImportProblem(Exception):
    """The message is plain words and safe to show the user."""


# --- what a column can mean --------------------------------------------------------------
CONTACT_FIELDS = (("name", "Full name"), ("first_name", "First name"), ("last_name", "Last name"),
                  ("email", "Email address"), ("phone", "Phone"), ("org_name", "Organisation"),
                  ("job_title", "Job title"), ("links", "Website or links"), ("city", "City"),
                  ("country", "Country"), ("tags", "Tags"), ("notes", "Notes"))
PROJECT_FIELDS = (("title", "Opportunity title"), ("contact_email", "Contact email"),
                  ("contact_name", "Contact name"), ("org_name", "Organisation"),
                  ("stage", "Stage"), ("outcome", "Outcome"), ("next_step", "Next step"),
                  ("due", "Due date"), ("notes", "Notes"))
FIELD_LABELS = dict(CONTACT_FIELDS + PROJECT_FIELDS)

_SYN = {
    "name": ["name", "full name", "display name", "naam", "volledige naam", "nome", "nome completo",
             "vollstandiger name", "anzeigename", "nom", "nom complet", "nombre", "nombre completo",
             "contactpersoon", "person name"],
    "first_name": ["first name", "firstname", "given name", "voornaam", "primeiro nome", "nome proprio",
                   "vorname", "prenom", "nombre de pila", "primer nombre", "forename"],
    "last_name": ["last name", "lastname", "surname", "family name", "achternaam", "sobrenome",
                  "ultimo nome", "nachname", "familienname", "nom de famille", "apellido", "apellidos"],
    "email": ["email", "e mail", "email address", "e mail address", "mail", "emailadres", "e mailadres",
              "e mail adres", "email 1", "e mail 1", "email 2", "e mail 2", "email 3", "primary email",
              "work email", "personal email", "correo", "correo electronico", "courriel", "adresse e mail",
              "adresse email", "e mail adresse", "endereco de e mail", "endereco de email",
              "e mail address 1", "e mail 1 value", "e mail 2 value", "e mail 3 value", "person email",
              "person e mail", "email address 1", "email address 2"],
    "phone": ["phone", "telephone", "tel", "mobile", "cell", "phone number", "telefoon", "telefoonnummer",
              "mobiel", "mobiele telefoon", "telefone", "celular", "telefon", "handy", "mobil",
              "telephone mobile", "portable", "telefono", "movil", "business phone", "mobile phone",
              "home phone", "phone 1 value", "phone 2 value", "person phone", "direct phone",
              "mobile phone number"],
    "org_name": ["organisation", "organization", "company", "company name", "organisatie", "bedrijf",
                 "bedrijfsnaam", "empresa", "organizacao", "firma", "unternehmen", "organisation name",
                 "organization name", "societe", "entreprise", "organizacion", "employer",
                 "organization 1 name", "person organization", "account name"],
    "job_title": ["job title", "title", "position", "role", "functie", "titel", "cargo", "funcao",
                  "berufsbezeichnung", "position title", "poste", "fonction", "puesto", "job",
                  "organization 1 title", "person job title"],
    "links": ["website", "web site", "url", "link", "links", "homepage", "web page", "webpagina",
              "site", "pagina web", "sitio web", "site web", "webseite", "website 1 value", "linkedin",
              "linkedin url", "profile url", "person linkedin"],
    "city": ["city", "town", "plaats", "stad", "woonplaats", "cidade", "stadt", "ort", "ville",
             "ciudad", "business city", "home city", "address 1 city", "locality"],
    "country": ["country", "land", "pais", "country region", "pays", "business country",
                "home country", "address 1 country", "country or region"],
    "tags": ["tags", "tag", "labels", "label", "categories", "category", "categorie", "categorieen",
             "groups", "group", "groep", "groepen", "etiquetas", "categorias", "kategorien",
             "kategorie", "gruppen", "etiquettes", "group membership", "lists"],
    "notes": ["notes", "note", "notities", "notitie", "opmerkingen", "opmerking", "anotacoes",
              "notas", "notizen", "bemerkungen", "remarques", "comments", "comment", "description",
              "beschrijving", "observacoes"],
    "title": ["title", "project", "project title", "projecttitel", "projectnaam", "project name",
              "deal", "deal title", "opportunity", "opportunity name", "kans", "naam", "name",
              "titulo", "projeto", "projekt", "titre", "nombre del proyecto"],
    "contact_email": ["contact email", "email", "e mail", "person email", "contact e mail",
                      "contact emailadres", "email contact", "person e mail", "e mail contact",
                      "emailadres contact", "emailadres"],
    "contact_name": ["contact", "contact name", "contactpersoon", "person", "person name",
                     "contactnaam", "contacto", "kontakt", "contact person", "primary contact"],
    "stage": ["stage", "status", "fase", "stadium", "etapa", "phase", "deal stage", "pipeline stage",
              "etape", "estado"],
    "outcome": ["outcome", "result", "resultaat", "uitkomst", "resultado", "ergebnis", "resultat",
                "won lost", "won or lost"],
    "next_step": ["next step", "next steps", "volgende stap", "proxima etapa", "proximo passo",
                  "nachster schritt", "prochaine etape", "siguiente paso", "next action",
                  "volgende actie", "action"],
    "due": ["due", "due date", "deadline", "expected close date", "close date", "vervaldatum",
            "datum", "date", "einddatum", "follow up date", "follow up", "data", "fecha",
            "echeance", "fallig", "faellig", "expected close"],
}
# Fields that may be filled from several columns.
MULTI = {"email", "phone", "links", "tags", "notes"}


def norm(text):
    """Lowercase, accents removed, anything but letters and digits is one space."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


_SYN_INDEX = {f: {norm(w) for w in words} for f, words in _SYN.items()}


def guess_column(header, kind="contacts"):
    h = norm(header)
    if not h:
        return ""
    # Typed column names such as "E-mail 1 - Type" are labels, not values.
    if re.search(r"\b(type|label)$", h) and not h.startswith("tag"):
        return ""
    fields = [f for f, _ in (CONTACT_FIELDS if kind == "contacts" else PROJECT_FIELDS)]
    for f in fields:
        if h in _SYN_INDEX.get(f, ()):
            return f
    base = re.sub(r"\s+\d+( value)?$", "", h)
    for f in fields:
        if base in _SYN_INDEX.get(f, ()):
            return f
    return ""


def guess_mapping(headers, kind="contacts"):
    """One field (or "") per column. A single-valued field is only mapped to its first column."""
    out, used = [], set()
    for h in headers:
        f = guess_column(h, kind)
        if f and f not in MULTI and f in used:
            f = ""
        if f:
            used.add(f)
        out.append(f)
    return out


# --- presets, recognised by their headers -------------------------------------------------
def detect_preset(headers):
    h = {norm(x) for x in headers}
    if "first name" in h and "last name" in h and "connected on" in h:
        return "LinkedIn connections"
    if "e mail 1 value" in h or ("given name" in h and "family name" in h and "phone 1 value" in h):
        return "Google Contacts"
    if "person name" in h or any(x.startswith("person ") for x in h):
        return "Pipedrive"
    if "record id" in h and ("email" in h or "company name" in h):
        return "HubSpot"
    if "e mail address" in h and ("business phone" in h or "mobile phone" in h or "first name" in h):
        return "Outlook"
    return ""


# --- reading files ------------------------------------------------------------------------
def decode_text(data: bytes) -> str:
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", "replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("cp1252")
        except UnicodeDecodeError:
            return data.decode("latin-1")


def _delimiter(sample):
    lines = [ln for ln in sample.splitlines() if ln.strip()][:10]
    if not lines:
        return ","
    best, score = ",", -1
    for d in (",", ";", "\t", "|"):
        counts = [ln.count(d) for ln in lines]
        if counts[0] == 0:
            continue
        s = min(counts) * 100 + (50 if len(set(counts)) == 1 else 0)
        if s > score:
            best, score = d, s
    return best


class Table:
    def __init__(self, headers, rows, label="", sheets=None, sheet=0, preset="", truncated=False):
        self.headers, self.rows = headers, rows
        self.label, self.sheets, self.sheet = label, sheets or [], sheet
        self.preset, self.truncated = preset, truncated


def _clean_rows(headers, rows):
    n = min(len(headers), MAX_COLS)
    headers = [str(h or "").strip() for h in headers[:n]]
    out = []
    for r in rows:
        r = [("" if v is None else str(v)).strip() for v in list(r)[:n]]
        r += [""] * (n - len(r))
        if any(r):
            out.append(r)
    return headers, out


def read_csv(data: bytes, label="") -> Table:
    text = decode_text(data).replace("\x00", "")
    delim = _delimiter(text[:8192])
    lines = list(csv.reader(io.StringIO(text), delimiter=delim))
    lines = [ln for ln in lines if any(c.strip() for c in ln)]
    # LinkedIn starts with a "Notes:" block before the real header line.
    start = 0
    for i, ln in enumerate(lines[:15]):
        cells = {norm(c) for c in ln}
        if "first name" in cells and "last name" in cells and ("connected on" in cells or "url" in cells):
            start = i
            break
    lines = lines[start:]
    if len(lines) < 2:
        raise ImportProblem("That file has no rows to import.")
    truncated = len(lines) - 1 > MAX_ROWS
    headers, rows = _clean_rows(lines[0], lines[1:MAX_ROWS + 1])
    return Table(headers, rows, label, preset=detect_preset(headers), truncated=truncated)


def _check_zip(data: bytes):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportProblem("That does not look like an .xlsx file.")
    if any(n.lower().endswith("vbaproject.bin") for n in z.namelist()):
        raise ImportProblem("Files with macros are not accepted. Save a copy as plain .xlsx or .csv.")
    total = sum(i.file_size for i in z.infolist())
    if total > MAX_UNCOMPRESSED or (total > 1_000_000 and total / max(len(data), 1) > MAX_ZIP_RATIO):
        raise ImportProblem("That spreadsheet is too big to read safely. Save it as .csv instead.")


def _cell_text(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if not (v.hour or v.minute) else v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def read_xlsx(data: bytes, label="", sheet=0) -> Table:
    _check_zip(data)
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ImportProblem("That spreadsheet could not be read. Save it as .csv and try again.")
    try:
        names = list(wb.sheetnames)
        sheet = sheet if 0 <= sheet < len(names) else 0
        raw = []
        for i, row in enumerate(wb[names[sheet]].iter_rows(values_only=True)):
            if i > MAX_ROWS + 20:             # the row cap applies while reading, not after
                break
            raw.append([_cell_text(v) for v in row[:MAX_COLS]])
    finally:
        wb.close()
    raw = [r for r in raw if any(c.strip() for c in r)]
    if len(raw) < 2:
        raise ImportProblem("That sheet has no rows to import.")
    truncated = len(raw) - 1 > MAX_ROWS
    headers, rows = _clean_rows(raw[0], raw[1:MAX_ROWS + 1])
    return Table(headers, rows, label, sheets=names, sheet=sheet, preset=detect_preset(headers),
                 truncated=truncated)


def xlsx_sheets(data: bytes):
    _check_zip(data)
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def read_table(filename: str, data: bytes, sheet=0) -> Table:
    """CSV (any delimiter, UTF-8 or Windows text) or .xlsx. Nothing else."""
    if len(data) > MAX_BYTES:
        raise ImportProblem("That file is bigger than 5 MB. Split it or remove columns you do not need.")
    if not data.strip():
        raise ImportProblem("That file is empty.")
    name = (filename or "").lower()
    label = (filename or "file")[:120]
    if name.endswith(".xls") or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ImportProblem("Old .xls files are not accepted. In Excel choose Save as .xlsx or .csv.")
    if name.endswith((".xlsm", ".xlsb")):
        raise ImportProblem("Files with macros are not accepted. Save a copy as plain .xlsx or .csv.")
    if name.endswith(".xlsx") or data[:2] == b"PK":
        return read_xlsx(data, label, sheet)
    return read_csv(data, label)


# --- turning rows into records -------------------------------------------------------------
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")


def emails_in(text):
    seen, out = set(), []
    for m in _EMAIL_RE.findall(text or ""):
        e = m.lower().strip(".'")
        if e not in seen and len(e) <= 320:
            seen.add(e)
            out.append(e)
    return out


def _link(v):
    v = v.strip()
    if re.match(r"^(www\.|[a-z0-9\-]+\.[a-z]{2,}/)", v, re.I):
        v = "https://" + v
    return v


def _join(parts, sep=", "):
    seen, out = set(), []
    for p in parts:
        p = (p or "").strip()
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return sep.join(out)


def _values(row, mapping):
    vals = {}
    for i, f in enumerate(mapping):
        if f and i < len(row) and row[i].strip():
            vals.setdefault(f, []).append(row[i].strip())
    return vals


def contact_records(table: Table, mapping):
    """Records from a table and one field (or "") per column."""
    recs = []
    for row_no, row in enumerate(table.rows):
        vals = _values(row, mapping)
        first = " ".join(vals.get("first_name", []))
        last = " ".join(vals.get("last_name", []))
        name = (vals.get("name") or [""])[0] or " ".join(x for x in (first, last) if x)
        emails = []
        for v in vals.get("email", []):
            for e in emails_in(v):
                if e not in emails:
                    emails.append(e)
        links = [l for v in vals.get("links", []) for l in re.split(r"[\s,;]+", v) if l]
        recs.append(clean_record({
            "name": name, "emails": emails, "phone": _join(vals.get("phone", []), " / "),
            "org_name": (vals.get("org_name") or [""])[0], "job_title": (vals.get("job_title") or [""])[0],
            "links": "\n".join(_link(l) for l in links),
            "location": _join([(vals.get("city") or [""])[0], (vals.get("country") or [""])[0]]),
            "tags": _join(vals.get("tags", [])), "notes": "\n".join(vals.get("notes", [])),
            "row": row_no + 2}))
    return recs


def clean_record(rec):
    """Apply the same cleaning as a hand-edited card (limits, https links only, tidy tags)."""
    form = {k: rec.get(k, "") for k in ("name", "org_name", "job_title", "phone", "links", "location",
                                        "tags", "notes")}
    out = contacts_mod.clean_fields(form)
    out["emails"] = [e for e in rec.get("emails", []) if e][:10]
    out["row"] = rec.get("row", 0)
    return out


def skip_reason(rec):
    """Why this row is not imported, or "" if it is fine."""
    if not rec.get("name") and not rec.get("emails"):
        return "no name and no email"
    if rec["emails"] and all(classify.is_noreply(e) for e in rec["emails"]):
        return "newsletter or no-reply address"
    return ""


def dedupe_in_file(recs):
    """Rows that only repeat addresses seen earlier in the same file are dropped."""
    seen, out, dup = set(), [], 0
    for r in recs:
        if r["emails"] and all(e in seen for e in r["emails"]):
            dup += 1
            continue
        seen.update(r["emails"])
        out.append(r)
    return out, dup


# --- paste -----------------------------------------------------------------------------------
_PHONE_RE = re.compile(r"^\+?[\d\s().\-]{7,}$")


def parse_paste(text: str):
    if len((text or "").encode("utf-8", "ignore")) > MAX_BYTES:
        raise ImportProblem("That is longer than 5 MB.")
    recs = []
    for n, line in enumerate((text or "").splitlines(), 1):
        line = line.strip()
        if not line or len(recs) >= MAX_ROWS:
            continue
        m = re.match(r'^"?([^"<>]*?)"?\s*<([^<>\s]+@[^<>\s]+)>\s*[,;]?$', line)
        if m:
            recs.append(clean_record({"name": m.group(1).strip(), "emails": emails_in(m.group(2)),
                                      "row": n}))
            continue
        delim = "\t" if "\t" in line else ("," if "," in line else (";" if ";" in line else ""))
        cells = [c.strip().strip('"') for c in line.split(delim)] if delim else [line]
        if n == 1 and {norm(c) for c in cells} & {"name", "naam", "email", "e mail"}:
            continue                                         # a header row copied along
        emails, others = [], []
        for c in cells:
            found = emails_in(c)
            if found and len(c) <= len(found[0]) + 2:
                emails += found
            elif c:
                others.append(c)
        phone = next((c for c in others if _PHONE_RE.match(c)), "")
        words = [c for c in others if c != phone]
        recs.append(clean_record({"name": words[0] if words else "", "emails": list(dict.fromkeys(emails)),
                                  "org_name": words[1] if len(words) > 1 else "", "phone": phone,
                                  "row": n}))
    if not recs:
        raise ImportProblem("There is nothing in the list to import.")
    return recs


# --- vCard ------------------------------------------------------------------------------------
def _vc_unescape(v):
    out, i = [], 0
    while i < len(v):
        c = v[i]
        if c == "\\" and i + 1 < len(v):
            nx = v[i + 1]
            out.append("\n" if nx in "nN" else nx)
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _vc_split(v, sep):
    parts, cur, i = [], [], 0
    while i < len(v):
        c = v[i]
        if c == "\\" and i + 1 < len(v):
            cur.append(v[i:i + 2])
            i += 2
            continue
        if c == sep:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return [_vc_unescape(p).strip() for p in parts]


def _qp_decode(value, charset):
    import quopri
    try:
        return quopri.decodestring(value.encode("latin-1", "replace")).decode(charset or "utf-8", "replace")
    except (LookupError, ValueError):
        return value


def _vcard_lines(text):
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines, i = [], 0
    while i < len(raw):
        cur = raw[i]
        i += 1
        # quoted-printable soft breaks (vCard 2.1): a trailing "=" continues on the next line
        if re.search(r"QUOTED-PRINTABLE", cur.split(":", 1)[0], re.I):
            while cur.endswith("=") and i < len(raw):
                cur = cur[:-1] + raw[i]
                i += 1
        # folded lines: the continuation starts with a space or a tab
        while i < len(raw) and raw[i][:1] in (" ", "\t"):
            cur += raw[i][1:]
            i += 1
        lines.append(cur)
    return lines


def parse_vcard(data) -> list:
    text = decode_text(data) if isinstance(data, bytes) else data
    if len(text) > MAX_BYTES * 2:
        raise ImportProblem("That file is bigger than 5 MB.")
    recs, cur, n = [], None, 0
    for line in _vcard_lines(text):
        up = line.strip().upper()
        if up == "BEGIN:VCARD":
            cur = {"fn": "", "n": "", "emails": [], "tel": [], "org": "", "title": "", "urls": [],
                   "adr": [], "cats": [], "note": ""}
            n += 1
            continue
        if up == "END:VCARD":
            if cur is not None and len(recs) < MAX_ROWS:
                recs.append(_vcard_record(cur, n))
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        parts = head.split(";")
        prop = parts[0].split(".")[-1].upper()
        if prop in ("PHOTO", "LOGO", "SOUND", "KEY", "AGENT"):
            continue
        params = {}
        for p in parts[1:]:
            k, eq, v = p.partition("=")
            params.setdefault(k.upper() if eq else "TYPE", []).append((v if eq else k).strip('"'))
        qp = ("ENCODING" in params and params["ENCODING"][0].upper() == "QUOTED-PRINTABLE") or \
            "QUOTED-PRINTABLE" in [x.upper() for x in params.get("TYPE", [])]
        if qp:
            value = _qp_decode(value, (params.get("CHARSET") or ["utf-8"])[0])
        if prop == "FN":
            cur["fn"] = _vc_unescape(value).strip()
        elif prop == "N":
            f = _vc_split(value, ";") + [""] * 5
            cur["n"] = " ".join(x for x in (f[3], f[1], f[2], f[0], f[4]) if x)
        elif prop == "EMAIL":
            cur["emails"] += emails_in(_vc_unescape(value))
        elif prop == "TEL":
            cur["tel"].append(_vc_unescape(value).replace("tel:", "").strip())
        elif prop == "ORG":
            cur["org"] = cur["org"] or _vc_split(value, ";")[0]
        elif prop == "TITLE":
            cur["title"] = _vc_unescape(value).strip()
        elif prop == "URL":
            cur["urls"].append(_vc_unescape(value).strip())
        elif prop == "ADR":
            f = _vc_split(value, ";") + [""] * 7
            cur["adr"].append(_join([f[3], f[6]]) if (f[3] or f[6]) else _join([f[2]]))
        elif prop == "CATEGORIES":
            cur["cats"] += _vc_split(value, ",")
        elif prop == "NOTE":
            cur["note"] = _vc_unescape(value).strip()
    if not recs:
        raise ImportProblem("No contacts were found in that file. It should be a .vcf (vCard) file.")
    return recs


def _vcard_record(c, n):
    return clean_record({"name": c["fn"] or c["n"], "emails": list(dict.fromkeys(c["emails"])),
                         "phone": _join(c["tel"], " / "), "org_name": c["org"], "job_title": c["title"],
                         "links": "\n".join(_link(u) for u in c["urls"]),
                         "location": next((a for a in c["adr"] if a), ""),
                         "tags": ", ".join(c["cats"]), "notes": c["note"], "row": n})


# --- projects --------------------------------------------------------------------------------
_STAGE_WORDS = {
    "open": "open", "nieuw": "open", "new": "open", "lead": "open", "aanvraag": "open",
    "talking": "talking", "in gesprek": "talking", "gesprek": "talking", "in conversation": "talking",
    "contact": "talking", "negotiation": "talking", "onderhandeling": "talking", "offerte": "talking",
    "waiting": "waiting", "waiting on them": "waiting", "wachten": "waiting", "wacht": "waiting",
    "wachten op hen": "waiting", "wachten op reactie": "waiting", "wachtend": "waiting",
    "on hold": "waiting", "in de wacht": "waiting",
    "active": "active", "actief": "active", "lopend": "active", "in uitvoering": "active",
    "in progress": "active", "onderhanden": "active",
    "closed": "closed", "gesloten": "closed", "afgerond": "closed", "afgesloten": "closed",
    "done": "closed", "won": "closed", "lost": "closed", "gewonnen": "closed", "verloren": "closed",
}
_OUTCOME_WORDS = {"won": "won", "gewonnen": "won", "win": "won", "lost": "lost", "verloren": "lost",
                  "not now": "not_now", "niet nu": "not_now", "later": "not_now", "someday": "not_now",
                  "not_now": "not_now", "uitgesteld": "not_now"}


def parse_stage(text):
    return _STAGE_WORDS.get(norm(text), "open")


def parse_outcome(text):
    return _OUTCOME_WORDS.get(norm(text), "")


def parse_due(text):
    """YYYY-MM-DD, or day-first dates (31-12-2026, 31/12/2026); anything else is blank."""
    t = (text or "").strip()[:19]
    for rx, order in ((r"^(\d{4})-(\d{1,2})-(\d{1,2})", "ymd"), (r"^(\d{4})/(\d{1,2})/(\d{1,2})", "ymd"),
                      (r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", "dmy")):
        m = re.match(rx, t)
        if m:
            a, b, c = (int(x) for x in m.groups())
            y, mo, d = (a, b, c) if order == "ymd" else (c, b, a)
            try:
                return date(y, mo, d).isoformat()
            except ValueError:
                return ""
    return ""


def project_records(table: Table, mapping):
    recs = []
    for row_no, row in enumerate(table.rows):
        vals = _values(row, mapping)

        def one(k):
            return (vals.get(k) or [""])[0]
        stage = parse_stage(one("stage"))
        outcome = projects_mod.fix_outcome(
            stage, parse_outcome(one("outcome")) or (parse_outcome(one("stage")) if stage == "closed" else ""))
        rec = projects_mod.clean({"title": one("title"), "org_name": one("org_name"),
                                  "next_step": one("next_step"), "notes": "\n".join(vals.get("notes", [])),
                                  "due": parse_due(one("due"))})
        rec.update(stage=stage, outcome=outcome, row=row_no + 2,
                   contact_email=(emails_in(one("contact_email")) or [""])[0],
                   contact_name=" ".join(one("contact_name").split())[:320])
        recs.append(rec)
    return recs


def project_skip_reason(rec):
    return "" if rec.get("title") else "no title"
