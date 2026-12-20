"""Import pages (slice 37): Contacts > Import. Every way in ends in the same preview-then-confirm
step. Registered from create_app; every route reaches data only through TenantScope."""

import json
import logging
import re
from urllib.parse import quote

from fastapi import Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse, Response

from . import carddav, export, googlepeople, importer, msauth, security
from .importscope import ImportLimitReached

log = logging.getLogger("mailroom.import")

SOURCES = ("Google Contacts", "Outlook", "LinkedIn connections", "HubSpot", "Pipedrive")


def register(app, *, scope_for, render, settings, google, dav_transport):
    redirect_uri = settings.base_url + "/import/google/callback"

    def page(request, scope, template="import.html", status=200, **ctx):
        return render(request, template, user=scope.user, status=status, **ctx)

    def landing(request, scope, error="", **ctx):
        return page(request, scope, accounts=scope.contact_accounts(), runs=scope.import_runs(),
                    google_on=google is not None, error=error, presets=carddav.PRESETS, **ctx,
                    max_mb=importer.MAX_BYTES // (1024 * 1024), max_rows=importer.MAX_ROWS,
                    sources=SOURCES)

    def to_preview(scope, kind, label, records, no_replace=False):
        records, combined = importer.dedupe_in_file(records) if kind == "contacts" else (records, 0)
        token = scope.create_draft(kind=kind, label=label, records=records, no_replace=no_replace, combined=combined)
        return RedirectResponse(f"/import/{token}", status_code=303)

    async def read_upload(upload: UploadFile):
        data = await upload.read(importer.MAX_BYTES + 1)
        if len(data) > importer.MAX_BYTES:
            raise importer.ImportProblem("That file is bigger than 5 MB. Split it or remove columns "
                                         "you do not need.")
        return upload.filename or "file", data

    @app.get("/contacts/import")
    def import_page(request: Request, scope=Depends(scope_for)):
        return landing(request, scope)

    @app.get("/import")
    def import_alias():
        return RedirectResponse("/contacts/import", status_code=303)

    # --- a file: CSV, Excel ---------------------------------------------------------------
    @app.post("/import/file")
    async def import_file(request: Request, file: UploadFile = File(...), kind: str = Form("contacts"),
                          scope=Depends(scope_for)):
        kind = "projects" if kind == "projects" else "contacts"
        try:
            name, data = await read_upload(file)
            if name.lower().endswith(".xlsx") or data[:2] == b"PK":
                sheets, problem = [], None
                for i, sname in enumerate(importer.xlsx_sheets(data)[:10]):
                    try:                              # an empty sheet is skipped, not fatal
                        t = importer.read_xlsx(data, name, i)
                    except importer.ImportProblem as e:
                        problem = e
                        continue
                    sheets.append({"name": sname, "headers": t.headers, "rows": t.rows,
                                   "preset": t.preset})
                if not sheets:
                    raise problem or importer.ImportProblem("That spreadsheet has no rows to import.")
            else:
                first = importer.read_table(name, data)
                sheets = [{"name": first.label, "headers": first.headers, "rows": first.rows,
                           "preset": first.preset}]
        except importer.ImportProblem as e:
            return landing(request, scope, error=str(e))
        except Exception:
            log.warning("import file failed error_type=unreadable")
            return landing(request, scope, error="That file could not be read. Is it a .csv or .xlsx "
                                                 "file?")
        guess = [importer.guess_mapping(s["headers"], kind) for s in sheets]
        token = scope.create_draft(kind=kind, label=name, stage="map", headers=[s["name"] for s in sheets],
                                   rows=sheets, mapping=guess)
        log.info("import file read rows=%d", sum(len(s["rows"]) for s in sheets))
        return RedirectResponse(f"/import/{token}", status_code=303)

    @app.post("/import/vcard")
    async def import_vcard(request: Request, file: UploadFile = File(...), scope=Depends(scope_for)):
        try:
            name, data = await read_upload(file)
            records = importer.parse_vcard(data)
        except importer.ImportProblem as e:
            return landing(request, scope, error=str(e))
        return to_preview(scope, "contacts", name[:120], records)

    @app.post("/import/paste")
    def import_paste(request: Request, text: str = Form(""), scope=Depends(scope_for)):
        try:
            records = importer.parse_paste(text)
        except importer.ImportProblem as e:
            return landing(request, scope, error=str(e))
        return to_preview(scope, "contacts", "a pasted list", records)

    # --- mapping ---------------------------------------------------------------------------
    def sheet_of(d, wanted=None):
        sheets = json.loads(d.rows_json)
        i = wanted if isinstance(wanted, int) and 0 <= wanted < len(sheets) else 0
        return sheets, i

    @app.get("/import/{token}")
    def import_draft(request: Request, token: str, sheet: int = 0, scope=Depends(scope_for)):
        d = scope.draft(token)
        if d.stage == "map":
            sheets, i = sheet_of(d, sheet)
            fields = importer.CONTACT_FIELDS if d.kind == "contacts" else importer.PROJECT_FIELDS
            guess = json.loads(d.mapping_json)[i]
            s = sheets[i]
            return page(request, scope, "import_map.html", d=d, token=token, sheets=sheets, sheet=i,
                        headers=s["headers"], sample=s["rows"][:3], n_rows=len(s["rows"]), guess=guess,
                        preset=s.get("preset", ""), fields=fields, labels=importer.FIELD_LABELS)
        return preview(request, scope, d, token)

    @app.post("/import/{token}/map")
    async def import_map(request: Request, token: str, scope=Depends(scope_for)):
        d = scope.draft(token)
        form = await request.form()
        if d.stage != "map":
            return RedirectResponse(f"/import/{token}", status_code=303)
        try:
            i = int(form.get("sheet", "0"))
        except ValueError:
            i = 0
        sheets, i = sheet_of(d, i)
        s = sheets[i]
        allowed = {f for f, _ in (importer.CONTACT_FIELDS if d.kind == "contacts"
                                  else importer.PROJECT_FIELDS)}
        mapping = []
        for c in range(len(s["headers"])):
            v = str(form.get(f"col_{c}", ""))
            mapping.append(v if v in allowed else "")
        table = importer.Table(s["headers"], s["rows"], d.source_label)
        combined = 0
        if d.kind == "projects":
            records = importer.project_records(table, mapping)
            if "title" not in mapping:
                return page(request, scope, "import_map.html", status=400, d=d, token=token, sheets=sheets,
                            sheet=i, headers=s["headers"], sample=s["rows"][:3], n_rows=len(s["rows"]),
                            guess=mapping, preset=s.get("preset", ""), fields=importer.PROJECT_FIELDS,
                            labels=importer.FIELD_LABELS, error="Choose which column holds the opportunity title.")
        else:
            records = importer.contact_records(table, mapping)
            if not ({"email", "name", "first_name", "last_name"} & set(mapping)):
                return page(request, scope, "import_map.html", status=400, d=d, token=token, sheets=sheets,
                            sheet=i, headers=s["headers"], sample=s["rows"][:3], n_rows=len(s["rows"]),
                            guess=mapping, preset=s.get("preset", ""), fields=importer.CONTACT_FIELDS,
                            labels=importer.FIELD_LABELS, error="Choose at least a name or an email column.")
            records, combined = importer.dedupe_in_file(records)
        label = d.source_label + (f" ({s['name']})" if len(sheets) > 1 else "")
        d.source_label = label[:200]
        scope.draft_to_preview(d, records, combined)
        return RedirectResponse(f"/import/{token}", status_code=303)

    # --- preview and confirm ---------------------------------------------------------------
    SHOW = 300

    def preview(request, scope, d, token, error=""):
        records = json.loads(d.records_json)
        plan = scope.import_plan(records, d.kind)
        try:
            combined = int(((json.loads(d.rows_json or "[]") or [{}])[0] or {}).get("combined", 0)) if d.stage == "preview" else 0
        except (ValueError, TypeError, AttributeError, IndexError):
            combined = 0
        counts = {"new": 0, "match": 0, "maybe": 0, "skip": 0}
        for p in plan:
            counts[p["status"]] += 1
        reasons = {}
        for p in plan:
            if p["status"] == "skip":
                reasons[p["reason"]] = reasons.get(p["reason"], 0) + 1
        cands = scope.contacts_by_id({c for p in plan for c in ([p["contact_id"]] if p["contact_id"] else [])
                                      + p["candidates"]})
        fill_fields = sorted({f for p in plan if p["status"] in ("match", "maybe") for f, has in p["fills"]
                              if has})
        return page(request, scope, "import_preview.html", status=400 if error else 200, d=d, token=token,
                    records=records[:SHOW], plan=plan[:SHOW], n_more=max(0, len(records) - SHOW),
                    counts=counts, combined=combined, reasons=reasons, cands=cands, labels=importer.FIELD_LABELS,
                    replace_fields=fill_fields, stage_names=importer.projects_mod.STAGE_NAMES,
                    error=error)

    @app.post("/import/{token}/confirm")
    async def import_confirm(request: Request, token: str, scope=Depends(scope_for)):
        d = scope.draft(token)
        if d.stage != "preview":
            return RedirectResponse(f"/import/{token}", status_code=303)
        form = await request.form()
        n = len(json.loads(d.records_json))
        shown = min(n, SHOW)
        ticked = {int(v) for v in form.getlist("keep") if str(v).isdigit()}
        keep = {i for i in range(n) if i >= shown or i in ticked}
        decisions = {}
        for k, v in form.multi_items():
            m = re.fullmatch(r"decide_(\d+)", k)
            if m and v in ("merge", "keep", "skip"):
                decisions[int(m.group(1))] = v
        replace = [str(v) for v in form.getlist("replace")]
        try:
            run = scope.apply_import(d, keep, decisions, replace)
        except ImportLimitReached:
            return preview(request, scope, scope.draft(token), token,
                           error=f"You can do {importer.MAX_PER_DAY} imports a day. Try again tomorrow.")
        log.info("import done new=%d filled=%d skipped=%d", run.n_new, run.n_filled, run.n_skipped)
        return RedirectResponse(("/projects" if run.kind == "projects" else "/contacts")
                                + f"?imported={run.id}", status_code=303)

    @app.post("/import/{token}/cancel")
    def import_cancel(token: str, scope=Depends(scope_for)):
        scope.delete_draft(token)
        return RedirectResponse("/contacts/import", status_code=303)

    @app.post("/import/runs/{run_id}/undo")
    def import_undo(run_id: int, scope=Depends(scope_for)):
        run = scope.undo_import(run_id)
        return RedirectResponse(f"/settings?page=contacts&undone={run.id}", status_code=303)

    # --- CardDAV (read-only) -----------------------------------------------------------------
    def dav_records(url, user, password):
        return carddav.import_records(url, user, password, settings.allow_private_hosts, dav_transport)

    def dav_form(request, scope, error="", account=None, preset="", status=200):
        return page(request, scope, "import_carddav.html", status=status, error=error, account=account,
                    preset=preset, presets=carddav.PRESETS)

    @app.get("/import/carddav/new")
    def carddav_new(request: Request, preset: str = "", scope=Depends(scope_for)):
        return dav_form(request, scope, preset=preset if preset in carddav.PRESETS else "")

    @app.post("/import/carddav")
    def carddav_create(request: Request, preset: str = Form(""), label: str = Form(""),
                       url: str = Form(""), username: str = Form(""), password: str = Form(""),
                       scope=Depends(scope_for)):
        if preset in carddav.PRESETS:
            url = url.strip() or carddav.PRESETS[preset][1]
            label = label.strip() or carddav.PRESETS[preset][0]
        username, password = username.strip(), password.strip()
        if not (url.strip() and username and password):
            return dav_form(request, scope, "Fill in the server, the user name and the app password.",
                            preset=preset, status=400)
        try:
            records = dav_records(url.strip(), username, password)
        except (carddav.DavError, importer.ImportProblem) as e:
            return dav_form(request, scope, str(e), preset=preset, status=400)
        acct = scope.save_contact_account(label=label.strip() or "Contacts", url=url.strip(),
                                          username=username, password=password)
        scope.note_account_result(acct)
        return to_preview(scope, "contacts", acct.label, records)

    @app.get("/import/accounts/{account_id}")
    def carddav_edit_form(request: Request, account_id: int, scope=Depends(scope_for)):
        return dav_form(request, scope, account=scope.contact_account(account_id))

    @app.post("/import/accounts/{account_id}")
    def carddav_update(request: Request, account_id: int, label: str = Form(""), url: str = Form(""),
                       username: str = Form(""), password: str = Form(""), scope=Depends(scope_for)):
        a = scope.contact_account(account_id)
        acct = scope.save_contact_account(label=label.strip() or a.label, url=url.strip() or a.url,
                                          username=username.strip() or a.username,
                                          password=password.strip(), account_id=a.id)
        return RedirectResponse("/contacts/import", status_code=303)

    @app.post("/import/accounts/{account_id}/again")
    def carddav_again(request: Request, account_id: int, scope=Depends(scope_for)):
        a = scope.contact_account(account_id)
        try:
            records = dav_records(a.url, a.username, scope.contact_account_password(a))
        except (carddav.DavError, importer.ImportProblem) as e:
            scope.note_account_result(a, e)
            return landing(request, scope, error=str(e))
        except security.DecryptError:
            return landing(request, scope, error="Type the app password again (Edit).")
        scope.note_account_result(a)
        return to_preview(scope, "contacts", a.label, records, no_replace=True)

    @app.post("/import/accounts/{account_id}/delete")
    def carddav_delete(account_id: int, scope=Depends(scope_for)):
        scope.delete_contact_account(account_id)
        return RedirectResponse("/contacts/import", status_code=303)

    # --- Google Contacts (hidden until configured) ---------------------------------------------
    @app.post("/import/google/start")
    def google_start(request: Request, scope=Depends(scope_for)):
        if google is None:
            return landing(request, scope, error="Google Contacts is not switched on here.")
        from .tenant import GOOGLE_STATE
        verifier, challenge = msauth.pkce_pair()
        state = scope.start_oauth(verifier, GOOGLE_STATE)
        return RedirectResponse(google.authorize_url(state, challenge, redirect_uri), status_code=303)

    @app.get("/import/google/callback")
    def google_callback(request: Request, code: str = "", state: str = "", error: str = "",
                        scope=Depends(scope_for)):
        pending = scope.finish_oauth(state, google=True) if google is not None else None
        if pending is None:
            return landing(request, scope, error="This Google sign-in has expired or was already used. "
                                                 "Start again.")
        if error or not code:
            return landing(request, scope, error="Google sign-in was cancelled. Nothing was imported.")
        try:
            token = google.access_token(code, pending[0], redirect_uri)
            records = googlepeople.records(google.connections(token))
        except (googlepeople.GoogleError, importer.ImportProblem) as e:
            return landing(request, scope, error=str(e))
        return to_preview(scope, "contacts", "Google Contacts", records)

    # --- moving out: export contacts ---------------------------------------------------------
    @app.get("/contacts/export.csv")
    def contacts_csv(scope=Depends(scope_for)):
        text = export.contacts_csv(scope.contact_book())
        return Response("﻿" + text, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="mailroom-contacts.csv"'})

    @app.get("/contacts/export.vcf")
    def contacts_vcf(scope=Depends(scope_for)):
        return Response(export.contacts_vcf(scope.contact_book()), media_type="text/vcard; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="mailroom-contacts.vcf"'})
