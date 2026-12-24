"""The web app: pages, forms, and the plumbing that protects them."""

import hmac
import json
import logging
import smtplib
import re
import secrets
import time
from datetime import timedelta
from fastapi.responses import Response
from urllib.parse import unquote
from urllib.parse import quote, urlencode
from pathlib import Path

from jinja2 import pass_context
from markupsafe import Markup
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import donate, domainlookup, release as release_mod, welcome as welcome_mod, intake as intake_mod, tags as tags_mod, categories as categories_mod, importer as importer_mod, googlepeople, googlelogin, importroutes, syncapi, tokens as tokens_mod, conversations, admin, alerts, auth, beta, demo as demo_mod, ending, classify, export, contacts as contacts_mod, projects as projects_mod, morning, payments, msauth, providers, imap_client, sender, timeago, today, carbon, carbon_crm, carbon_pipeline, googlemail
from .config import Settings, load_settings
from .mailer import ConsoleMailer
from .db import init_db, make_engine, make_session_factory
from .models import utcnow
from . import security, datefmt, crypto, supportview, linkify as linkify_mod
from .security import SecretBox, csrf_ok, csrf_token_for, hash_token, new_token
from . import prefs as prefs_mod, words as words_mod
from .tenant import MailboxLimitReached, TenantScope

log = logging.getLogger("mailroom_web.app")
HERE = Path(__file__).parent
CSRF_COOKIE = "mr_csrf"
WAITLIST_PATH = "/waitlist/invite"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


class LoginRequired(Exception):
    pass


class Locked(Exception):
    pass


def legal_limits(settings: Settings) -> dict:
    """The numbers the legal pages quote, from the real settings. The website's privacy page
    (docs/site/build.py SITE_LIMITS) must equal these for the default settings (tests/test_legal.py)."""
    return dict(retention_months=round(settings.retention_days / 30.4), backup_days=settings.backup_days,
                ai_limit=settings.ai_monthly_limit, mailbox_limit=settings.mailbox_limit,
                session_days=settings.session_days, link_life=auth.link_life(settings.magic_link_minutes))


def ai_text_limits(settings: Settings) -> dict:
    """The numbers "How Mailroom uses AI" quotes (slice 65), from the real settings and code. The website's copy
    (docs/site/build.py AI_LIMITS) must equal these for the default settings (tests/test_ai_page.py)."""
    from . import ai as ai_mod, aisort
    return dict(ai_limit=settings.ai_monthly_limit, ai_sort_limit=settings.ai_sort_monthly_limit,
                ai_sort_daily=aisort.DAILY_CAP, preview_chars=aisort.PREVIEW_MAX, draft_chars=ai_mod.MAX_CHARS,
                own_drafts_minute=ai_mod.OWN_DRAFTS_PER_MINUTE)


def create_app(settings: Settings | None = None, *, mailer=None,
               connection_tester=None, imap_connect=None, ms_client=None,
               ai_client=None, google_client=None, dav_transport=None, own_ai_http=None,
               google_login_http=None, lookup_http=None, google_mail_client=None) -> FastAPI:
    settings = settings or load_settings()
    from .mailer import make_mailer
    engine = make_engine(settings.database_url)
    kek = crypto.load_kek(settings)          # slice 67: refuses to start without the key file (or ALLOW_DEV_KEK)
    init_db(engine, kek=kek)
    with engine.connect() as conn:           # refuse a key file that did not wrap the keys already in this database
        crypto.verify_kek(conn, kek)
    session_factory = make_session_factory(engine, kek)
    secretbox = SecretBox(settings.secret_key)
    mailer = mailer or make_mailer(settings)
    connection_tester = connection_tester or (
        lambda params: imap_client.test_connection(params, settings.allow_private_hosts))
    from . import ai as ai_mod, sync
    ai = ai_client or (ai_mod.AnthropicClient(settings) if settings.ai_configured else None)
    ms = ms_client or (msauth.MsClient(settings) if settings.ms_configured else None)
    google = google_client or (googlepeople.GoogleClient(settings) if settings.google_configured and settings.google_contacts else None)
    glogin = googlelogin.GoogleLogin(settings, google_login_http) if settings.google_configured and settings.google_login else None
    gmail = (google_mail_client or googlemail.GoogleMail(settings)) if settings.google_mail_on else None
    imap_connect = imap_connect or sync.real_connect(settings)
    ai_available_global = ai is not None
    ai_limiter = ai_mod.RateLimiter()
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.add_extension(words_mod.WordsExtension)
    templates.env.template_class = release_mod.StampedTemplate      # CSS/JS links carry ?v=<release>

    @pass_context
    def _w(context, text):
        """Fixed template text in the signed-in user's own words (slice 64); identity until they set some."""
        rw = context.get("_words")
        return Markup(rw.text(text) if rw is not None else text)

    templates.env.globals["failure_reason"] = sender.failure_reason
    templates.env.globals["W"] = _w

    @pass_context
    def _l(context, text):
        rw = context.get("_words")
        return rw.lit(text) if rw is not None else text

    templates.env.globals["L"] = _l
    templates.env.filters["mbproblem"] = lambda m: providers.plain_sync_error(m.last_error, m.imap_host)   # b3
    templates.env.filters["ago"] = lambda when: timeago.ago(when, utcnow())
    templates.env.filters["correction_label"] = lambda key: (
        "this one message" if (key or "").startswith("#") else
        f"everything from {key}" if (key or "").startswith("@") else key)
    templates.env.filters["fromjson"] = lambda text: json.loads(text or "{}")
    templates.env.filters["initials"] = lambda name: "".join(
        w[0] for w in re.findall(r"[^\W_]+", name or "")[:2]).upper() or "?"

    @pass_context
    def _when(context, when, with_time=True):
        """The Mac's date wording in the signed-in user's time zone (slice 63); templates pass `tz` through render()."""
        return datefmt.fmt(when, utcnow(), context.get("tz") or "UTC", with_time)

    @pass_context
    def _full(context, when):
        return datefmt.full(when, context.get("tz") or "UTC")

    templates.env.filters["full"] = _full
    templates.env.filters["linkify"] = linkify_mod.linkify
    templates.env.filters["stamp"] = _when        # kept name: older templates use it
    templates.env.filters["when"] = _when
    templates.env.filters["day"] = pass_context(lambda context, when: _when(context, when, False))
    templates.env.filters["waiting_days"] = lambda days: conversations.waiting_text(days)

    # --- dependencies ------------------------------------------------------
    def get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    async def csrf_protect(request: Request):
        """Runs on every route; every state-changing request must carry a
        token that matches the visitor's csrf cookie."""
        if request.method not in UNSAFE:
            return
        if request.url.path.startswith("/api/v1/"):
            return          # bearer-token API: no cookie is involved, the token is its authentication
        if request.method == "POST" and intake_mod.POST_RE.fullmatch(request.url.path):
            # The intake form: a guest with no cookie posts it; the private link token (and a honeypot, a
            # per-IP limit and the flood guard in the route) is its authentication. Refuse a big body unread.
            declared = request.headers.get("content-length", "")
            if not (declared.isascii() and declared.isdecimal()) or int(declared) > intake_mod.MAX_BODY:
                raise HTTPException(413, "That is too large.")
            return
        if request.url.path == payments.WEBHOOK_PATH:
            return          # the one exception: a server calls it; the HMAC signature is its authentication
        if request.method == "POST" and request.url.path == WAITLIST_PATH:
            # site/join.php calls this from its server (no cookie). It can only mail a beta invite to an
            # address that has none yet, under a daily cap: nothing to steal, so no token. Tiny body only.
            declared = request.headers.get("content-length", "")
            if not (declared.isascii() and declared.isdecimal()) or int(declared) > beta.WAITLIST_MAX_BODY:
                raise HTTPException(413, "That is too large.")
            return
        if request.headers.get("content-type", "").startswith("multipart/"):
            # An upload is a small screenshot, or an import file (5 MB): refuse a bigger one before it
            # is read at all.
            cap = (importer_mod.MAX_BYTES + 64 * 1024 if request.url.path in ("/import/file", "/import/vcard")
                   else beta.MAX_REQUEST_BYTES)
            declared = request.headers.get("content-length", "")
            if not (declared.isascii() and declared.isdecimal()) or int(declared) > cap:
                raise HTTPException(413, "That upload is too large.")
        if request.url.path.startswith(("/m/api/categor", "/m/api/category-", "/m/api/tags", "/m/api/tag-edits/",
                                        "/m/api/contact-fields")):
            declared = request.headers.get("content-length", "")      # category, tag and field forms are tiny
            if not (declared.isascii() and declared.isdecimal()) or int(declared) > categories_mod.MAX_REQUEST_BYTES:
                raise HTTPException(413, "That request is too large.")
        form = await request.form()
        try:         # what was typed, so a refused Settings form can show it again (b2); never logged
            request.state.typed = {}
            for k, v in form.multi_items():
                if isinstance(v, str):
                    request.state.typed.setdefault(k, []).append(v[:4000])
        except Exception:
            request.state.typed = {}
        submitted = form.get("csrf_token") or request.headers.get("x-csrf-token")
        if not csrf_ok(settings.secret_key, request.cookies.get(CSRF_COOKIE), submitted):
            raise HTTPException(403, "Your form expired. Go back, reload the page and try again.")

    # Until the account is paid (or has an invite code) only these pages work.
    FREE_PREFIXES = ("/unlock", "/logout", "/health", "/login", "/join", "/auth/", "/privacy", "/terms",
                     "/subprocessors", "/dpa", "/security", "/data", "/webhooks/", "/help", "/unsubscribe", "/admin",
                     "/feedback", "/checkin", "/hi", "/waitlist", "/buy", "/kelp-can-try")

    def paywall(request: Request, db=Depends(get_db)):
        if not settings.payment_required:
            return
        path = request.url.path
        if any(path == f or path.startswith(f.rstrip("/") + "/") for f in FREE_PREFIXES):
            return
        user = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
        if user is not None and not payments.is_unlocked(db, settings, user):
            raise Locked()

    # A demo visitor may look around, press Later / Done / piles, open and write a reply
    # (which goes nowhere), and use the CRM and the Pipeline on its own made-up people and projects.
    # Everything else is refused: no mailboxes, settings, import, export, delete, AI, contact form or admin.
    DEMO_ALLOWED = ("/", "/m/today", "/m/api/digest", "/m/api/messages/", "/m/api/pile-rules/", "/m/api/categories", "/m/api/category-rules/", "/m/api/category-edits/", "/m/api/boards", "/m/api/rules/", "/m/api/reminders/",
                    "/m/crm", "/m/api/contacts", "/m/api/people/", "/m/pipeline", "/m/api/pipeline", "/m/api/projects", "/piles/", "/messages/", "/reminders/", "/pile-rules/", "/rules/",
                    "/logout", "/health", "/static/", "/help", "/privacy", "/terms",
                    "/subprocessors", "/dpa", "/security", "/demo", "/login", "/join", "/auth/", "/unsubscribe", "/hi/", "/buy")

    def demo_guard(request: Request, db=Depends(get_db)):
        if not request.cookies.get(auth.SESSION_COOKIE):
            return
        user = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
        if user is None or not user.is_demo:
            return
        path = request.url.path
        ok = path == "/" or any(path == a.rstrip("/") or path.startswith(a if a.endswith("/") else a + "/")
                                for a in DEMO_ALLOWED if a != "/")
        if path.endswith("/ai-draft") or path.endswith("/track") or path == "/help/contact":
            ok = False
        if not ok:
            raise HTTPException(403, "This is the demo, so this part is switched off. "
                                     "The real Mailroom does this for you.")

    app = FastAPI(title="Mailroom", dependencies=[Depends(csrf_protect), Depends(paywall),
                                                  Depends(demo_guard)],
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.mailer = mailer
    def _words_for(request: Request):
        """The signed-in user's Rewriter, or None (visitors, demo, nothing set, any failure: default words)."""
        try:
            with session_factory() as wdb:
                u = auth.user_for_session(wdb, request.cookies.get(auth.SESSION_COOKIE))
                if u is None or u.is_demo:
                    return None
                rw = words_mod.Rewriter(TenantScope(wdb, u, settings, secretbox).prefs().get("words", {}))
                return rw if rw.active else None
        except Exception as e:
            log.warning("words lookup failed error_type=%s", type(e).__name__)
            return None

    @app.get("/static/m/{name}.js")
    def page_script(request: Request, name: str):
        """The page scripts, with the signed-in user's own words in their fixed text (slice 64). Same file for
        everyone who has set no words; a user with words gets a private, uncached copy."""
        path = (HERE / "static" / "m" / f"{name}.js").resolve()
        if path.parent != (HERE / "static" / "m").resolve() or not path.is_file():
            raise HTTPException(404, "Not found")
        source = path.read_text(encoding="utf-8")
        rw = _words_for(request) if request.cookies.get(auth.SESSION_COOKIE) else None
        headers = {"Cache-Control": "private, no-store", "Vary": "Cookie"} if rw else {}
        if not rw and request.query_params.get("v") and not request.query_params.get("w"):
            # b13: the same file for everyone, and its address carries the release: the browser may keep it
            headers = {"Cache-Control": "private, max-age=31536000, immutable"}
        return Response(rw.js(source) if rw else source, media_type="text/javascript", headers=headers)

    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    def current_user(request: Request, db=Depends(get_db)):
        user = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
        if (user is not None and not user.is_demo and request.method == "GET"
                and not request.url.path.startswith(("/static/", "/m/api/", "/health"))):
            try:          # one day of use, counted once per local calendar day (one guarded UPDATE, no query on later looks)
                with session_factory() as cdb:         # its own short transaction: it never waits on this request's
                    donate.count_day(cdb, user, _tz_of(request, user))
            except Exception as e:
                log.warning("day count failed error_type=%s", type(e).__name__)
        return user

    def require_user(user=Depends(current_user)):
        if user is None:
            raise LoginRequired()
        return user

    def scope_for(user=Depends(require_user), db=Depends(get_db)) -> TenantScope:
        scope = TenantScope(db, user, settings, secretbox)
        crypto.store_new_key(db)       # an account without a key yet: render() opens its own sessions
        scope.ms, scope.gm = ms, gmail
        scope.ai_limiter = ai_limiter
        return scope

    # --- middleware / handlers ---------------------------------------------
    @app.middleware("http")
    async def basics(request: Request, call_next):
        cookie = request.cookies.get(CSRF_COOKIE)
        fresh = None
        if not cookie:
            fresh = cookie = secrets.token_urlsafe(24)
        request.state.csrf_cookie = cookie
        path = request.url.path
        if (settings.friends_link and request.method in ("GET", "HEAD") and path != beta.FRIENDS_PATH
                and path.lower().rstrip("/") == beta.FRIENDS_PATH):
            # Any other casing or a trailing slash of the private friends link goes to the one real address.
            response = RedirectResponse(beta.FRIENDS_PATH, status_code=301)
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            return response
        response = await call_next(request)
        if fresh:
            response.set_cookie(CSRF_COOKIE, fresh, httponly=True, samesite="lax",
                                secure=settings.secure_cookies, path="/")
        h = response.headers
        if (request.url.path.startswith("/static/") and request.query_params.get("v") and response.status_code == 200
                and request.url.path.endswith((".js", ".css")) and "cache-control" not in h):
            h["Cache-Control"] = "private, max-age=31536000, immutable"       # b13: a static file with its release in the address
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        # Sign-in links carry a token in the URL: never leak it in a Referer.
        h["Referrer-Policy"] = "no-referrer"
        h["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
            "form-action 'self' https://login.microsoftonline.com https://accounts.google.com")
        if not request.url.path.startswith("/static"):
            h["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Locked)
    async def _locked(request, exc):
        return RedirectResponse("/unlock", status_code=303)

    @app.exception_handler(LoginRequired)
    async def _login_required(request, exc):
        # A deep link (a GET) comes back to itself after sign-in.
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        nxt = auth.safe_next(target) if request.method == "GET" and target != "/" else ""
        return RedirectResponse("/login" + (f"?next={quote(nxt, safe='')}" if nxt else ""),
                                status_code=303)

    def _tz_of(request, user):
        saved = (user.timezone if user is not None else "") or "UTC"
        guess = unquote(request.cookies.get("mr_tz", ""))
        return saved if saved != "UTC" else (guess if datefmt.known_zone(guess) else "UTC")

    def render(request, name, user=None, status=200, **ctx):
        ctx.update(user=user, google_login=glogin is not None, csrf_token=csrf_token_for(
            settings.secret_key, request.state.csrf_cookie),
            limit=settings.mailbox_limit, months_target=settings.history_months,
            ms_enabled=ms is not None, google_button=gmail is not None and googlemail.allowed(settings, user), demo_buy_url="/buy", demo_buy_label="Buy Mailroom",
            invite_mode=settings.signup_mode == "invite",
            support_email=settings.support_email,
            demo_enabled=settings.demo_enabled, ai_available=ai is not None, carbon_views=settings.carbon_views,
            is_admin=bool(user and user.email.lower() in settings.admin_emails))
        if user is not None and not user.is_demo and not ai_available_global:
            try:                                    # "My own AI" makes drafts available even without Mailroom's key
                with session_factory() as adb:
                    ctx["ai_available"] = TenantScope(adb, user, settings, secretbox).own_ai_active() is not None
            except Exception as e:
                log.warning("ai availability failed error_type=%s", type(e).__name__)
        # The saved zone wins. A user who never picked one has the default UTC: use the zone the browser reported
        # (cookie set by static/dates.js), and until it has, leave data-tz empty so the script uses the browser's own.
        saved = (user.timezone if user is not None else "") or "UTC"
        guess = unquote(request.cookies.get("mr_tz", ""))
        ctx["tz_saved"] = saved if saved != "UTC" else ""
        ctx["tz"] = saved if saved != "UTC" else (guess if datefmt.known_zone(guess) else "")
        ctx["nav_counts"] = {}
        ctx["nav_tabs"] = prefs_mod.tabs(prefs_mod.clean({}))
        ctx["words_projects"], ctx["words_project"] = "Pipeline", "opportunity"      # the Mac page's own words until the user picks others
        if user is not None and not ctx.get("is_error"):
            try:                                    # numbers on the tabs; a failure only hides them
                with session_factory() as ndb:
                    nscope = TenantScope(ndb, user, settings, secretbox)
                    ctx["nav_counts"] = nscope.nav_counts()
                    nboxes = nscope.mailboxes()
                    ctx["no_mailboxes"] = not nboxes
                    ctx["mailbox_problem"] = any(m.last_error for m in nboxes)      # the red dot on the gear
                    npr = nscope.prefs()
                    ctx["nav_tabs"] = prefs_mod.tabs(npr)
                    own = npr.get("words", {})
                    ctx["words_projects"] = own.get("projects") or "Pipeline"
                    ctx["words_project"] = own.get("project") or "opportunity"
                    ctx["_words"] = words_mod.Rewriter(own)
            except Exception as e:
                log.warning("nav counts failed error_type=%s", type(e).__name__)
        if user is not None and not user.is_demo and ctx.get("is_error"):
            try:                                    # error pages keep the user's words too (slice 64)
                with session_factory() as edb:
                    own = TenantScope(edb, user, settings, secretbox).prefs()
                    ctx["nav_tabs"] = prefs_mod.tabs(own)
                    ctx["_words"] = words_mod.Rewriter(own.get("words", {}))
            except Exception as e:
                log.warning("error page words failed error_type=%s", type(e).__name__)
        return templates.TemplateResponse(request, name, ctx, status_code=status)

    # b2: a refused save in Settings shows the page again with the message on top and what was typed still there.
    # JSON callers (X-CSRF-Token header or Accept: json: the page scripts) and every other path keep the JSON answer.
    SETTINGS_SECTIONS = (("/settings/intake", "form"), ("/settings/boards", "pipeline"), ("/settings/prefs", "words"),
                         ("/settings/tokens", "apps"), ("/settings/conflicts", "apps"), ("/settings/ai", "ai"),
                         ("/settings/password", "account"), ("/settings/welcome", "form"), ("/settings/support", "data"),
                         ("/settings", "morning"))
    UNTYPED = re.compile(r"pass|current|secret|key|token|csrf|again|^new$", re.I)

    async def _settings_refused(request, exc):
        path = request.url.path
        if (request.method != "POST" or exc.status_code not in (400, 409, 422) or not isinstance(exc.detail, str)
                or not (path == "/settings" or path.startswith("/settings/"))
                or request.headers.get("x-csrf-token") or "json" in request.headers.get("accept", "").lower()):
            return None
        section = next(sec for pre, sec in SETTINGS_SECTIONS if path == pre or path.startswith(pre + "/"))
        if path == "/settings/prefs" and getattr(request.state, "typed", {}).get("part") == ["rhythm"]:
            section = "morning"              # the waiting-days part of the prefs form lives on the Morning mail page
        if path == "/settings" and "timezone" in getattr(request.state, "typed", {}) and "morning_time" not in getattr(request.state, "typed", {}):
            section = "account"
        try:
            with session_factory() as db:
                user = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
                if user is None or user.is_demo:
                    return None
                scope = TenantScope(db, user, settings, secretbox)
                crypto.store_new_key(db)
                scope.ms, scope.ai_limiter = ms, ai_limiter
                typed = {k: v for k, v in getattr(request.state, "typed", {}).items() if not UNTYPED.search(k)}
                return _settings_view(request, scope, status=exc.status_code, refused=exc.detail,
                                      refused_section=section, typed=typed, typed_action=path)
        except Exception as e:
            log.warning("settings refusal page failed error_type=%s", type(e).__name__)
            return None

    # Starlette's own class, so an address that matches no route gets the same plain page.
    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request, exc):
        if isinstance(exc.detail, str) and request.cookies.get(auth.SESSION_COOKIE) and re.search(
                r"contact|opportunit|project|pipeline|crm", exc.detail, re.I) and not re.search(
                r"[“”]|: ", exc.detail):         # a line that may quote the user's own names is left as it is
            rw = _words_for(request)         # the plain error line in the user's own words (slice 64)
            if rw is not None:
                exc.detail = rw.text(exc.detail)
        refused = await _settings_refused(request, exc)
        if refused is not None:
            return refused
        if exc.status_code in (403, 404):
            # Whoever is signed in keeps the navigation (on a phone the bar is the only way around).
            user = None
            try:
                with session_factory() as db:
                    user = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
            except Exception as e:
                log.warning("error page user lookup failed error_type=%s", type(e).__name__)
            return render(request, "error.html", status=exc.status_code,
                          user=user, is_error=True, title="Not found" if exc.status_code == 404 else "Not allowed",
                          message=str(exc.detail))
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))

    # --- auth pages --------------------------------------------------------
    @app.get("/login")
    def login_page(request: Request, next: str = "", password: str = "", user=Depends(current_user)):
        if user and not user.is_demo:
            return RedirectResponse(auth.safe_next(next) or "/", status_code=303)
        # One box and one button for the email link; "Use my password" shows the password box (a GET, no script).
        return render(request, "login.html", next=auth.safe_next(next), password_mode=bool(password))

    @app.get("/join")
    def join_page(request: Request, next: str = "", code: str = "", user=Depends(current_user)):
        # "New here?": email + invite code. Posts to /login like the plain log-in form.
        if user and not user.is_demo:
            return RedirectResponse(auth.safe_next(next) or "/", status_code=303)
        return render(request, "join.html", next=auth.safe_next(next), code=code[:100],
                      waitlist_url=settings.waitlist_url)

    password_tries = intake_mod.Limiter(window=timedelta(minutes=15))

    @app.post("/login")
    def login_submit(request: Request, email: str = Form(""), next: str = Form(""),
                     invite_code: str = Form(""), form: str = Form(""), password: str = Form(""),
                     link: str = Form(""), db=Depends(get_db)):
        page = "join.html" if form == "join" else "login.html"
        extra = {"waitlist_url": settings.waitlist_url, "code": invite_code[:100]} if form == "join" else {}
        clean = auth.clean_email(email)
        if clean is None:
            return render(request, page, status=400, next=auth.safe_next(next),
                          password_mode=bool(password and not link), error="That does not look like an email address.", **extra)
        if password and not link and form != "join":       # the sign-in link button wins over a filled-in password
            ip, now = request.client.host if request.client else "?", utcnow()
            if not (password_tries.allow(("ip", ip), 30, now) and password_tries.allow(("email", hash_token(clean)), 10, now)):
                return render(request, page, status=429, next=auth.safe_next(next), email=clean, password_mode=True,
                              error="Too many tries. Wait a few minutes, or ask for a log-in link.")
            user = auth.login_with_password(db, clean, password)
            if user is None:                               # one answer for unknown, no password set and wrong
                return render(request, page, status=400, next=auth.safe_next(next), email=clean, password_mode=True,
                              error="That email address and password do not match. If you never set a password, "
                                    "ask for a log-in link instead.")
            return signed_in(db, user, next)
        browser = new_token()                    # the code works only in the browser that asked
        try:
            sent = auth.request_link(db, settings, mailer, clean, next_path=next,
                                     invite_code=invite_code, browser=browser)
        except Exception as e:
            # Never a bare 500: say what happened, keep the address typed in. No address in the log.
            detail = "" if isinstance(e, smtplib.SMTPRecipientsRefused) else str(e)[:200]
            log.error("sign-in mail failed error_type=%s smtp_code=%s detail=%s",
                      type(e).__name__, getattr(e, "smtp_code", None), detail)
            return render(request, page, status=503, next=auth.safe_next(next), email=clean, **extra,
                          error="We could not send the log-in email just now. "
                                "Please try again in a few minutes.")
        # The same page whether or not the address is known (it shows the address the visitor typed,
        # and the limit message is the same for every address).
        resp = render(request, "link_sent.html", life=auth.link_life(settings.magic_link_minutes),
                      email=clean, limited=not sent, minutes=settings.magic_link_window_minutes,
                      next=auth.safe_next(next), code_box=sent)
        if sent:
            resp.set_cookie(CODE_COOKIE, browser, max_age=auth.CODE_MINUTES * 60, httponly=True, samesite="lax",
                            secure=settings.secure_cookies, path="/auth")
        return resp

    def signed_in(db, user, next_path):
        """Start a session and go to the right first screen (shared by magic link and Google)."""
        session_token = auth.start_session(db, settings, user)
        target = auth.safe_next(next_path)
        no_mailbox = not TenantScope(db, user, settings, secretbox).mailboxes()
        # The first sign-in of a new account marks it as new (a1, a14, a15), also when its link leads to a certain page.
        if no_mailbox and not user.is_demo and (utcnow() - user.created_at).total_seconds() < 900:
            TenantScope(db, user, settings, secretbox).start_begin()
        if not target and no_mailbox:
            target = "/mailboxes/new"                  # connect a mailbox, then the Digest
        if not target:                         # the user's own start tab, at sign-in only
            start = TenantScope(db, user, settings, secretbox).prefs()["start_tab"] if not user.is_demo else "today"
            target = {"crm": "/m/crm" if "crm" in settings.carbon_views else "/contacts",
                      "pipeline": "/m/pipeline" if "pipeline" in settings.carbon_views else "/projects"}.get(start)
        resp = RedirectResponse(target or "/", status_code=303)
        resp.set_cookie(auth.SESSION_COOKIE, session_token, httponly=True,
                        samesite="lax", secure=settings.secure_cookies, path="/",
                        max_age=settings.session_days * 86400)
        return resp

    @app.get("/login/google/start")
    def google_start(request: Request, next: str = "", code: str = "", invite_code: str = ""):
        if glogin is None:
            return RedirectResponse("/login", status_code=303)
        state = secrets.token_urlsafe(32)
        verifier, challenge = googlelogin.pkce_pair()
        code = (code or invite_code).strip()
        pending = {"s": state, "v": verifier, "n": auth.safe_next(next),
                   "i": hash_token(code) if code and len(code) <= 100 else ""}
        resp = RedirectResponse(glogin.authorize_url(state, challenge), status_code=303)
        resp.set_cookie(googlelogin.COOKIE, googlelogin.pack(settings.secret_key, pending),
                        max_age=googlelogin.MAX_AGE, httponly=True, samesite="lax",
                        secure=settings.secure_cookies, path=googlelogin.COOKIE_PATH)
        return resp

    @app.get("/login/google/callback")
    def google_callback(request: Request, code: str = "", state: str = "", error: str = "",
                        db=Depends(get_db)):
        def refuse(message, status=400):
            r = render(request, "login.html", status=status, error=message)
            r.delete_cookie(googlelogin.COOKIE, path=googlelogin.COOKIE_PATH)
            return r
        # One return address, split strictly by the kind of state: a mailbox state never logs anyone in or makes an
        # account, and a login state never connects a mailbox.
        if state.startswith(googlemail.STATE_PREFIX):
            return google_mail_callback(request, code, state, error, db)
        if state.startswith(googlemail.HINT_PREFIX):
            return google_hint_callback(request, code, state, error, db)
        if glogin is None:
            return RedirectResponse("/login", status_code=303)
        ip = request.client.host if request.client else "?"
        if not ai_limiter.allow(("glogin", ip), 20, 600, time.time()):
            return refuse("Too many tries. Please wait a few minutes.", 429)
        pending = googlelogin.unpack(settings.secret_key, request.cookies.get(googlelogin.COOKIE))
        if (pending is None or not state or not code
                or not hmac.compare_digest(str(pending.get("s", "")), state)):
            if error and pending is not None:
                return refuse("Google sign-in was cancelled. You can try again or use the email link.")
            return refuse("This Google sign-in expired or was already used. Please try again.")
        try:
            raw_email = glogin.email_for(code, str(pending.get("v", "")))
        except googlelogin.GoogleLoginError as e:
            return refuse(str(e))
        email = auth.clean_email(raw_email)
        if email is None:
            return refuse("Google gave us an address we cannot use. Use the email link instead.")
        try:
            user = auth.admit(db, email, pending.get("i") or None, utcnow(),
                              allow_new=ending.load(settings) is None, exempt=settings.admin_emails,
                              invite_required=settings.signup_mode == "invite",
                              ttl_minutes=settings.magic_link_minutes)
        except auth.InviteRequired as need:
            # Google proved the address: ask for the code here (same page and ticket as the email link).
            r = render(request, "invite_only.html", ticket=need.ticket, next=pending.get("n", ""),
                       waitlist_url=settings.waitlist_url)
            r.delete_cookie(googlelogin.COOKIE, path=googlelogin.COOKIE_PATH)
            return r
        except auth.SignupClosed:
            return refuse("Mailroom is closing and no longer accepts new accounts.")
        if user is None:
            return refuse("Something went wrong. Please try again.")
        resp = signed_in(db, user, pending.get("n", ""))
        resp.delete_cookie(googlelogin.COOKIE, path=googlelogin.COOKIE_PATH)
        return resp

    @app.get("/auth/verify")
    def verify_page(request: Request, token: str = "", next: str = "", user=Depends(current_user), db=Depends(get_db)):
        # A GET never spends the link (mail scanners prefetch links); the page posts itself
        # (static/verify.js) and its button is a POST. Someone signed in as another address is asked first.
        member = user if user is not None and not user.is_demo else None
        if not auth.link_live(db, token):                 # say so at once, not after the press
            return render(request, "verify.html", status=400, token="", next=auth.safe_next(next),
                          email=auth.link_email(db, token) or "", error=LINK_GONE)
        other = member is not None and member.email != auth.link_email(db, token)
        return render(request, "verify.html", token=token, next=auth.safe_next(next),
                      signed_in_as=member.email if other else "")

    LINK_GONE = "This link has expired or was already used."
    CODE_COOKIE = "mr_code"
    code_ip = intake_mod.Limiter(window=timedelta(minutes=10))

    @app.post("/auth/code")
    def code_submit(request: Request, code: str = Form(""), email: str = Form(""), next: str = Form(""),
                    db=Depends(get_db)):
        """The 6-digit code from the sign-in mail, typed in the browser that asked for it. The browser cookie
        picks the code; nothing in this request names an account. Same answers for every address."""
        shown = auth.clean_email(email) or ""                     # only shown back, never used to find a code
        def again(error, status=400, live=True):
            r = render(request, "link_sent.html", status=status, life=auth.link_life(settings.magic_link_minutes),
                       email=shown, limited=False, minutes=settings.magic_link_window_minutes,
                       next=auth.safe_next(next), code_box=live, code_error=error)
            if not live:
                r.delete_cookie(CODE_COOKIE, path="/auth")
            return r
        ip = request.client.host if request.client else "?"
        if not code_ip.allow(ip, 30, utcnow()):
            return again("Too many tries. Wait a few minutes, then ask for a new log-in link.", 429, live=False)
        try:
            user, why = auth.consume_code(db, settings, request.cookies.get(CODE_COOKIE, ""), code,
                                          allow_new=ending.load(settings) is None, exempt=settings.admin_emails,
                                          invite_required=settings.signup_mode == "invite",
                                          ttl_minutes=settings.magic_link_minutes)
        except auth.InviteRequired as need:
            r = render(request, "invite_only.html", ticket=need.ticket, next=auth.safe_next(next),
                       waitlist_url=settings.waitlist_url)
            r.delete_cookie(CODE_COOKIE, path="/auth")
            return r
        except auth.SignupClosed:
            return render(request, "verify.html", status=400, token="",
                          error="Mailroom is closing and no longer accepts new accounts.")
        if user is None:
            if why == "code":
                return again("That code did not work. Check it and try again.")
            if why == "tries":
                return again("Too many wrong codes. Ask for a new log-in link.", live=False)
            return again("This code has expired or was already used. Ask for a new log-in link.", live=False)
        resp = signed_in(db, user, next)
        resp.delete_cookie(CODE_COOKIE, path="/auth")
        return resp

    @app.post("/auth/verify")
    def verify_submit(request: Request, token: str = Form(""), next: str = Form(""),
                      db=Depends(get_db)):
        try:
            user = auth.consume_link(db, token, allow_new=ending.load(settings) is None,
                                     exempt=settings.admin_emails,
                                     invite_required=settings.signup_mode == "invite",
                                     ttl_minutes=settings.magic_link_minutes)
        except auth.InviteRequired as need:
            # The address is proven: ask for the code here instead of a dead end (no second mail).
            auth.drop_codes(db, request.cookies.get(CODE_COOKIE, ""))
            return render(request, "invite_only.html", ticket=need.ticket, next=auth.safe_next(next),
                          waitlist_url=settings.waitlist_url)
        except auth.SignupClosed:
            return render(request, "verify.html", status=400, token="",
                          error="Mailroom is closing and no longer accepts new accounts.")
        if user is None:
            return render(request, "verify.html", status=400, token="",
                          error=LINK_GONE)
        auth.drop_codes(db, request.cookies.get(CODE_COOKIE, ""))
        return signed_in(db, user, next)

    INVITE_GONE = ("This link has expired or was already used. Your place is saved for the address "
                   "it was sent to: ask for a log-in link and you are in.")

    @app.get("/auth/welcome")
    def welcome_page(request: Request, token: str = "", user=Depends(current_user), db=Depends(get_db)):
        """The one-click link of an invite mail. This GET spends nothing (mail scanners prefetch links): the page
        posts itself (static/welcome.js). Someone signed in as another address is asked first, never switched."""
        member = user if user is not None and not user.is_demo else None
        if member is not None and member.email == auth.invite_link_email(db, token):
            return RedirectResponse("/", status_code=303)
        if not auth.invite_link_live(db, token):
            return render(request, "welcome.html", status=400, token="", error=INVITE_GONE,
                          email=auth.invite_link_email(db, token) or "")
        return render(request, "welcome.html", token=token, signed_in_as=member.email if member else "")

    @app.post("/auth/welcome")
    def welcome_submit(request: Request, token: str = Form(""), db=Depends(get_db)):
        try:
            user = auth.consume_invite_link(db, token, allow_new=ending.load(settings) is None,
                                            exempt=settings.admin_emails,
                                            invite_required=settings.signup_mode == "invite",
                                            ttl_minutes=settings.magic_link_minutes)
        except auth.InviteRequired as need:          # the invite itself was spent elsewhere
            return render(request, "invite_only.html", ticket=need.ticket, next="",
                          waitlist_url=settings.waitlist_url)
        except auth.SignupClosed:
            return render(request, "welcome.html", status=400, token="",
                          error="Mailroom is closing and no longer accepts new accounts.")
        if user is None:
            return render(request, "welcome.html", status=400, token="", error=INVITE_GONE,
                          email=auth.invite_link_email(db, token) or "")
        return signed_in(db, user, "")

    invite_ip = intake_mod.Limiter()

    @app.post("/auth/invite")
    def invite_submit(request: Request, ticket: str = Form(""), invite_code: str = Form(""),
                      next: str = Form(""), db=Depends(get_db)):
        """The code typed on the confirm page. The ticket (made when the sign-in link was spent) fixes
        the address; nothing in this request can name one."""
        def again(error, status=400, live=True):
            return render(request, "invite_only.html", status=status, ticket=ticket if live else "",
                          next=auth.safe_next(next), error=error, waitlist_url=settings.waitlist_url)
        ip = request.client.host if request.client else "?"
        if not invite_ip.allow(ip, 20, utcnow()):
            raise HTTPException(429, "Too many tries. Wait a few minutes.", headers={"Retry-After": "600"})
        user, why = auth.redeem_ticket(db, ticket, invite_code, allow_new=ending.load(settings) is None,
                                       exempt=settings.admin_emails)
        if user is None:
            if why == "code":
                return again("That start key did not work. Check it and try again, or ask for a new one.")
            if why == "tries":
                return again("Too many wrong tries. Ask for a new log-in link.", live=False)
            if why == "closed":
                return render(request, "verify.html", status=400, token="",
                              error="Mailroom is closing and no longer accepts new accounts.")
            return render(request, "verify.html", status=400, token="",
                          error="This page has expired. Ask for a new log-in link.")
        return signed_in(db, user, next)

    # --- the try-it demo ---------------------------------------------------
    @app.get("/demo")
    def demo_page(request: Request, user=Depends(current_user)):
        if not settings.demo_enabled:
            raise HTTPException(404, "Not found")
        return render(request, "demo.html", user=user)

    @app.post("/demo/start")
    def demo_start(request: Request, db=Depends(get_db)):
        if not settings.demo_enabled:
            raise HTTPException(404, "Not found")
        if ending.load(settings) is not None:
            raise HTTPException(404, "Not found")          # the service is closing
        have = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
        if have is not None:                               # already in: keep that account
            return RedirectResponse("/", status_code=303)
        du = demo_mod.create(db, utcnow(), settings.demo_max)
        if du is None:
            return render(request, "demo.html", status=503, user=None,
                          error="The demo is busy right now. Please try again in a few minutes.")
        TenantScope(db, du, settings, secretbox).sync_contacts()     # b13: the worker never scans a demo, so its contacts get counts and dates here
        token = auth.start_session(db, settings, du)
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(auth.SESSION_COOKIE, token, httponly=True, samesite="lax",
                        secure=settings.secure_cookies, path="/", max_age=86400)
        return resp

    @app.post("/logout")
    def logout(request: Request, db=Depends(get_db)):
        auth.end_session(db, request.cookies.get(auth.SESSION_COOKIE))
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(auth.SESSION_COOKIE, path="/")
        return resp

    # --- Today -------------------------------------------------------------
    def _id_param(request, name):
        v = request.query_params.get(name, "")
        return int(v) if v.isascii() and v.isdecimal() and len(v) <= 9 else None

    def _note(request, scope):
        """The undo bar shown right after a change, from ?rule= / ?later= / ?pile=."""
        kind, rid = request.query_params.get("rule"), _id_param(request, "id")
        if kind and rid is not None:
            text = scope.rule_note(kind, rid)
            if text:
                return {"text": text, "action": f"/rules/{kind}/{rid}/undo"}
        rid = _id_param(request, "later")
        if rid is not None:
            rem = scope.reminder(rid)
            if rem:
                return {"text": "Later: it comes back "
                        f"{datefmt.on(datefmt.fmt(rem.remind_on.date(), utcnow(), _tz_of(request, scope.user)))}.",
                        "action": f"/reminders/{rid}/undo"}
        rid = _id_param(request, "pile")
        if rid is not None:
            rule = scope.pile_rule(rid)
            names = scope.bucket_names()
            if rule and rule.pile in names:
                return {"text": f"Mail from {rule.address} now goes in "
                        f"{names[rule.pile]}.",
                        "action": f"/pile-rules/{rid}/undo"}
        return None

    @app.get("/")
    def home(request: Request, user=Depends(current_user), db=Depends(get_db)):
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if "today" in settings.carbon_views:           # CARBON_VIEWS=today: the carbon-copy Digest replaces this page
            q = request.url.query
            return RedirectResponse("/m/today" + ("?" + q if q else ""), status_code=303)
        scope = TenantScope(db, user, settings, secretbox)
        boxes = scope.mailboxes()
        scope.record_open(utcnow(), has_data=any(b.last_sync_at for b in boxes))
        data = (today.build_today(scope, utcnow(), _tz_of(request, scope.user)) if boxes else
                {"next_due": scope.next_steps_due(utcnow()), "waiting": [], "back": [], "later": 0,
                 "pile_rows": {}, "counts": {},
                 "summary": ""})
        return render(request, "today.html", user=user, boxes=boxes,
                      contact_ids={} if user.is_demo else scope.contact_ids_by_email(),
                      note=_note(request, scope), piles=scope.bucket_names(), **data,
                      start_steps=scope.start_card() if not user.is_demo else None,
                      synced=any(b.last_sync_at for b in boxes),
                      reading=[b for b in boxes if not b.last_error
                               and b.months_read < settings.history_months],
                      history_pending=any(b.months_read < settings.history_months for b in boxes),
                      replies_off=request.query_params.get("replies") == "off",
                      connected=request.query_params.get("connected") == "1",
                      failed_replies=[] if user.is_demo else scope.failed_replies(utcnow()),
                      problems=[b for b in boxes if b.last_error])

    # --- carbon copy of the Mac page (slices 38-41), behind /m/ until a view is whole ---
    def _needs_target(scope, message_id):
        """The newest waiting message of this message's thread. Handled / Remind me only exist
        for mail that needs you; anything else (a pile row, an answered thread) is a 409."""
        msg = scope.message(message_id)                     # 404 for anyone else's
        key = scope.thread_key(msg)
        data = today.build_today(scope, utcnow())
        for r in list(data["waiting"]) + list(data["back"]):
            if r.key == key:
                return r.message_id
        if msg.direction != "inbox":
            raise HTTPException(409, "Only mail you received can be handled or put off.")
        return msg.id                                   # any received mail: Handled and Remind me are on every row

    def _digest_lists(request, scope):
        """What Settings used to hold: Reminders, Handled and Sent, now lists on the Digest (plain values, no mail text)."""
        journal = [] if scope.user.is_demo else scope.outbox_journal(50)
        sent_rows = [o for o in journal if o.status != "cancelled" and o.created_at >= utcnow() - timedelta(days=7)]
        return {"rem": today.reminder_lists(scope, utcnow(), _tz_of(request, scope.user)),
                "handled": scope.handled_rows(), "never": scope.sender_rule_rows(), "sent_rows": sent_rows,
                "welcome_names": {} if scope.user.is_demo else scope.welcome_names(journal),
                "sent_bad": sum(1 for o in sent_rows if o.status in ("failed", "uncertain"))}

    @app.get("/m/today")
    def m_today(request: Request, user=Depends(require_user), db=Depends(get_db)):
        scope = TenantScope(db, user, settings, secretbox)
        boxes = scope.mailboxes()
        scope.record_open(utcnow(), has_data=any(b.last_sync_at for b in boxes))
        return render(request, "m/today.html", user=user, view="today",
                      chipin_url=settings.donate_url if donate.card_due(db, settings, user, utcnow()) else "",
                      start_steps=scope.start_card() if not user.is_demo else None,
                      lists=_digest_lists(request, scope), open_list=request.query_params.get("list", ""))

    @app.post("/donate/hide")
    def donate_hide(request: Request, user=Depends(require_user), db=Depends(get_db)):
        """"Not now" and "Chip in" on the chip-in note: hide it for 60 days. The CSRF check is the global one."""
        if not user.is_demo:
            donate.hide(db, user)
        if request.headers.get("x-requested-with") == "fetch":
            return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        return RedirectResponse("/m/today", status_code=303)

    @app.get("/m/api/digest/status")
    def m_api_digest_status(scope=Depends(scope_for)):
        """b12: the small call the Digest makes while it waits (first sync, Fetch): three small values, no mail rows."""
        return JSONResponse(scope.digest_status(), headers={"Cache-Control": "no-store"})

    @app.get("/m/api/digest")
    def m_api_digest(request: Request, scope=Depends(scope_for)):
        scope.reuse_lists()                      # b12: read-only request, one loaded list per kind of mail
        boxes = scope.mailboxes()
        data = (today.build_today(scope, utcnow(), _tz_of(request, scope.user)) if boxes else
                {"waiting": [], "back": [], "later": 0, "counts": {}, "summary": "", "pile_rows": {},
                 "next_due": scope.next_steps_due(utcnow())})
        out = carbon.digest_json(scope, data, boxes)
        note = _note(request, scope)             # the old pages' undo bar (?rule= / ?later= / ?pile=), as a toast
        if note:
            for old in ("/pile-rules/", "/rules/", "/reminders/"):
                if note["action"].startswith(old):
                    note = dict(note, action="/m/api" + note["action"])
        out["note"] = note
        out["replies_off"] = request.query_params.get("replies") == "off"
        out["connected"] = request.query_params.get("connected") == "1"      # a16: the page right after Connect says it worked
        out["failed_replies"] = [] if scope.user.is_demo else [
            dict(f, when=f["when"].isoformat()) for f in scope.failed_replies(utcnow())]   # a reply the mail server refused (stored state)
        # Mailboxes still on their first sync: the Digest says "Reading your mail" and polls.
        out["first_sync"] = [{"label": b.label, "months_read": b.months_read}
                             for b in boxes if not b.last_sync_at and not b.last_error]
        out["months_target"] = settings.history_months
        return JSONResponse(out)

    @app.get("/m/api/due")
    def m_api_due(request: Request, scope=Depends(scope_for)):
        """The Mac's reminder cards (parity fix 13): what is due now, from the user's own reminders, contact follow-up
        dates and opportunity next steps. Names and subjects of this user's own rows only, to this user."""
        from .datefmt import zone
        now = utcnow()
        local = now.astimezone(zone(_tz_of(request, scope.user))).date().isoformat()
        items = []
        # Mail that has come back is not a card on the Mac: it is back in its own place with a "back" tag.
        zi = zone(_tz_of(request, scope.user))

        def sent_words(m):
            when = (m.date or m.fetched_at).astimezone(zi)
            return f"{datefmt.DAYS[when.weekday()]} {when.day} {datefmt.MONTHS[when.month - 1]}, {when:%H:%M}"
        import re as _re

        def _day(c):                       # a follow-up may carry a note after the date: only the date counts
            m = _re.match(r"\s*(\d{4}-\d{2}-\d{2})", c.follow_up or "")
            return m.group(1) if m else ""
        due_contacts = sorted([c for c in scope.follow_up_contacts() if _day(c) and _day(c) <= local],
                              key=lambda c: (_day(c), c.id))
        due_projects = scope.next_steps_due(now.astimezone(zi))   # the local day, as the Mac; no limit on the number of cards (the Mac, BA 4646-4653)
        sent = scope.last_sent_to_contacts() if due_contacts or due_projects else {}
        for c in due_contacts:
            m = sent.get(c.id)
            items.append({"key": f"contact-{c.id}", "kind": "contact", "id": c.id, "title": "Reminder",
                          "who": c.name or c.email or c.org_name or "(unnamed contact)", "text": c.org_name or "",
                          "when": _day(c), "open": f"/messages/{m.id}" if m else "",
                          "open_title": (f"Open the last mail you sent them \u2014 {sent_words(m)}" + (f", {m.subject}" if m.subject else ""))
                          if m else "Nothing in the archive was ever sent to this address",
                          "show": f"/m/crm?open={c.id}"})
        mail_ids = scope.project_mail_ids()
        names = scope.project_contact_names()
        ids_by_contact = {p.id: p.contact_id for p in due_projects}
        for p in due_projects:
            mid = mail_ids.get(p.id)
            if not mid and p.contact_id in sent:
                mid = sent[p.contact_id].id                 # the Mac: the mail it was made from, else the last mail sent to them
            who = names.get(ids_by_contact[p.id]) or p.title
            items.append({"key": f"opp-{p.id}", "kind": "opp", "id": p.id, "title": "Next step",
                          "who": who, "contact": f"/m/crm?open={p.contact_id}" if p.contact_id in names else "",
                          "text": p.title, "next": p.next_step, "when": p.due,
                          "open": f"/messages/{mid}" if mid else "", "open_title": "Open the mail this is about" if mid
                          else "No mail on record for this", "show": f"/m/pipeline?opp={p.id}"})
        return JSONResponse({"today": local, "items": items})

    def _opened_extras(scope, message_id, with_filed=True):
        """What the Mac shows inside an opened message besides its text: who it was addressed to, the sender's CRM
        block, where it is filed and why, whether it is already an opp, and the name for the sign-off. Headers and
        the user's own contact row only; read after the tenant check, never logged."""
        msg = scope.message(message_id)

        def people(raw):
            try:
                return [{"name": p.get("name") or "", "email": p.get("email") or ""}
                        for p in json.loads(raw or "[]") if isinstance(p, dict) and p.get("email")]
            except ValueError:
                return []
        out = {"recipients": {"to": people(msg.to_json), "cc": people(msg.cc_json)},
               "account_address": "", "crm": None, "filed": None, "opp": None, "signoff": "", "email": msg.from_addr or ""}
        try:
            out["account_address"] = scope.mailbox(msg.mailbox_id).username
        except HTTPException:
            pass
        if scope.user.is_demo:
            return out
        try:
            cid = scope.contact_ids_by_email().get((msg.from_addr or "").lower()) if msg.direction == "inbox" else None
            if cid:
                c = scope.contact(cid)
                day = lambda d: d.date().isoformat() if d else ""
                out["crm"] = {"id": c.id, "name": c.name or "", "company": c.org_name or "", "role": c.job_title or "",
                              "first_seen": day(c.first_contact), "last_seen": day(c.last_contact),
                              "note": (c.notes or "")[:400]}
            if with_filed:               # b13: the Digest rows already carry it (`?filed=row`)
                out["filed"] = scope.filed_here(msg, utcnow())
            p = scope.project_for_message(message_id)
            if p is not None:
                out["opp"] = {"id": p.id, "title": p.title or ""}
                out["opp_url"] = (f"/m/pipeline?opp={p.id}" if "pipeline" in settings.carbon_views else f"/projects/{p.id}")
            out["signoff"] = scope.intake_name()
        except HTTPException:
            raise
        except Exception as e:
            log.warning("opened-message extras failed error_type=%s", type(e).__name__)
        return out

    @app.get("/m/api/messages/{message_id}")
    def m_api_message(message_id: int, filed: str = "", scope=Depends(scope_for)):
        scope.message(message_id)
        text, error = "", ""
        try:
            text = scope.read_full_message(message_id, imap_connect)["text"]
        except HTTPException:
            raise
        except Exception as e:
            log.warning("message fetch failed error_type=%s", type(e).__name__)
            error = (str(e) if isinstance(e, imap_client.ImapError)
                     else "Could not read this message right now. Try again in a moment.")
        reply = None
        try:
            ctx = scope.reply_context(message_id)
            used, limit = scope.ai_usage(utcnow())
            reply = {"to": ctx["to"], "from": ctx["mailbox"].username, "cc": ctx["cc_options"],
                     "can_send": ctx["can_send"], "ai": bool(scope.user.ai_enabled and (ai is not None or scope.own_ai_active())),
                     "ai_used": used, "ai_limit": limit, "switch": scope.reply_switch_on()}
        except HTTPException:
            pass                                   # a sent message has no reply box
        return JSONResponse({"text": text, "error": error, "reply": reply, **_opened_extras(scope, message_id, with_filed=filed != "row")})

    @app.post("/m/api/messages/{message_id}/ai-draft")
    def m_api_ai_draft(message_id: int, scope=Depends(scope_for)):
        """Draft a reply: same rules as the old reply page (invariant 12). It only returns text for
        the reply box; nothing is sent, stored or logged, and Review + confirm + undo still follow."""
        try:
            out = scope.ai_draft(message_id, imap_connect, ai, utcnow(), own_ai_http)
        except ai_mod.AiError as e:
            return JSONResponse({"error": str(e)})
        except HTTPException:
            raise
        except Exception as e:
            log.warning("ai draft failed error_type=%s", type(e).__name__)
            return JSONResponse({"error": "Could not write a draft right now."})
        used, limit = scope.ai_usage(utcnow())
        note = ("This first draft was written by an AI. Read it and change it before you send. "
                + (f"Removed before it was sent to the AI: {out['removed']}."
                   if out["removed"] else "Nothing private had to be removed."))
        return JSONResponse({"body": out["body"], "note": note, "used": used, "limit": limit})

    @app.post("/m/api/messages/{message_id}/done")
    def m_api_done(message_id: int, scope=Depends(scope_for)):
        rule = scope.no_reply_conversation(_needs_target(scope, message_id))
        return JSONResponse({"undo": f"/m/api/rules/conversation/{rule.id}/undo"})

    @app.post("/m/api/rules/{kind}/{rule_id}/undo")
    def m_api_rule_undo(kind: str, rule_id: int, scope=Depends(scope_for)):
        scope.undo_rule(kind, rule_id)
        return JSONResponse({"ok": True})

    @app.post("/m/api/messages/{message_id}/later")
    def m_api_later(request: Request, message_id: int, choice: str = Form(""), date: str = Form(""),
                    restore: str = Form(""), scope=Depends(scope_for)):
        target = _needs_target(scope, message_id)
        when = today.parse_later(choice, date, utcnow(), _tz_of(request, scope.user), restore == "yes")
        if when is None:
            raise HTTPException(400, "Pick tomorrow, next week or a date in the future.")
        rem = scope.set_reminder(target, when)
        return JSONResponse({"undo": f"/m/api/reminders/{rem.id}/undo", "date": when.date().isoformat()})

    @app.post("/m/api/reminders/{reminder_id}/undo")
    def m_api_reminder_undo(reminder_id: int, scope=Depends(scope_for)):
        scope.undo_reminder(reminder_id)
        return JSONResponse({"ok": True})

    # Sending from the Digest stays on the Digest (parity fix 2): the same checks and the same outbox as
    # the old pages (invariant 5): review shows everything, send needs confirm=yes, then the undo window.
    @app.post("/m/api/messages/{message_id}/reply/review")
    def m_api_reply_review(message_id: int, body: str = Form(""), cc: list[str] = Form([]),
                           scope=Depends(scope_for)):
        try:
            ctx = scope.check_reply(message_id, body, cc)
        except sender.ReplyError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        return JSONResponse({"ok": True, "to": ctx["to"], "cc": ctx["cc"], "from": ctx["mailbox"].username,
                             "subject": ctx["subject"], "body": ctx["body"], "seconds": settings.undo_seconds})

    @app.post("/m/api/messages/{message_id}/reply/send")
    def m_api_reply_send(message_id: int, body: str = Form(""), cc: list[str] = Form([]),
                         confirm: str = Form(""), scope=Depends(scope_for)):
        try:
            if confirm != "yes":
                raise sender.ReplyError("Confirm before sending.")
            ctx = scope.check_reply(message_id, body, cc)
            if scope.user.is_demo:                    # same checks, then nowhere to go
                return JSONResponse({"ok": True, "demo": True, "to": ctx["to"], "cc": ctx["cc"],
                                     "from": ctx["mailbox"].username, "subject": ctx["subject"], "seconds": 0})
            preflight_send(scope, message_id)
            row = scope.queue_reply(message_id, body, cc)
        except sender.ReplyError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        return JSONResponse({"ok": True, "outbox_id": row.id, "to": ctx["to"], "cc": ctx["cc"],
                             "from": ctx["mailbox"].username, "subject": ctx["subject"],
                             "seconds": max(0, int((row.send_after - utcnow()).total_seconds())),
                             "undo": f"/m/api/outbox/{row.id}/undo", "send_now": f"/m/api/outbox/{row.id}/send-now"})

    @app.post("/m/api/outbox/{outbox_id}/undo")
    def m_api_outbox_undo(outbox_id: int, scope=Depends(scope_for)):
        return JSONResponse({"ok": scope.cancel_outbox(outbox_id)})

    @app.post("/m/api/outbox/{outbox_id}/send-now")
    def m_api_outbox_send_now(outbox_id: int, scope=Depends(scope_for)):
        return JSONResponse({"ok": scope.send_now_outbox(outbox_id)})

    @app.post("/m/api/fetch")
    def m_api_fetch(scope=Depends(scope_for)):
        """Mac 'Fetch new mail' = check every mailbox now: only a flag the worker reads (no IMAP here)."""
        boxes = scope.mailboxes()
        for mb in boxes:
            scope.request_sync(mb.id)
        return JSONResponse({"mailboxes": len(boxes)})

    @app.post("/m/api/messages/{message_id}/pile")
    def m_api_pile(message_id: int, pile: str = Form(""), reach: str = Form("sender"), scope=Depends(scope_for)):
        rule, edit = scope.set_category(message_id, pile, reach)
        return JSONResponse({"pile": rule.pile, "name": scope.category_by_bid(rule.pile).name, "reach": reach,
                             "undo": f"/m/api/category-edits/{edit.id}/undo"})

    # --- your own categories (slice 43): JSON for the Digest "+" pill and Settings > Categories ---
    def _cat_fields(name, color, note, hidden):
        out = {}
        for k, v in (("name", name), ("color", color), ("note", note)):
            if v is not None:
                out[k] = v
        if hidden is not None:
            out["hidden"] = hidden == "yes"
        return out

    def _cat_answer(scope, edit, **extra):
        return JSONResponse({"ok": True, "undo": f"/m/api/category-edits/{edit.id}/undo",
                             "categories": scope.categories_json(), **extra})

    def _cat_refused(e):
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)

    @app.get("/m/api/categories")
    def m_api_categories(scope=Depends(scope_for)):
        return JSONResponse({"categories": scope.categories_json(), "fields": [
            {"field": f, "label": categories_mod.FIELD_WORDS[f]} for f in categories_mod.FIELDS],
            "smart": [{"value": k, "label": v} for k, v in categories_mod.SMART_WORDS.items()],
            "mailboxes": [{"id": m.id, "label": m.label} for m in scope.mailboxes()],
            "tags": scope.tag_names(),
            "palette": list(categories_mod.PALETTE), "max": categories_mod.MAX_CATEGORIES})

    @app.post("/m/api/categories")
    def m_api_category_create(name: str = Form(""), color: str = Form("#94a3b8"), note: str = Form(""),
                              scope=Depends(scope_for)):
        try:
            c, e = scope.create_category(name, color, note)
        except ValueError as err:
            return _cat_refused(err)
        return _cat_answer(scope, e, id=c.id)

    @app.post("/m/api/categories/{category_id}")
    def m_api_category_update(category_id: int, name: str | None = Form(None), color: str | None = Form(None),
                              note: str | None = Form(None), hidden: str | None = Form(None),
                              scope=Depends(scope_for)):
        try:
            c, e = scope.update_category(category_id, _cat_fields(name, color, note, hidden))
        except ValueError as err:
            return _cat_refused(err)
        return _cat_answer(scope, e)

    @app.post("/m/api/categories/{category_id}/move")
    def m_api_category_move(category_id: int, direction: str = Form(""), scope=Depends(scope_for)):
        return _cat_answer(scope, scope.move_category(category_id, direction))

    @app.post("/m/api/categories/{category_id}/delete")
    def m_api_category_delete(category_id: int, scope=Depends(scope_for)):
        return _cat_answer(scope, scope.delete_category(category_id))

    @app.post("/m/api/categories/{category_id}/rules")
    def m_api_rule_add(category_id: int, field: str = Form(""), value: str = Form(""), scope=Depends(scope_for)):
        try:
            r, e = scope.add_rule(category_id, field, value)
        except ValueError as err:
            return _cat_refused(err)
        return _cat_answer(scope, e, id=r.id)

    @app.post("/m/api/category-rules/{rule_id}/delete")
    def m_api_rule_delete(rule_id: int, scope=Depends(scope_for)):
        return _cat_answer(scope, scope.delete_rule(rule_id))

    @app.post("/m/api/category-edits/{edit_id}/undo")
    def m_api_category_undo(edit_id: int, scope=Depends(scope_for)):
        scope.undo_category_edit(edit_id)
        return JSONResponse({"ok": True, "categories": scope.categories_json()})

    # --- your own tags and contact fields (slice 44): Settings > Disciplines and tags, Contact fields ---
    def _tag_answer(scope, edit, **extra):
        return JSONResponse({"ok": True, "undo": f"/m/api/tag-edits/{edit.id}/undo" if edit is not None else "",
                             "tags": scope.tags_json(), "fields": scope.fields_json(), **extra})

    @app.get("/m/api/tags")
    def m_api_tags(scope=Depends(scope_for)):
        return JSONResponse({"tags": scope.tags_json(), "fields": scope.fields_json(), "palette": list(tags_mod.PALETTE),
                             "types": [{"type": t, "label": tags_mod.TYPE_WORDS[t]} for t in tags_mod.TYPES],
                             "max_tags": tags_mod.MAX_TAGS, "max_fields": tags_mod.MAX_FIELDS,
                             "max_choices": tags_mod.MAX_CHOICES, "mac_offer": scope.mac_tools_on()})

    @app.post("/m/api/tags")
    def m_api_tag_create(name: str = Form(""), color: str = Form(""), scope=Depends(scope_for)):
        try:
            t, e = scope.create_tag(name, color or None)
        except ValueError as err:
            return _cat_refused(err)
        return _tag_answer(scope, e, id=t.id)

    @app.post("/m/api/tags/{tag_id}")
    def m_api_tag_update(tag_id: int, name: str | None = Form(None), color: str | None = Form(None),
                         scope=Depends(scope_for)):
        try:
            t, e = scope.update_tag(tag_id, {k: v for k, v in (("name", name), ("color", color)) if v is not None})
        except ValueError as err:
            return _cat_refused(err)
        return _tag_answer(scope, e)

    @app.post("/m/api/tags/{tag_id}/move")
    def m_api_tag_move(tag_id: int, direction: str = Form(""), scope=Depends(scope_for)):
        return _tag_answer(scope, scope.move_tag(tag_id, direction))

    @app.post("/m/api/tags/{tag_id}/delete")
    def m_api_tag_delete(tag_id: int, scope=Depends(scope_for)):
        return _tag_answer(scope, scope.delete_tag(tag_id))

    @app.post("/m/api/tags/{tag_id}/merge")
    def m_api_tag_merge(tag_id: int, into: int = Form(0), scope=Depends(scope_for)):
        try:
            return _tag_answer(scope, scope.merge_tags(tag_id, into))
        except ValueError as err:
            return _cat_refused(err)

    @app.post("/m/api/tag-edits/{edit_id}/undo")
    def m_api_tag_undo(edit_id: int, scope=Depends(scope_for)):
        scope.undo_tag_edit(edit_id)
        return JSONResponse({"ok": True, "tags": scope.tags_json(), "fields": scope.fields_json()})

    @app.post("/m/api/contact-fields")
    def m_api_field_create(label: str = Form(""), type: str = Form("text"), choices: str = Form(""),
                           scope=Depends(scope_for)):
        try:
            f, e = scope.create_field(label, type, choices)
        except ValueError as err:
            return _cat_refused(err)
        return _tag_answer(scope, e, id=f.id)

    @app.post("/m/api/contact-fields/{field_id}")
    def m_api_field_update(field_id: int, label: str | None = Form(None), choices: str | None = Form(None),
                           column: str | None = Form(None), scope=Depends(scope_for)):
        fields = {k: v for k, v in (("label", label), ("choices", choices)) if v is not None}
        if column is not None:
            fields["column"] = column == "yes"
        try:
            f, e = scope.update_field(field_id, fields)
        except ValueError as err:
            return _cat_refused(err)
        return _tag_answer(scope, e)

    @app.post("/m/api/contact-fields/{field_id}/move")
    def m_api_field_move(field_id: int, direction: str = Form(""), scope=Depends(scope_for)):
        return _tag_answer(scope, scope.move_field(field_id, direction))

    @app.post("/m/api/contact-fields/{field_id}/delete")
    def m_api_field_delete(field_id: int, scope=Depends(scope_for)):
        return _tag_answer(scope, scope.delete_field(field_id))

    @app.post("/m/api/pile-rules/{rule_id}/undo")
    def m_api_pile_undo(rule_id: int, scope=Depends(scope_for)):
        scope.undo_pile_rule(rule_id)
        return JSONResponse({"ok": True})

    @app.get("/m/api/messages/{message_id}/opp-seed")
    def m_api_opp_seed(message_id: int, scope=Depends(scope_for)):
        """What the digest's "+ Opp" needs before it opens the new-opportunity dialog (the Mac's trackOpp): the
        opportunity this message already belongs to, else whether the sender is a contact. Own rows only; a
        header read, never logged. Nothing is made here."""
        from . import conversations
        msg = scope.message(message_id)
        p = scope.project_for_message(message_id)
        if p is not None:
            return JSONResponse({"opp_id": p.id, "opp_title": p.title or "", "contact_id": 0, "title": "", "sender": ""})
        addr = (msg.from_addr or "").lower() if msg.direction != "sent" else ""
        cid = scope.contact_ids_by_email().get(addr) if addr else None
        title = conversations._PREFIX_RE.sub("", msg.subject or "").strip()
        return JSONResponse({"opp_id": 0, "opp_title": "", "contact_id": cid or 0, "title": title,
                             "sender": msg.from_name or msg.from_addr or "", "date": "",
                             "name": msg.from_name or "", "email": addr})

    # Events: Add to calendar and "This is not an invitation" (the Mac's /mail/calendar, /mail/calendar/skip). The rules read
    # the stored subject and 200-character preview; the user checks every field; the answer is a .ics the browser saves
    # (the Mac's "Save a file instead"). Nothing is written to a mailbox or a calendar, nothing goes to a third party.
    @app.post("/m/api/messages/{message_id}/calendar")
    def m_api_calendar(message_id: int, title: str = Form(None), date: str = Form(None), start: str = Form(None),
                       end: str = Form(None), location: str = Form(None), notes: str = Form(None),
                       scope=Depends(scope_for)):
        from . import calendar_event
        msg = scope.message(message_id)
        fields = calendar_event.extract({"subject": msg.subject, "snippet": msg.preview, "from_name": msg.from_name,
                                         "from_addr": msg.from_addr, "message_id": f"{msg.id}",
                                         "date": msg.date.isoformat() if msg.date else ""})
        given = {"title": title, "date": date, "start": start, "end": end, "location": location, "notes": notes}
        if any(v is not None for v in given.values()):
            for k, v in given.items():
                if v is not None:
                    fields[k] = v[:4000]
            try:
                ics = calendar_event.build_ics(fields)
            except ValueError as e:
                return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        else:
            try:
                ics = calendar_event.build_ics(fields) if fields.get("date") else None
            except ValueError:
                ics = None
        name = re.sub(r"[^A-Za-z0-9]+", "-", fields.get("title") or "event").strip("-").lower()
        return JSONResponse({"ok": True, "fields": fields, "ics": ics, "filename": (name or "event")[:60] + ".ics"})

    @app.post("/m/api/calendar/skip")
    def m_api_calendar_skip(kind: str = Form(""), match: str = Form(""), clear: str = Form(""), scope=Depends(scope_for)):
        key = f"{'from' if kind == 'sender' else kind}:{match.strip().lower() if kind != 'message' else match.strip()}"
        if kind not in ("sender", "domain", "message") or not match.strip() or len(key) > 300:
            raise HTTPException(400, "Say which sender, domain or message.")
        if kind == "message":
            scope.message(int(match) if match.strip().isdigit() else 0)                       # someone else's message is a 404
        skips = [x for x in scope.prefs()["calendar_skips"] if x != key]
        if clear != "yes":
            skips.append(key)
        scope.set_prefs({"calendar_skips": skips})
        return JSONResponse({"ok": True, "skips": skips})

    @app.post("/m/api/messages/{message_id}/track")
    def m_api_track(message_id: int, scope=Depends(scope_for)):
        p = scope.track_message(message_id)
        if "pipeline" in settings.carbon_views:
            return JSONResponse({"url": f"/m/pipeline?opp={p.id}"})
        return JSONResponse({"url": f"/projects/{p.id}"})

    # --- carbon copy 2: the CRM and its contact panel (slice 39) ---
    @app.get("/m/crm")
    def m_crm(request: Request, user=Depends(require_user)):
        return render(request, "m/crm.html", user=user, view="crm")

    @app.get("/m/api/contacts")
    def m_api_contacts(request: Request, scope=Depends(scope_for)):
        # b13: the contacts are scanned from the stored mail by the worker after each sync (worker.scan_contacts), not here
        out = carbon_crm.list_json(scope, utcnow())
        note = _contact_note(request, scope)      # the old pages' undo bar (?edit= / ?merge= / ?hidden= / ?imported=)
        if note and note["action"].startswith("/contacts/"):
            note = dict(note, action="/m/api" + note["action"])
        out["note"] = note
        return JSONResponse(out)

    @app.get("/m/api/contacts/{contact_id}")
    def m_api_contact(contact_id: int, scope=Depends(scope_for)):
        return JSONResponse(carbon_crm.detail_json(scope, contact_id, utcnow()))

    async def cf_form(request: Request):
        """The `cf_<id>` entries (custom contact fields) of a contact form; the form is already parsed by the CSRF check."""
        form = await request.form()
        return {k: v for k, v in form.items() if k.startswith("cf_") and isinstance(v, str)}

    def blank_fields(*names):
        """Which of these fields were sent EMPTY: an empty form value reads as "missing" to FastAPI, yet an empty date
        is how a reminder is cleared (Done on a reminder card, Clear in the contact panel)."""
        async def dep(request: Request):
            form = await request.form()
            return {n for n in names if n in form and form[n] == ""}
        return dep

    @app.post("/m/api/contacts/{contact_id}/edit")
    def m_api_contact_edit(contact_id: int, name: str | None = Form(None), kind: str | None = Form(None),
                           org_name: str | None = Form(None), job_title: str | None = Form(None),
                           phone: str | None = Form(None), links: str | None = Form(None),
                           location: str | None = Form(None), tags: str | None = Form(None),
                           notes: str | None = Form(None), follow_up: str | None = Form(None),
                           confirmed: str | None = Form(None), emails: str | None = Form(None),
                           email_labels: str | None = Form(None), cf=Depends(cf_form),
                           blank=Depends(blank_fields("follow_up", "emails")), scope=Depends(scope_for)):
        """Only the fields sent change (the Mac saves what you touched). Undo restores the old values."""
        form = {k: v for k, v in dict(name=name, kind=kind, org_name=org_name, job_title=job_title, phone=phone,
                                      links=links, location=location, tags=tags, notes=notes,
                                      follow_up=follow_up, confirmed=confirmed, emails=emails,
                                      email_labels=email_labels).items() if v is not None}
        for k in blank:
            form[k] = ""
        form.update(cf)
        e = scope.update_contact(contact_id, form)
        return JSONResponse({"undo": f"/m/api/contacts/edits/{e.id}/undo",
                             "contact": carbon_crm.detail_json(scope, contact_id, utcnow())})

    @app.post("/m/api/contacts/new")
    def m_api_contact_new(name: str = Form(""), kind: str | None = Form(None), org_name: str = Form(""),
                          job_title: str = Form(""), phone: str = Form(""), links: str = Form(""),
                          location: str = Form(""), tags: str = Form(""), notes: str = Form(""),
                          follow_up: str = Form(""), confirmed: str | None = Form(None), email: str = Form(""),
                          emails: str = Form(""), email_labels: str = Form(""),
                          cf=Depends(cf_form), scope=Depends(scope_for)):
        """The Mac's "+ New contact": saved only when the form is sent; undo takes it back (hand-made only)."""
        form = {k: v for k, v in dict(name=name, kind=kind, org_name=org_name, job_title=job_title, phone=phone,
                                      links=links, location=location, tags=tags, notes=notes,
                                      follow_up=follow_up, confirmed=confirmed, emails=emails,
                                      email_labels=email_labels).items() if v is not None}
        form.update(cf)
        c = scope.create_contact(form, email)
        return JSONResponse({"id": c.id, "undo": f"/m/api/contacts/{c.id}/discard"})

    # --- "Add contact" on the phone: the home-screen icon opens the Mac's form, typed in by the owner ----------
    FORM_KEYS = ("name", "email", "phone", "country", "company", "job_title", "role", "location", "note", "when",
                 "when_date", "follow_up", "project_title", "project_organisation", "project_discipline",
                 "project_next_step", "project_due", "project_notes", "website", "hp_check_field")
    SHOW_KEYS = ("name", "email", "phone", "company", "job_title", "location", "note", "follow_up", "project_title",
                 "project_organisation", "project_discipline", "project_next_step", "project_due", "project_notes")

    def _form_data(f):
        return {k: (f.get(k) if isinstance(f.get(k), str) else "") for k in FORM_KEYS}    # an uploaded file part is no text

    def _form_keep(data):
        """What the visitor typed, cleaned, to put back in the boxes after a refusal."""
        keep = {k: intake_mod._text(data[k], 1000, multiline=True) for k in SHOW_KEYS}
        keep["job_title"] = keep["job_title"] or intake_mod._text(data["role"], 300)
        keep["follow_up"] = keep["follow_up"] or intake_mod._text(data["when_date"], 20)
        return keep

    def _wants_json(request):
        return request.headers.get("x-requested-with") == "fetch"

    def _phone_form(request, scope, status=200, **ctx):
        return render(request, "phoneform.html", status=status, mode="owner", post_url="/m/add", limits=intake_mod.LIMITS,
                      disciplines=list(scope.tag_name_map().values()), who="", intro="",
                      intake_link=scope.intake_state().get("link") or "", **{"form": {}, "error": "", "done": False, **ctx})

    @app.get("/m/add")
    def m_add(request: Request, scope=Depends(scope_for)):
        """The page the "Add contact" home-screen icon opens: the Mac's phone form, for the owner typing someone in."""
        return _phone_form(request, scope, done=request.query_params.get("done") == "1")

    @app.post("/m/add")
    async def m_add_save(request: Request, scope=Depends(scope_for)):
        f = await request.form()
        data = _form_data(f)
        as_json = _wants_json(request)

        def refuse(status, message):
            if as_json:
                return JSONResponse({"error": message}, status_code=status)
            return _phone_form(request, scope, status=status, error=message, form=_form_keep(data))
        try:
            entry = intake_mod.clean_entry(data, utcnow().date())
        except intake_mod.IntakeError as e:
            return refuse(400, str(e))
        try:
            where = intake_mod.clean_location(*(f.get(k) if isinstance(f.get(k), str) else None
                                                for k in ("latitude", "longitude", "accuracy_m")))
            c, proj = scope.add_typed_person(entry, where)
        except HTTPException as e:
            return refuse(e.status_code, str(e.detail))
        if not as_json:
            return RedirectResponse("/m/add?done=1", status_code=303)
        return JSONResponse({"ok": True, "id": c.id, "project_id": proj.id if proj else None,
                             "undo_url": f"/m/add/{c.id}/undo", "open_url": f"/m/crm?open={c.id}"})

    @app.post("/m/add/{contact_id}/undo")
    async def m_add_undo(request: Request, contact_id: int, scope=Depends(scope_for)):
        f = await request.form()
        pid = f.get("project") if isinstance(f.get("project"), str) and f.get("project", "").isdigit() else None
        try:
            scope.discard_contact(contact_id, pid)
        except HTTPException as e:
            if _wants_json(request):
                return JSONResponse({"error": str(e.detail)}, status_code=e.status_code)
            raise
        if _wants_json(request):
            return JSONResponse({"ok": True})
        return RedirectResponse("/m/add", status_code=303)

    @app.get("/m/add.webmanifest")
    def m_add_manifest():
        """What Android shows when the page is put on the home screen. No user data; opens in the browser
        so the sign-in the browser already holds is used (a stand-alone window would ask to sign in again)."""
        icons = [{"src": f"/static/icons/add-{s}.png", "sizes": f"{s}x{s}", "type": "image/png"} for s in (192, 512)]
        return JSONResponse({"name": "Mailroom: add contact", "short_name": "Add contact", "start_url": "/m/add",
                             "scope": "/m/add", "display": "browser", "background_color": "#0f172a",
                             "theme_color": "#0f172a", "icons": icons}, media_type="application/manifest+json")

    @app.post("/m/api/contacts/{contact_id}/discard")
    def m_api_contact_discard(contact_id: int, scope=Depends(scope_for)):
        scope.discard_contact(contact_id)
        return JSONResponse({"ok": True})

    @app.post("/m/api/contacts/edits/{edit_id}/undo")
    def m_api_contact_edit_undo(edit_id: int, scope=Depends(scope_for)):
        scope.undo_contact_edit(edit_id)
        return JSONResponse({"ok": True})

    @app.post("/m/api/contacts/{contact_id}/hide")
    def m_api_contact_hide(contact_id: int, scope=Depends(scope_for)):
        scope.set_contact_hidden(contact_id, True)
        return JSONResponse({"undo": f"/m/api/contacts/{contact_id}/show"})

    @app.post("/m/api/contacts/{contact_id}/show")
    def m_api_contact_show(contact_id: int, scope=Depends(scope_for)):
        scope.set_contact_hidden(contact_id, False)
        return JSONResponse({"undo": f"/m/api/contacts/{contact_id}/hide"})

    @app.post("/m/api/contacts/{contact_id}/merge")
    def m_api_contact_merge(contact_id: int, other_id: int = Form(...), scope=Depends(scope_for)):
        log = scope.merge_contacts(contact_id, other_id)
        return JSONResponse({"undo": f"/m/api/contacts/merges/{log.id}/undo", "seconds": contacts_mod.MERGE_UNDO_SECONDS})

    @app.post("/m/api/contacts/merges/{merge_id}/undo")
    def m_api_contact_merge_undo(merge_id: int, scope=Depends(scope_for)):
        scope.undo_merge(merge_id)
        return JSONResponse({"ok": True})

    # --- slice 58: new people from "Let's stay in contact" (tenant-scoped; a press for every change) ---
    @app.post("/m/api/people/{entry_id}/add")
    def m_api_person_add(entry_id: int, scope=Depends(scope_for)):
        c = scope.add_person(entry_id)
        return JSONResponse({"id": c.id, "undo": f"/m/api/people/{entry_id}/undo-add"})

    @app.post("/m/api/people/{entry_id}/undo-add")
    def m_api_person_undo_add(entry_id: int, scope=Depends(scope_for)):
        scope.undo_add_person(entry_id)
        return JSONResponse({"ok": True})

    @app.post("/m/api/people/{entry_id}/merge")
    def m_api_person_merge(entry_id: int, scope=Depends(scope_for)):
        c = scope.merge_person(entry_id)
        return JSONResponse({"id": c.id, "undo": f"/m/api/people/{entry_id}/undo-merge",
                             "seconds": contacts_mod.MERGE_UNDO_SECONDS})

    @app.post("/m/api/people/{entry_id}/undo-merge")
    def m_api_person_undo_merge(entry_id: int, scope=Depends(scope_for)):
        scope.undo_merge_person(entry_id)
        return JSONResponse({"ok": True})

    @app.post("/m/api/people/{entry_id}/dismiss")
    def m_api_person_dismiss(entry_id: int, scope=Depends(scope_for)):
        scope.dismiss_person(entry_id)
        return JSONResponse({"undo": f"/m/api/people/{entry_id}/undo-dismiss", "seconds": contacts_mod.MERGE_UNDO_SECONDS})

    @app.post("/m/api/people/{entry_id}/undo-dismiss")
    def m_api_person_undo_dismiss(entry_id: int, scope=Depends(scope_for)):
        scope.undo_dismiss_person(entry_id)
        return JSONResponse({"ok": True})

    @app.post("/m/api/people/{entry_id}/not-same")
    def m_api_person_not_same(entry_id: int, scope=Depends(scope_for)):
        scope.not_same_person(entry_id)
        return JSONResponse({"undo": f"/m/api/people/{entry_id}/undo-not-same"})

    @app.post("/m/api/people/{entry_id}/undo-not-same")
    def m_api_person_undo_not_same(entry_id: int, scope=Depends(scope_for)):
        scope.undo_not_same_person(entry_id)
        return JSONResponse({"ok": True})

    # --- carbon copy 3: the Pipeline board and the opportunity panel (slice 40) ---
    @app.get("/m/pipeline")
    def m_pipeline(request: Request, user=Depends(require_user), db=Depends(get_db)):
        # The archived list sits under the board (it used to be a section of Settings); plain values only.
        scope = TenantScope(db, user, settings, secretbox)
        stage_names = {st["key"]: st["name"] for d in scope.board_defs() for st in d["stages"]}
        archived = scope.archived_projects()
        return render(request, "m/pipeline.html", user=user, view="pipeline", archived=archived, stage_names=stage_names,
                      contact_names=scope.project_contact_names(), open_list=request.query_params.get("list", ""))

    @app.get("/m/api/pipeline")
    def m_api_pipeline(board: str = "", opp: str = "", scope=Depends(scope_for)):
        return JSONResponse(carbon_pipeline.board_json(scope, utcnow(), board_id=board or None, opp_id=opp or None))

    @app.get("/m/api/projects/{project_id}")
    def m_api_project(project_id: int, scope=Depends(scope_for)):
        return JSONResponse(carbon_pipeline.detail_json(scope, project_id))

    def _project_answer(scope, project_id, edit=None, **extra):
        out = {"project": carbon_pipeline.detail_json(scope, project_id)}
        if edit is not None:
            out["undo"] = f"/m/api/projects/edits/{edit.id}/undo"
        out.update(extra)
        return JSONResponse(out)

    @app.post("/m/api/projects")
    def m_api_project_create(title: str = Form(""), contact_id: str = Form(""), org_name: str = Form(""),
                             next_step: str = Form(""), due: str = Form(""), notes: str = Form(""),
                             stage: str = Form(""), message_id: str = Form(""), board_id: str = Form(""),
                             discipline: str = Form(""), set_discipline: str = Form(""), scope=Depends(scope_for)):
        """A new opportunity (the Mac's "+ New opportunity" dialog). It needs a title and a contact; it goes
        into Open or another live stage; a message id links that conversation. Undo = the delete route."""
        if not contact_id.strip().isdecimal():
            raise HTTPException(400, "An opportunity is with a contact.")
        bdef = scope.board_def(board_id.strip() or None)          # someone else's board is a 404
        stage = stage or bdef["stages"][0]["key"]
        if stage not in bdef["keys"] or stage == bdef["final"]:
            raise HTTPException(400, "A new opportunity goes into a live stage.")
        if due.strip() and not projects_mod.clean_due(due):
            raise HTTPException(400, "That date is not a date.")
        mid = int(message_id) if message_id.strip().isdecimal() else None
        if mid is not None:
            scope.message(mid)                                  # someone else's message is a 404, before anything is made
        form = dict(title=title, org_name=org_name, next_step=next_step, due=due, notes=notes)
        if set_discipline == "1":
            form["discipline"] = discipline
        p = scope.create_project(form, contact_id=contact_id.strip(), board_id=bdef["id"])
        if stage != bdef["stages"][0]["key"]:
            scope.move_project(p.id, stage)
        if mid is not None:
            scope.link_conversation(p.id, mid)
        return _project_answer(scope, p.id, undo=f"/m/api/projects/{p.id}/delete")

    @app.post("/m/api/projects/{project_id}/edit")
    def m_api_project_edit(project_id: int, title: str | None = Form(None), org_name: str | None = Form(None),
                           next_step: str | None = Form(None), due: str | None = Form(None),
                           notes: str | None = Form(None), contact_id: str | None = Form(None),
                           discipline: str = Form(""), set_discipline: str = Form(""),
                           blank=Depends(blank_fields("due")), scope=Depends(scope_for)):
        """Only the fields sent change. Undo restores the old values. (`discipline` is only read when
        `set_discipline=1` comes with it: an empty Form value counts as missing, yet "" must be able to mean none.)"""
        form = {k: v for k, v in dict(title=title, org_name=org_name, next_step=next_step, due=due,
                                      notes=notes).items() if v is not None}
        if set_discipline == "1":
            form["discipline"] = discipline
        if "due" in blank:
            form["due"] = ""
        if form.get("due", "").strip() and not projects_mod.clean_due(form["due"]):
            raise HTTPException(400, "That date is not a date.")
        if contact_id is not None and not contact_id.strip().isdecimal():
            raise HTTPException(400, "An opportunity is with a contact.")
        e = scope.update_project(project_id, form, contact_id=contact_id.strip() if contact_id is not None else "keep")
        return _project_answer(scope, project_id, e)

    @app.post("/m/api/projects/{project_id}/move")
    def m_api_project_move(project_id: int, stage: str = Form(""), outcome: str | None = Form(None),
                           before_id: str = Form(""), scope=Depends(scope_for)):
        """Move between stages or reorder inside one. Into Closed an outcome is required; elsewhere there is none."""
        was = scope.project(project_id)
        bdef = scope.board_def(was.board_id)
        if stage not in bdef["keys"]:
            raise HTTPException(400, "Unknown stage.")
        if outcome and outcome not in {o["key"] for o in bdef["outcomes"]}:
            raise HTTPException(400, "Unknown outcome.")
        if stage == bdef["final"] and not outcome and was.stage != bdef["final"]:
            raise HTTPException(400, "Closing needs an outcome: " + ", ".join(o["name"] for o in bdef["outcomes"]) + ".")
        e = scope.move_project(project_id, stage, outcome or None, before_id or None)
        return _project_answer(scope, project_id, e)

    @app.post("/m/api/projects/{project_id}/board")
    def m_api_project_board(project_id: int, board_id: str = Form(""), stage: str = Form(""),
                            scope=Depends(scope_for)):
        """Move an opportunity to another of your boards; its stage maps by position. Undoable like any move."""
        e = scope.move_project_to_board(project_id, board_id, stage or None)
        return _project_answer(scope, project_id, e)

    @app.post("/m/api/boards")
    def m_api_board_new(name: str = Form(""), scope=Depends(scope_for)):
        b, e = scope.create_board(name)
        return JSONResponse({"board": b.id, "undo": f"/m/api/boards/edits/{e.id}/undo"})

    @app.post("/m/api/boards/{board_id}/delete")
    def m_api_board_delete(board_id: int, scope=Depends(scope_for)):
        e = scope.delete_board(board_id)
        return JSONResponse({"undo": f"/m/api/boards/edits/{e.id}/undo"})

    @app.post("/m/api/boards/edits/{edit_id}/undo")
    def m_api_board_undo(edit_id: int, scope=Depends(scope_for)):
        scope.undo_board_edit(edit_id)
        return JSONResponse({"ok": True})

    @app.post("/m/api/projects/{project_id}/archive")
    def m_api_project_archive(project_id: int, scope=Depends(scope_for)):
        return _project_answer(scope, project_id, scope.set_project_archived(project_id, True))

    @app.post("/m/api/projects/{project_id}/unarchive")
    def m_api_project_unarchive(project_id: int, scope=Depends(scope_for)):
        return _project_answer(scope, project_id, scope.set_project_archived(project_id, False))

    @app.post("/m/api/projects/{project_id}/delete")
    def m_api_project_delete(project_id: int, scope=Depends(scope_for)):
        """Delete one opportunity (from its card or an archived card), and the Undo on "On the board". Itself undoable."""
        e = scope.delete_project(project_id)
        return JSONResponse({"undo": f"/m/api/projects/edits/{e.id}/undo"})

    @app.post("/m/api/projects/edits/{edit_id}/undo")
    def m_api_project_undo(edit_id: int, scope=Depends(scope_for)):
        scope.undo_project_edit(edit_id)
        return JSONResponse({"ok": True})

    @app.get("/piles/{pile}")
    def pile_page(request: Request, pile: str, scope=Depends(scope_for)):
        names = scope.bucket_names()
        if pile not in names:
            raise HTTPException(404, "Not found")
        data = today.build_today(scope, utcnow(), _tz_of(request, scope.user))
        return render(request, "pile.html", user=scope.user, pile=pile,
                      title=names[pile], rows=data["pile_rows"].get(pile, []),
                      piles=names, note=_note(request, scope))

    @app.post("/messages/{message_id}/later")
    def message_later(request: Request, message_id: int, choice: str = Form(""), date: str = Form(""),
                      scope=Depends(scope_for)):
        scope.message(message_id)                      # 404 for anyone else's
        when = today.parse_later(choice, date, utcnow(), _tz_of(request, scope.user))
        if when is None:
            raise HTTPException(400, "Pick tomorrow, next week or a date in the future.")
        rem = scope.set_reminder(message_id, when)
        return RedirectResponse(f"/?later={rem.id}", status_code=303)

    @app.post("/reminders/{reminder_id}/undo")
    def reminder_undo(reminder_id: int, scope=Depends(scope_for)):
        scope.undo_reminder(reminder_id)
        return RedirectResponse("/", status_code=303)

    @app.post("/messages/{message_id}/pile")
    def message_pile(message_id: int, pile: str = Form(""), scope=Depends(scope_for)):
        rule = scope.set_pile(message_id, pile)
        return RedirectResponse(f"/piles/{rule.pile}?pile={rule.id}", status_code=303)

    @app.post("/pile-rules/{rule_id}/undo")
    def pile_rule_undo(rule_id: int, scope=Depends(scope_for)):
        scope.undo_pile_rule(rule_id)
        return RedirectResponse("/", status_code=303)

    # --- mailboxes ---------------------------------------------------------
    def read_form(label, imap_host, imap_port, username, smtp_host, smtp_port):
        errors, port_i, smtp_i = [], 993, 587
        try:
            port_i = int(imap_port)
            smtp_i = int(smtp_port) if str(smtp_port).strip() else 587
            if not (1 <= port_i <= 65535 and 1 <= smtp_i <= 65535):
                raise ValueError
        except ValueError:
            errors.append("Ports must be numbers between 1 and 65535.")
        data = dict(label=label.strip()[:100], imap_host=imap_host.strip().lower(),
                    imap_port=port_i, username=username.strip(),
                    smtp_host=smtp_host.strip().lower(), smtp_port=smtp_i)
        if not data["imap_host"] or not data["username"]:
            errors.append("Incoming server and username are required.")
        if not data["label"]:
            data["label"] = data["username"]
        return data, errors

    @app.get("/mailboxes")
    def mailboxes_page(request: Request, scope=Depends(scope_for)):
        q = request.query_params
        return RedirectResponse(_settings_url("mailboxes", **{k: q.get(k) for k in ("saved", "replies", "removed", "syncing")}),
                                status_code=303)

    @app.get("/mailboxes/new")
    def mailbox_new(request: Request, scope=Depends(scope_for)):
        # a2: the address you signed in with is already known, so the first mailbox opens the right form at once.
        # Only while you have no mailbox yet, and not when you asked for another address (?other=1).
        if (request.query_params.get("other") != "1" and not scope.user.is_demo and not scope.mailboxes()
                and "@" in (scope.user.email or "")):
            p, servers = _provider_for(scope.user.email)
            if p is not None:
                return provider_form(request, scope, p, scope.user.email, servers)
        return render(request, "connect.html", user=scope.user)

    def _provider_for(email):
        """(provider, servers) for an address. (None, None) when it is Microsoft and Microsoft sign-in is not set up
        (then the person gets the address box as before). A work address (own domain) is looked up once (a5): only
        the domain is sent, a short timeout, and any failure gives today's form."""
        p = providers.PROVIDERS[providers.detect(email)]
        servers = None
        if p.key == "other" and settings.domain_lookup and "@" in email:
            found = domainlookup.lookup(email.rsplit("@", 1)[-1], lookup_http)
            if found is not None and found.provider != "other":
                p = providers.PROVIDERS.get(found.provider, p)
            elif found is not None:
                servers = found
        if p.microsoft and ms is None:
            return (None, None) if providers.detect(email) == "microsoft" else (providers.PROVIDERS["other"], None)
        return p, servers

    def provider_form(request, scope, p, email="", servers=None, code_only=False, hop=True, confirmed=False,
                      number=""):
        # A Gmail or Workspace address of someone who may use it gets the Google button; "Use a code instead" comes
        # back here with code_only.
        google_screen = (p.key == "gmail" and not code_only and "@" in email and gmail is not None
                         and googlemail.may_offer(scope.db, settings, scope.user, email))
        # Gmail by code: first let Google show which mailbox (the address only), unless that is not possible.
        hint_screen = (p.key == "gmail" and not google_screen and hop and not confirmed and "@" in email
                       and gmail is not None)
        form = dict(imap_host=p.imap_host, imap_port=p.imap_port, smtp_host=p.smtp_host,
                    smtp_port=p.smtp_port, username=email if "@" in email else "",
                    label="")
        if servers is not None:                 # a5: the servers the provider publishes
            form.update(imap_host=servers.imap_host, imap_port=servers.imap_port,
                        smtp_host=servers.smtp_host, smtp_port=servers.smtp_port)
        return render(request, "mailbox_form.html", user=scope.user, box=None, form=form,
                      provider=p, hosts_known=servers is not None or p.key == "other", google_screen=google_screen,
                      hint_screen=hint_screen, confirmed=confirmed,
                      code_url=providers.google_codes_url(email if "@" in email else "", number))

    # The address is POSTed, never put in a URL: URLs end up in access logs.
    @app.post("/mailboxes/new")
    def mailbox_new_email(request: Request, email: str = Form(""), how: str = Form(""), scope=Depends(scope_for)):
        email = email.strip()[:320]
        if "@" not in email or email.startswith("@") or email.endswith("@"):
            return render(request, "connect.html", user=scope.user, status=400, typed=email,
                          error="Type your whole email address, like name@example.com.")
        if providers.detect(email) == "microsoft":
            return provider_form(request, scope, providers.PROVIDERS["microsoft"], email)
        p, servers = _provider_for(email)
        return provider_form(request, scope, p or providers.PROVIDERS["microsoft"], email, servers,
                             code_only=how in ("code", "nohop"), hop=how != "nohop")

    GCODE_COOKIE = "mr_gcode"

    @app.get("/mailboxes/new/gmail-code")
    def mailbox_gmail_code(request: Request, scope=Depends(scope_for)):
        """"Get your code" after Google confirmed the address. The address travels in a sealed cookie, never a URL,
        so reloading the tab (phones do) shows the same screen."""
        try:
            data = json.loads(secretbox.decrypt(request.cookies.get(GCODE_COOKIE, ""), scope.user.id))
            address, number, until = data["a"], data["n"], data["x"]
        except Exception:
            return RedirectResponse("/mailboxes/new?other=1", status_code=303)
        if until < time.time():
            return RedirectResponse("/mailboxes/new?other=1", status_code=303)
        return provider_form(request, scope, providers.PROVIDERS["gmail"], address, code_only=True,
                             confirmed=True, number=number)

    @app.get("/mailboxes/new/{provider}")
    def mailbox_new_for(request: Request, provider: str, scope=Depends(scope_for)):
        p = providers.PROVIDERS.get(provider)
        if p is None:
            raise HTTPException(404, "Not found")
        if p.key == "gmail" and gmail is not None:       # the screens need the address first
            return RedirectResponse("/mailboxes/new?other=1", status_code=303)
        return provider_form(request, scope, p)

    # --- Settings and morning mail ---------------------------------------------
    # --- sync API for connected apps (slice 33) ------------------------------------
    api_hits = {}

    def api_scope(request: Request, db=Depends(get_db)) -> TenantScope:
        """Bearer token -> its user -> TenantScope. Per-token rate limit; locked accounts refused."""
        head = request.headers.get("authorization", "")
        got = tokens_mod.authenticate(db, head[7:].strip()) if head[:7].lower() == "bearer " else None
        if got is None:
            raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Bearer"})
        user, tok = got
        now = utcnow()
        hits = [t for t in api_hits.get(tok.id, []) if now - t < timedelta(minutes=1)]
        if len(hits) >= syncapi.RATE_PER_MINUTE:
            api_hits[tok.id] = hits
            raise HTTPException(429, "Too many requests. Wait a minute.", headers={"Retry-After": "60"})
        hits.append(now)
        api_hits[tok.id] = hits
        if not payments.is_unlocked(db, settings, user):
            raise HTTPException(403, "This account is locked.")
        scope = TenantScope(db, user, settings, secretbox)
        scope.ms, scope.gm = ms, gmail
        return scope

    @app.post("/api/v1/sync/push")
    async def api_push(request: Request, scope=Depends(api_scope)):
        declared = request.headers.get("content-length", "")
        if declared.isascii() and declared.isdecimal() and int(declared) > syncapi.MAX_BODY:
            return JSONResponse({"error": "too_large"}, status_code=413)
        chunks, size = [], 0
        async for chunk in request.stream():          # stop reading at the limit, whatever the headers say
            size += len(chunk)
            if size > syncapi.MAX_BODY:
                return JSONResponse({"error": "too_large"}, status_code=413)
            chunks.append(chunk)
        body = b"".join(chunks)
        try:
            data = syncapi.PushIn.model_validate_json(body)
        except Exception:
            return JSONResponse({"error": "invalid"}, status_code=422)
        return JSONResponse(syncapi.apply_push(scope, data))

    @app.get("/api/v1/sync/changes")
    def api_changes(since: str = "", source: str = "mac_mailroom", scope=Depends(api_scope)):
        import re as _re
        if not _re.fullmatch(syncapi.SOURCE_RE, source):
            return JSONResponse({"error": "invalid"}, status_code=422)
        return JSONResponse(syncapi.changes(scope, source, since or None))

    @app.post("/settings/tokens")
    def token_create(request: Request, name: str = Form(""), scope=Depends(scope_for)):
        from .tenant import TokenLimitReached
        try:
            row, raw = scope.create_token(name)
        except TokenLimitReached:
            return RedirectResponse("/settings?page=apps&tokens=full", status_code=303)
        return render(request, "token_created.html", user=scope.user, token=raw, token_name=row.name)

    @app.post("/settings/tokens/{token_id}/revoke")
    def token_revoke(token_id: int, scope=Depends(scope_for)):
        scope.revoke_token(token_id)
        return RedirectResponse("/settings?page=apps&saved=1", status_code=303)

    @app.post("/settings/conflicts/{conflict_id}/resolve")
    def conflict_resolve(conflict_id: int, which: str = Form(""), scope=Depends(scope_for)):
        syncapi.resolve_conflict(scope, conflict_id, which)
        return RedirectResponse("/settings?page=apps&saved=1", status_code=303)

    def _undone_run(request, scope):
        rid = _id_param(request, "undone")
        try:
            return scope.import_run(rid) if rid is not None else None
        except HTTPException:
            return None

    def _board_undo(request, scope):
        eid = _id_param(request, "board_undo")
        try:
            return scope.board_edit(eid).id if eid is not None else None
        except HTTPException:
            return None

    def _rows(keys, names, orders=None):
        """Form columns to [(key, name)] in the order asked (blank name = taken out); extra names are new rows."""
        n = max(len(keys), len(names))
        keys, names = list(keys) + [""] * (n - len(keys)), list(names) + [""] * (n - len(names))
        orders = list(orders or []) + [""] * (n - len(orders or []))
        rows = [(i, (keys[i] or "").strip(), (names[i] or "").strip(), orders[i]) for i in range(n)]

        def num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return None
        top = max([num(r[3]) for r in rows if num(r[3]) is not None] or [0.0])

        def okey(r):                               # a row with no number goes just before the last one
            v = num(r[3])
            return (v if v is not None else top - 0.5, r[0])
        return [(k, nm) for _, k, nm, _o in sorted(rows, key=okey) if nm]

    @app.post("/settings/boards")
    def board_new(name: str = Form(""), scope=Depends(scope_for)):
        b, e = scope.create_board(name)
        return RedirectResponse(f"/settings?page=pipeline&board={b.id}&board_undo={e.id}", status_code=303)

    @app.post("/settings/boards/{board_id}/save")
    def board_save(board_id: int, name: str = Form(""), stage_key: list[str] = Form([]),
                   stage_name: list[str] = Form([]), stage_order: list[str] = Form([]),
                   outcome_key: list[str] = Form([]), outcome_name: list[str] = Form([]),
                   scope=Depends(scope_for)):
        e = scope.save_board(board_id, name, _rows(stage_key, stage_name, stage_order), _rows(outcome_key, outcome_name))
        return RedirectResponse(f"/settings?page=pipeline&board={board_id}&board_undo={e.id}", status_code=303)

    @app.post("/settings/boards/{board_id}/delete")
    def board_delete(board_id: int, scope=Depends(scope_for)):
        e = scope.delete_board(board_id)
        return RedirectResponse(f"/settings?page=pipeline&board=1&board_undo={e.id}", status_code=303)

    @app.post("/settings/boards/edits/{edit_id}/undo")
    def board_undo(edit_id: int, scope=Depends(scope_for)):
        scope.undo_board_edit(edit_id)
        return RedirectResponse("/settings?page=pipeline&board=1&saved=1", status_code=303)

    @app.post("/settings/prefs")
    async def settings_prefs(request: Request, scope=Depends(scope_for)):
        """Words and tabs (part=words) and the waiting rhythm (part=rhythm) are two pages of the popup; each saves
        only its own keys, so what the other page holds is never touched (rule 32). No part: both, as before."""
        f = await request.form()
        g = lambda k: str(f.get(k, ""))[:400]
        num = lambda x: str(x)[:6].isascii() and str(x)[:6].isdecimal() and len(str(x)) <= 6
        part = g("part") if g("part") in ("words", "rhythm") else ""
        changes = {}
        if part in ("", "words"):
            order = []
            for k in prefs_mod.TABS:
                raw = g(f"order_{k}").strip()
                order.append((int(raw) if num(raw) else 99, prefs_mod.TABS.index(k), k))
            changes.update({
                "words": {k: g(f"w_{k}") for k in prefs_mod.WORD_KEYS},
                "tab_order": [k for _, _, k in sorted(order)],
                "tab_hidden": [k for k in ("crm", "pipeline") if g(f"hide_{k}") == "yes"],
                **({"start_tab": g("start_tab")} if g("start_tab") and g("start_tab") != scope.prefs().get("start_tab") else {}),
                **({"second_language": "nl" if g("second_language") == "nl" else ""} if scope.start_lean() and "second_language" in f else {}),
            })
        wd = g("waiting_days").strip()
        try:
            if part in ("", "rhythm"):
                if wd and not num(wd):
                    raise prefs_mod.PrefError("Waiting days is a number from 1 to 90.")
                changes.update({
                    "waiting_days": int(wd) if wd else None,
                    "morning_days": sorted({int(x) for x in f.getlist("mday")[:7] if num(x) and int(x) <= 6}),
                    "vip": [a for a in str(f.get("vip", ""))[:6000].replace(",", "\n").split() if a][:60],
                    "needs_mailboxes": [int(x) for x in f.getlist("needs_mailbox")[:20] if num(x)]
                    if len(f.getlist("needs_mailbox")) != len(scope.mailboxes()) else [],
                })
            scope.set_prefs(changes)
        except prefs_mod.PrefError as e:
            raise HTTPException(400, str(e))
        return RedirectResponse("/settings?page=" + ("morning" if part == "rhythm" else "words") + "&prefs=1&saved=1", status_code=303)

    @app.post("/settings/prefs/reset")
    def settings_prefs_reset(scope=Depends(scope_for)):
        scope.reset_prefs()
        return RedirectResponse("/settings?page=words&prefs=1&saved=1", status_code=303)

    # --- starter packs (slice 47) ---
    def _pack_ids(form):
        return [str(x)[:30] for x in form.getlist("pack")[:10]]

    @app.get("/start")
    def start_page(request: Request, scope=Depends(scope_for)):
        return render(request, "start.html", user=scope.user, packs=scope.pack_list(), runs=scope.pack_runs(),
                      first=request.query_params.get("first") == "1", preview=None, chosen=[],
                      kept=", ".join(x for x in request.query_params.get("kept", "").split(",") if x in ("category", "tag", "board")))

    @app.post("/start/preview")
    async def start_preview(request: Request, scope=Depends(scope_for)):
        f = await request.form()
        ids, first = _pack_ids(f), f.get("first") == "1"
        try:
            pv = scope.pack_preview(ids)
        except ValueError as e:
            return render(request, "start.html", user=scope.user, packs=scope.pack_list(), runs=scope.pack_runs(),
                          first=f.get("first") == "1", preview=None, chosen=[], kept="", error=str(e), status=400)
        return render(request, "start.html", user=scope.user, packs=scope.pack_list(), runs=scope.pack_runs(),
                      first=first, preview=pv, chosen=ids, kept="")

    @app.post("/start/apply")
    async def start_apply(request: Request, scope=Depends(scope_for)):
        f = await request.form()
        ids = _pack_ids(f)
        try:
            scope.pack_apply(ids)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if f.get("first") == "1":                      # first sign-in: on to connecting a mailbox
            return RedirectResponse("/mailboxes/new", status_code=303)
        return RedirectResponse("/start?done=1" + (f"&skipped={min(scope.skipped, 99)}" if scope.skipped else ""),
                                status_code=303)

    @app.post("/start/runs/{run_id}/undo")
    def start_undo(run_id: int, scope=Depends(scope_for)):
        res = scope.pack_undo(run_id)
        return RedirectResponse("/start?undone=1" + ("&kept=" + ",".join(sorted(set(res["kept"]))) if res["kept"] else ""),
                                status_code=303)

    # --- Getting started (a1, a14): a short list, skippable at every step, always reachable again ---
    START_BACK = {"/getting-started", "/m/today", "/"}

    def _start_back(f):
        b = str(f.get("back", ""))[:40]
        return b if b in START_BACK else "/getting-started"

    @app.get("/getting-started")
    def getting_started(request: Request, scope=Depends(scope_for)):
        st = scope.start_state()
        return render(request, "getting_started.html", user=scope.user, steps=scope.start_steps(),
                      closed=bool(st and st["closed"]), asked=bool(st and st["new"]))

    @app.post("/getting-started/skip")
    async def getting_started_skip(request: Request, scope=Depends(scope_for)):
        f = await request.form()
        try:
            scope.start_skip(str(f.get("step", ""))[:20])
        except ValueError:
            raise HTTPException(400, "Unknown step")
        return RedirectResponse(_start_back(f), status_code=303)

    @app.post("/getting-started/close")
    async def getting_started_close(request: Request, scope=Depends(scope_for)):
        f = await request.form()
        scope.start_close()
        return RedirectResponse(_start_back(f) if _start_back(f) != "/getting-started" else "/", status_code=303)

    @app.post("/getting-started/morning")
    async def getting_started_morning(request: Request, scope=Depends(scope_for)):
        f = await request.form()
        guess = unquote(request.cookies.get("mr_tz", ""))
        try:
            scope.start_morning(str(f.get("answer", ""))[:3], guess if datefmt.known_zone(guess) else "")
        except ValueError:
            raise HTTPException(400, "Answer yes or no")
        return RedirectResponse(_start_back(f), status_code=303)

    @app.get("/settings")
    def settings_page(request: Request, scope=Depends(scope_for)):
        return _settings_view(request, scope)

    # The settings popup: the pages in list order (General first, then the folded Advanced group).
    SETTINGS_PAGES = (("account", "Account", False), ("mailboxes", "Mailboxes", False), ("digest", "Digest", False),
                      ("morning", "Morning mail", False), ("look", "Look", False), ("ai", "AI", False),
                      ("form", "Contact form", False), ("data", "Your data", True), ("contacts", "Contacts", True),
                      ("pipeline", "Pipeline", True), ("words", "Words and tabs", True), ("apps", "Connected apps", True))
    SETTINGS_PAGE_IDS = {p[0] for p in SETTINGS_PAGES}
    # Old addresses and flags land on the right page: the flags redirected to /settings today, the section names
    # of the old accordion (#sec-... and #ai in the address are read by the page script from the same table).
    OLD_FLAG_PAGE = (("board", "pipeline"), ("board_undo", "pipeline"), ("prefs", "words"), ("password", "account"),
                     ("intake", "form"), ("welcome", "form"), ("tokens", "apps"), ("apps", "apps"), ("ai_error", "ai"),
                     ("undone", "contacts"))

    def _settings_open_page(request, refused_section=""):
        want = request.query_params.get("page", "")
        if want in SETTINGS_PAGE_IDS:
            return want, True
        if refused_section in SETTINGS_PAGE_IDS:
            return refused_section, True
        for flag, page in OLD_FLAG_PAGE:
            if request.query_params.get(flag):
                return page, True
        return "account", False

    def _settings_url(page, **flags):
        q = {"page": page, **{k: v for k, v in flags.items() if v not in (None, "")}}
        return "/settings?" + urlencode(q)

    def _settings_view(request, scope, status=200, welcome_form=None, welcome_error="", welcome_note="",
                       refused="", refused_section="", typed=None, typed_action=""):
        zones = list(morning.COMMON_ZONES)
        if scope.user.timezone not in zones:
            zones.insert(0, scope.user.timezone)
        used, limit = scope.ai_usage(utcnow())
        intake_info = scope.intake_state()
        page, explicit = _settings_open_page(request, refused_section)
        if welcome_form is not None or welcome_error or welcome_note:
            page, explicit = "form", True
        mailboxes = scope.mailboxes()
        prefs = scope.prefs()
        tags = scope.contact_tags()
        board_defs = scope.board_defs()
        conflicts = syncapi.open_conflicts(scope)
        api_tokens = scope.tokens()
        own = scope.own_ai_state()
        welcome = welcome_form or scope.welcome_state()
        problems = [m for m in mailboxes if m.last_error]
        words_changed = bool(any(prefs["words"].values()) or prefs["tab_hidden"] or prefs.get("start_tab") not in ("", "today", None))
        status_line = {
            "account": scope.user.email,
            "mailboxes": (f"{len(mailboxes)}" if mailboxes else "none yet") + (f", {len(problems)} with a problem" if problems else ""),
            "digest": (lambda n: f"{n} " + ("bucket" if n == 1 else "buckets"))(len(scope.categories())),
            "morning": ("on, " + scope.user.morning_time) if scope.user.morning_enabled else "off",
            "look": "this browser",
            "ai": "off" if not scope.user.ai_enabled else "drafts on",
            "form": "on" if intake_info["enabled"] else "off",
            "data": "support access " + ("on" if scope.support_status()["on"] else "off"),
            "contacts": f"{len(tags)} tags",
            "pipeline": f"{len(board_defs)} " + ("board" if len(board_defs) == 1 else "boards"),
            "words": "changed" if words_changed else "standard",
            "apps": f"{len(api_tokens)}" + (f", {len(conflicts)} to settle" if conflicts else ""),
        }
        bad = {"mailboxes": bool(problems), "apps": bool(conflicts)}
        show_apps = True                   # 20 Dec 2026 (owner): Connected apps is always in the Settings list
        pages = [{"id": i, "title": t, "adv": adv, "status": status_line[i], "bad": bad.get(i, False)}
                 for i, t, adv in SETTINGS_PAGES if i != "apps" or show_apps]
        return render(request, "settings/_fragment.html" if request.query_params.get("fragment") == "1" else "m/settings.html",
                      status=status, user=scope.user, view="settings", zones=zones,
                      replies_off=request.query_params.get("replies") == "off",
                      pages=pages, page=page, page_explicit=explicit, page_adv=any(p["adv"] and p["id"] == page for p in pages),
                      welcome_error=welcome_error, welcome_note=welcome_note,
                      refused=refused, typed_json=json.dumps(typed or {}), typed_action=typed_action,
                      ai_used=used, ai_limit=limit, own_ai=own, mailroom_ai=ai is not None, ai_error=ai_mod.ERROR_TEXT.get(request.query_params.get("ai_error", ""), ""), mailroom_limit=settings.ai_monthly_limit, ai_sort_limit=settings.ai_sort_monthly_limit,
                      ai_sort_used=scope.ai_sort_usage(utcnow())[0], ai_sort_unoffered=scope.ai_sort_unoffered(),
                      ai_providers=ai_mod.PROVIDERS, api_tokens=api_tokens,
                      show_lang=scope.start_lean(),
                      conflicts=conflicts, import_runs=scope.import_runs(),
                      undone=_undone_run(request, scope),
                      never=scope.sender_rule_rows(), tags=tags,
                      mailboxes=mailboxes, mb_counts={m.id: scope.message_count(m.id) for m in mailboxes},
                      welcome=welcome, welcome_names={},
                      corrections=scope.correction_rows(),
                      board_defs=board_defs, board_counts=scope.board_counts(),
                      board_undo=_board_undo(request, scope),
                      intake=intake_info, intake_qr=intake_mod.qr_svg(intake_info["link"]) if intake_info["link"] else "",
                      prefs=prefs, tab_rows=prefs_mod.tabs({**prefs, "tab_hidden": []}),
                      default_waiting_days=settings.waiting_days,
                      password_error=auth.PASSWORD_ERRORS.get(request.query_params.get("password", ""), ""),
                      password_done=auth.PASSWORD_DONE.get(request.query_params.get("password", ""), ""),
                      password_fresh=auth.session_is_fresh(scope.db, request.cookies.get(auth.SESSION_COOKIE)),
                      chipin_line_url=settings.donate_url if donate.line_due(scope.db, settings, scope.user) else "",
                      support=scope.support_status(), access_log=scope.access_log(),
                      payment_on=settings.payment_required, backup_days=settings.backup_days,
                      gone_by=(utcnow() + timedelta(days=settings.backup_days)).strftime("%d %B %Y"),
                      data_error=refused if refused_section == "data" else "", data_typed=(typed or {}).get("confirm", [""])[0] if typed else "",
                      tokens_full=request.query_params.get("tokens") == "full",
                      saved=request.query_params.get("saved") == "1")

    # Slice 67: Technical settings (the quiet line at the bottom of Settings): support access, staff access log,
    # how your data is protected.
    @app.get("/settings/technical")
    def technical_page(request: Request, scope=Depends(scope_for)):
        return RedirectResponse(_settings_url("data", saved=request.query_params.get("saved")), status_code=303)

    @app.post("/settings/password")
    def password_save(request: Request, current: str = Form(""), new: str = Form(""), again: str | None = Form(None),
                      remove: str = Form(""), scope=Depends(scope_for), db=Depends(get_db)):
        """Set, change or remove the optional account password. Errors travel as fixed codes."""
        token = request.cookies.get(auth.SESSION_COOKIE)
        if not password_tries.allow(("change", scope.user.id), 10, utcnow()):
            return RedirectResponse("/settings?page=account&password=tries", status_code=303)
        email = scope.user.email
        try:
            if remove == "yes":
                auth.remove_password(db, scope.user, current, token)
            else:
                auth.set_password(db, scope.user, new, new if again is None else again, current, token)
        except auth.PasswordRefused as e:
            return RedirectResponse("/settings?page=account&password=" + e.code, status_code=303)
        try:
            auth.password_notice(settings, mailer, email, removed=remove == "yes")
        except Exception as e:                 # the change stands; only the notice failed
            log.error("password notice failed error_type=%s", type(e).__name__)
        return RedirectResponse("/settings?page=account&password=" + ("removed" if remove == "yes" else "set"), status_code=303)

    @app.post("/settings/support")
    def support_switch(on: str = Form(""), scope=Depends(scope_for)):
        scope.set_support_access(on == "yes")
        return RedirectResponse("/settings?page=data&saved=1", status_code=303)

    @app.post("/settings")
    def settings_save(request: Request, morning_enabled: str | None = Form(None),
                      morning_time: str | None = Form(None), timezone: str | None = Form(None),
                      morning_form: str = Form(""), scope=Depends(scope_for)):
        """The morning mail (Morning mail page: yes/no and time) and the time zone (Account page) are two pages;
        a value that is not in the request keeps what is stored (rule 32)."""
        u = scope.user
        try:
            scope.update_morning(morning_enabled == "yes" if (morning_form or morning_enabled is not None) else u.morning_enabled,
                                 u.morning_time if morning_time is None else morning_time.strip(),
                                 u.timezone if timezone is None else timezone.strip())
        except ValueError:
            raise HTTPException(400, "Pick a time like 08:00 and a timezone from the list.")
        return RedirectResponse("/settings?page=" + ("account" if morning_time is None and not morning_form and morning_enabled is None else "morning") + "&saved=1", status_code=303)

    @app.post("/settings/intake")
    def settings_intake(intake_enabled: str = Form(""), display_name: str = Form(""), intro: str = Form(""),
                        auto_add: str = Form(""), scope=Depends(scope_for)):
        try:
            scope.set_intake(intake_enabled == "yes", display_name, intro, auto_add == "yes")
        except intake_mod.IntakeError as e:
            raise HTTPException(400, str(e))
        return RedirectResponse("/settings?page=form&intake=1&saved=1", status_code=303)

    def _welcome_refused(request, scope, e, enabled, mailbox_id, subject, body, labels, urls):
        """A refused save or test: the page again, with what was typed still in the boxes and the reason on top."""
        return _settings_view(request, scope, status=400, welcome_error=str(e), welcome_form=scope.preview_welcome(
            enabled, mailbox_id, subject, body, labels, urls))

    @app.post("/settings/welcome")
    def settings_welcome(request: Request, welcome_enabled: str = Form(""), mailbox_id: str = Form(""),
                         subject: str = Form(""), body: str = Form(""), link_label: list[str] = Form([]),
                         link_url: list[str] = Form([]), scope=Depends(scope_for)):
        try:
            scope.set_welcome(welcome_enabled == "yes", mailbox_id, subject, body, link_label, link_url)
        except welcome_mod.WelcomeError as e:
            return _welcome_refused(request, scope, e, welcome_enabled == "yes", mailbox_id, subject, body,
                                    link_label, link_url)
        return RedirectResponse("/settings?page=form&welcome=1&saved=1", status_code=303)

    @app.post("/settings/welcome/test")
    def settings_welcome_test(request: Request, welcome_enabled: str = Form(""), mailbox_id: str = Form(""),
                              subject: str = Form(""), body: str = Form(""), link_label: list[str] = Form([]),
                              link_url: list[str] = Form([]), scope=Depends(scope_for)):
        """Send me a test: what is typed, to the sending mailbox's own address only. Nothing is saved."""
        try:
            to = scope.send_welcome_test(mailbox_id, subject, body, link_label, link_url)
        except welcome_mod.WelcomeError as e:
            return _welcome_refused(request, scope, e, welcome_enabled == "yes", mailbox_id, subject, body,
                                    link_label, link_url)
        return _settings_view(request, scope, welcome_note=f"A test is on its way to {to}.",
                              welcome_form=scope.preview_welcome(welcome_enabled == "yes", mailbox_id, subject, body,
                                                                 link_label, link_url))

    @app.post("/settings/intake/regenerate")
    def settings_intake_regenerate(scope=Depends(scope_for)):
        try:
            scope.regenerate_intake()
        except intake_mod.IntakeError as e:
            raise HTTPException(400, str(e))
        return RedirectResponse("/settings?page=form&intake=1&saved=1", status_code=303)

    # --- "Let's stay in contact": the public form (slice 57, invariant 29) ---------------------------
    intake_ip = intake_mod.Limiter()
    intake_bad_ip = intake_mod.Limiter()

    def _intake_page(request, row, status=200, **ctx):
        resp = render(request, "phoneform.html", status=status, mode="guest", post_url=request.url.path.removesuffix("/thanks"),
                      limits=intake_mod.LIMITS, disciplines=None, who=row.display_name, intro=row.intro,
                      intake_link="", **{"form": {}, "error": "", "done": False, **ctx})
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp

    def _intake_open(request, token, db):
        """The row and owner for a live link, else the same plain 404 for unknown, switched-off or locked."""
        ip = request.client.host if request.client else "?"
        if not intake_bad_ip.allow(ip, intake_mod.IP_BAD_MAX, utcnow(), count=False):
            raise HTTPException(429, "Too many tries. Wait a few minutes.", headers={"Retry-After": "600"})
        found = intake_mod.lookup(db, token)
        if found is None or not payments.is_unlocked(db, settings, found[1]):
            intake_bad_ip.allow(ip, intake_mod.IP_BAD_MAX, utcnow())
            raise HTTPException(404, "Not found")
        TenantScope(db, found[1], settings, secretbox)    # the owner's scope: opens the name and intro they chose to show
        return found

    @app.get("/hi/{token}")
    def intake_form(request: Request, token: str, db=Depends(get_db)):
        row, _user = _intake_open(request, token, db)
        return _intake_page(request, row)

    @app.get("/hi/{token}/thanks")
    def intake_thanks(request: Request, token: str, db=Depends(get_db)):
        row, _user = _intake_open(request, token, db)
        return _intake_page(request, row, done=True)

    @app.post("/hi/{token}")
    async def intake_submit(request: Request, token: str, db=Depends(get_db)):
        row, user = _intake_open(request, token, db)
        now = utcnow()
        ip = request.client.host if request.client else "?"
        if not intake_ip.allow(ip, intake_mod.IP_MAX, now):
            if _wants_json(request):
                return JSONResponse({"error": "Too many tries. Please wait a few minutes."}, status_code=429)
            return _intake_page(request, row, status=429, error="Too many tries. Please wait a few minutes.")
        f = await request.form()
        as_json = _wants_json(request)
        thanks = JSONResponse({"ok": True}) if as_json else RedirectResponse(f"/hi/{token}/thanks", status_code=303)
        data = _form_data(f)
        if data["hp_check_field"].strip() or data["website"].strip():    # the honeypot: people leave it empty, scripts fill it
            return thanks
        try:
            entry = intake_mod.clean_entry(data, now.date())
        except intake_mod.IntakeError as e:
            if as_json:
                return JSONResponse({"error": str(e)}, status_code=400)
            return _intake_page(request, row, status=400, error=str(e), form=_form_keep(data))
        res = TenantScope(db, user, settings, secretbox).add_intake_entry(entry, now)
        if res != "ok":
            msg = ("This is getting a lot of answers right now. Please try again in a few minutes." if res == "flood"
                   else "This form is not taking more answers just now.")
            if as_json:
                return JSONResponse({"error": msg}, status_code=429)
            return _intake_page(request, row, status=429, error=msg)
        return thanks

    @app.post("/settings/ai")
    def settings_ai(ai_enabled: str = Form(""), ai_source: str = Form(""), scope=Depends(scope_for)):
        if ai_source in ("mailroom", "own"):         # validate first: nothing is half-applied
            try:
                scope.set_ai_source(ai_source == "own")
            except ai_mod.AiError as e:
                return RedirectResponse("/settings?page=ai&ai_error=" + (e.code or "unreachable"), status_code=303)
        scope.set_ai(ai_enabled == "yes")
        return RedirectResponse("/settings?page=ai&saved=1", status_code=303)

    @app.post("/settings/ai/sort")
    def settings_ai_sort(ai_sort: str = Form(""), scope=Depends(scope_for)):
        scope.set_ai_sort(ai_sort == "yes")
        return RedirectResponse("/settings?page=ai&saved=1", status_code=303)

    # Bring your own AI (slice 61). The key is checked with the provider, kept encrypted and never shown
    # again; errors are fixed wording (no provider text, no key). Demo accounts are refused by demo_guard.
    def _own_ai_done(fn):
        try:
            fn()
        except ai_mod.AiError as e:
            return RedirectResponse("/settings?page=ai&ai_error=" + (e.code or "unreachable"), status_code=303)
        except HTTPException:
            raise
        except Exception as e:
            log.warning("own ai failed error_type=%s", type(e).__name__)
            return RedirectResponse("/settings?page=ai&ai_error=unreachable", status_code=303)
        return RedirectResponse("/settings?page=ai&saved=1", status_code=303)

    @app.post("/settings/ai/key")
    def settings_ai_key(provider: str = Form(""), api_key: str = Form(""), scope=Depends(scope_for)):
        return _own_ai_done(lambda: scope.save_own_key(provider, api_key, own_ai_http))

    @app.post("/settings/ai/model")
    def settings_ai_model(model: str = Form(""), scope=Depends(scope_for)):
        return _own_ai_done(lambda: scope.set_own_model(model))

    @app.post("/settings/ai/test")
    def settings_ai_test(scope=Depends(scope_for)):
        return _own_ai_done(lambda: scope.test_own_key(own_ai_http))

    @app.post("/settings/ai/key/remove")
    def settings_ai_key_remove(scope=Depends(scope_for)):
        scope.remove_own_key()
        return RedirectResponse("/settings?page=ai&saved=1", status_code=303)

    # The unsubscribe link in each morning mail: opening it changes nothing,
    # the button on the page does (a POST, so mail scanners cannot trigger it).
    def _unsub_user(db, u, t):
        user = auth.get_user(db, int(u)) if u.isascii() and u.isdecimal() and len(u) <= 9 else None
        if user is None or not morning.unsubscribe_ok(settings.secret_key, user.id, t):
            return None
        return user

    @app.get("/unsubscribe")
    def unsubscribe_page(request: Request, u: str = "", t: str = "", db=Depends(get_db)):
        ok = _unsub_user(db, u, t) is not None
        return render(request, "unsubscribe.html", ok=ok, u=u if ok else "", t=t if ok else "",
                      done=False, status=200 if ok else 400)

    @app.post("/unsubscribe")
    def unsubscribe_do(request: Request, u: str = Form(""), t: str = Form(""),
                       db=Depends(get_db)):
        user = _unsub_user(db, u, t)
        if user is None:
            return render(request, "unsubscribe.html", ok=False, u="", t="", done=False,
                          status=400)
        TenantScope(db, user, settings, secretbox).update_morning(
            False, user.morning_time, user.timezone)
        return render(request, "unsubscribe.html", ok=True, u="", t="", done=True)

    # --- Help (public, so a locked or signed-out visitor can read it) -----------------
    HELP_PAGES = {"connect-errors", "why-waiting", "export", "delete", "limits"}
    contact_times = {}

    @app.get("/help")
    def help_index(request: Request, user=Depends(current_user)):
        return render(request, "help/index.html", user=user, providers=providers.PROVIDERS.values())

    @app.get("/help/ai")
    def help_ai(request: Request, user=Depends(current_user)):
        return render(request, "help/ai.html", user=user, limits=ai_text_limits(settings))

    @app.get("/help/connect/{provider}")
    def help_provider(request: Request, provider: str, user=Depends(current_user)):
        p = providers.PROVIDERS.get(provider)
        if p is None:
            raise HTTPException(404, "Not found")
        return render(request, "help/provider.html", user=user, provider=p,
                      note=providers.APP_PASSWORD_NOTE)

    @app.get("/help/contact")
    def help_contact(request: Request, user=Depends(require_user)):
        return render(request, "help/contact.html", user=user, message="")

    @app.post("/help/contact")
    def help_contact_send(request: Request, message: str = Form(""), user=Depends(require_user)):
        text = message.strip()
        now = utcnow()
        recent = [t for t in contact_times.get(user.id, []) if now - t < timedelta(hours=1)]
        if not text or len(text) > 5000:
            return render(request, "help/contact.html", user=user, message=text[:5000], status=400,
                          error="Write a message of up to 5000 characters.")
        if len(recent) >= 5:
            return render(request, "help/contact.html", user=user, message=text, status=429,
                          error="That is a lot of messages in an hour. Please try again later.")
        # One mail to us, nothing back to the user (no auto-reply). Only ids in the log.
        try:
            mailer.send(settings.support_email, "Mailroom help request",
                        f"From account {user.id} ({user.email}). Reply to this address.\n\n{text}\n",
                        headers={"Reply-To": user.email})
        except Exception as e:
            log.warning("support message failed error_type=%s", type(e).__name__)
            return render(request, "help/contact.html", user=user, message=text, status=503,
                          error="Your message could not be sent right now. Please try again in a few minutes.")
        contact_times[user.id] = recent + [now]
        log.info("support message sent user_id=%s", user.id)
        return render(request, "help/contact.html", user=user, sent=True)

    @app.get("/help/{topic}")
    def help_topic(request: Request, topic: str, user=Depends(current_user)):
        if topic not in HELP_PAGES:
            raise HTTPException(404, "Not found")
        return render(request, f"help/{topic}.html", user=user, limit=settings.mailbox_limit,
                      ai_limit=settings.ai_monthly_limit, months=settings.retention_days // 30)

    # --- Health (public, for the load balancer / uptime check; no data) -------------
    @app.get("/health")
    def health(db=Depends(get_db)):
        try:
            db.execute(__import__("sqlalchemy").text("SELECT 1"))
        except Exception as e:
            log.warning("health check failed error_type=%s", type(e).__name__)
            return JSONResponse({"status": "down"}, status_code=503)
        return {"status": "ok"}

    # --- Payment ---------------------------------------------------------------------
    @app.post(payments.WEBHOOK_PATH)
    async def payment_webhook(request: Request, db=Depends(get_db)):
        # No cookie, no CSRF token: the provider's HMAC signature over the raw body is the only way in.
        declared = request.headers.get("content-length", "")
        if declared.isascii() and declared.isdecimal() and int(declared) > payments.MAX_BODY:
            return JSONResponse({"detail": "too large"}, status_code=413)
        chunks, size = [], 0
        async for chunk in request.stream():                  # never buffer more than the cap
            size += len(chunk)
            if size > payments.MAX_BODY:
                return JSONResponse({"detail": "too large"}, status_code=413)
            chunks.append(chunk)
        raw = b"".join(chunks)
        if not payments.verify_signature(settings.stripe_webhook_secret, raw, request.headers.get("stripe-signature")):
            if request.headers.get("stripe-signature"):  # a provider call with a wrong signature: the operator hears about repeats
                alerts.record_webhook_failure(settings.state_dir)
            return JSONResponse({"detail": "invalid"}, status_code=401)
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            alerts.record_webhook_failure(settings.state_dir)
            return JSONResponse({"detail": "invalid"}, status_code=400)
        outcome, buyer = payments.apply_event_ex(db, settings, payload)
        buyer = auth.clean_email(buyer)
        if buyer:
            # The buyer gets their sign-in link at once, so a stranger needs nobody's help.
            # Only the first delivery of a paid order gets here, so no second mail.
            try:
                await run_in_threadpool(auth.request_link, db, settings, mailer, buyer,
                                        next_path="/mailboxes/new", welcome=True)   # SMTP must not block the event loop
            except Exception as e:                            # the order is recorded either way
                log.warning("welcome mail failed error_type=%s", type(e).__name__)
        log.info("payment webhook outcome=%s", outcome)
        return {"status": outcome}

    @app.get("/unlock")
    def unlock_page(request: Request, user=Depends(require_user), db=Depends(get_db)):
        # An admin may look at the Buy page even when unlocked (?preview=1): the Buy button is shown disabled.
        preview = request.query_params.get("preview") == "1" and user.email.lower() in settings.admin_emails
        if payments.is_unlocked(db, settings, user) and not preview:
            return RedirectResponse("/", status_code=303)
        buy = settings.checkout_url
        if buy and not preview:                   # prefill the buyer's email and carry the account id
            from urllib.parse import urlencode
            buy += ("&" if "?" in buy else "?") + urlencode({"prefilled_email": user.email,
                                                              "client_reference_id": user.id})
        return render(request, "unlock.html", user=user, checkout_url=buy, preview=preview,
                      price=f"{settings.price_cents / 100:.0f}", bad=request.query_params.get("bad") == "1")

    @app.post("/unlock")
    def unlock_redeem(code: str = Form(""), user=Depends(require_user), db=Depends(get_db)):
        if payments.is_unlocked(db, settings, user) or payments.redeem(db, user, code):
            return RedirectResponse("/", status_code=303)
        return RedirectResponse("/unlock?bad=1", status_code=303)

    @app.post("/admin/invites")
    def admin_invites(request: Request, count: str = Form("1"), user=Depends(require_user),
                      db=Depends(get_db)):
        if user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        n = int(count) if count.isascii() and count.isdecimal() and len(count) <= 3 else 1
        codes = payments.new_invite_codes(db, n)
        admin.log_action(db, "admin_invites", user.id)
        return render(request, "invites.html", user=user, codes=codes)

    @app.post("/admin/beta-invite")
    async def admin_beta_invite(request: Request, email: str = Form(""), user=Depends(require_user),
                          db=Depends(get_db)):
        if user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        address = auth.clean_email(email)
        if not address:
            raise HTTPException(400, "Enter a valid email address.")
        if isinstance(mailer, ConsoleMailer):          # the dev mailer would print the address and the code
            raise HTTPException(503, "Mail is not set up on this server (MAIL_BACKEND), so no invitation was sent.")
        code = payments.new_invite_codes(db, 1, email=address)[0]    # only this address can use it
        subject, body = beta.invite_mail(settings, code, auth.new_invite_link(db, settings, address, code))
        try:
            await run_in_threadpool(mailer.send, address, subject, body,
                                    headers={"Reply-To": settings.support_email})
        except Exception as e:
            payments.discard_invite_code(db, code)       # nobody got it, so it must not stay valid
            log.warning("beta invite failed error_type=%s", type(e).__name__)
            raise HTTPException(503, "The invitation could not be sent. Try again in a few minutes.")
        admin.log_action(db, "admin_beta_invite", user.id)
        log.info("beta invite sent")
        return RedirectResponse("/admin?invited=1", status_code=303)

    @app.post("/admin/google-button")
    def admin_google_button(request: Request, on: str = Form(""), user_id: str = Form(""), email: str = Form(""),
                            user=Depends(require_user), db=Depends(get_db)):
        if user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        uid = int(user_id) if user_id.isascii() and user_id.isdecimal() and len(user_id) <= 9 else None
        done = admin.set_google_mail(db, user.id, on == "1", user_id=uid, email=email[:320])
        return RedirectResponse(f"/admin?google={'ok' if done else 'none'}#google", status_code=303)

    # --- /buy: the one door to the EUR 50 Stripe Payment Link (public, no login) ------------------------
    @app.get("/buy")
    def buy(request: Request):
        if settings.checkout_url:
            return RedirectResponse(settings.checkout_url, status_code=303)
        return render(request, "buy_missing.html")

    # --- the private friends link (21 Dec 2026, owner decision): free access by a link Guy hands out ----
    friends_ip = intake_mod.Limiter(window=timedelta(hours=1))

    def _friends_page(request, status=200, **ctx):
        resp = render(request, "friends.html", status=status, plain_frame=True, **ctx)
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp

    @app.get(beta.FRIENDS_PATH)
    def friends_page(request: Request):
        if not settings.friends_link:
            raise HTTPException(404, "Not Found")
        return _friends_page(request)

    @app.post(beta.FRIENDS_PATH)
    async def friends_invite(request: Request, email: str = Form(""), consent: str = Form(""), db=Depends(get_db)):
        """Exactly the old waitlist flow, behind a private link. The same answer page whatever happens
        (account, invited before, a limit, a mail that failed), so it reveals nothing."""
        if not settings.friends_link:
            raise HTTPException(404, "Not Found")
        if consent != "yes":
            return _friends_page(request, status=400, error="Please tick the box to get your link.", email=email[:254])
        same = _friends_page(request, done=True)
        ip, now = request.client.host if request.client else "?", utcnow()
        if not friends_ip.allow(ip, beta.FRIENDS_IP_PER_HOUR, now):
            log.info("friends invite skipped reason=ip_limit")
            return same
        address = auth.clean_email(email)
        if not address or isinstance(mailer, ConsoleMailer):
            log.info("friends invite skipped reason=%s", "bad_address" if not address else "no_mailer")
            return same
        reason = beta.invite_should_go(db, settings, address, now)
        if reason:
            log.info("friends invite skipped reason=%s", reason)
            return same
        code = payments.new_invite_codes(db, 1, email=address, google_mail=True)[0]   # only this address can use it
        subject, body = beta.friends_mail(settings, code, auth.new_invite_link(db, settings, address, code))
        try:
            await run_in_threadpool(mailer.send, address, subject, body,
                                    headers={"Reply-To": settings.support_email})
        except Exception as e:
            payments.discard_invite_code(db, code)        # nobody got it, so it must not stay valid
            log.warning("friends invite failed error_type=%s", type(e).__name__)
            return same
        log.info("friends invite sent")
        return same

    @app.post(WAITLIST_PATH)
    async def waitlist_invite(email: str = Form(""), now_uses: str = Form("", alias="now"), db=Depends(get_db)):
        """A waitlist signup on the site: send that address its own beta invite at once.
        Same answer whatever happens, so the door says nothing about who has an account."""
        same = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        address = auth.clean_email(email)
        if not address or isinstance(mailer, ConsoleMailer):
            return same
        reason = beta.waitlist_should_invite(db, settings, address, utcnow())
        if reason:
            log.info("waitlist invite skipped reason=%s", reason)
            return same
        code = payments.new_invite_codes(db, 1, email=address)[0]      # only this address can use it
        subject, body = beta.waitlist_mail(settings, code, auth.new_invite_link(db, settings, address, code), now_uses[:200])
        try:
            await run_in_threadpool(mailer.send, address, subject, body,
                                    headers={"Reply-To": settings.support_email})
        except Exception as e:
            payments.discard_invite_code(db, code)        # nobody got it, so it must not stay valid
            log.warning("waitlist invite failed error_type=%s", type(e).__name__)
            return JSONResponse({"ok": False}, status_code=503, headers={"Cache-Control": "no-store"})
        log.info("waitlist invite sent")
        return same

    @app.get("/admin/feedback/{feedback_id}/screenshot")
    def admin_feedback_shot(feedback_id: int, user=Depends(current_user), db=Depends(get_db)):
        if user is None or user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        data, kind = admin.feedback_shot(db, feedback_id, admin_id=user.id, now=utcnow())     # logged for that user
        if data is None:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        return Response(data, media_type=kind, headers={"Content-Disposition": "inline",
                                                        "X-Content-Type-Options": "nosniff"})

    # --- Feedback button, check-in opt-out ------------------------------------------
    @app.get("/feedback")
    def feedback_page(request: Request, user=Depends(require_user)):
        return render(request, "feedback.html", user=user,
                      screen=beta.clean_screen(request.query_params.get("from", "")))

    @app.post("/feedback")
    async def feedback_send(request: Request, text: str = Form(""), screen: str = Form(""),
                            shot: UploadFile | None = File(None), attach: str = Form(""), scope=Depends(scope_for)):
        text = text.strip()
        screen = beta.clean_screen(screen)
        def again(msg, status=400):
            return render(request, "feedback.html", user=scope.user, screen=screen, text=text,
                          error=msg, status=status)
        if not text or len(text) > beta.FEEDBACK_MAX_CHARS:
            return again(f"Write what happened, up to {beta.FEEDBACK_MAX_CHARS} characters.")
        data, kind = b"", ""
        if shot is not None and shot.filename and attach != "yes":     # b14: never taken without the tick, never dropped in silence
            return again("You chose a picture but did not tick the box. Tick it to send the picture, or send the note without it.")
        if shot is not None and shot.filename and attach == "yes":     # slice 67: only with the tick
            data = await shot.read(beta.SCREENSHOT_MAX + 1)
            kind = beta.screenshot_type(data)
            if len(data) > beta.SCREENSHOT_MAX or kind is None:
                return again("The screenshot must be a PNG or JPEG picture under 1 MB.")
        row = scope.add_feedback(text, screen, data, kind, utcnow())
        if row is None:
            return again("That is a lot of notes for one day. Please try again tomorrow.", 429)
        try:      # one mail to us, nothing back (no auto-reply); the note is the user's own words
            if not isinstance(mailer, ConsoleMailer):        # the dev mailer would print it
                await run_in_threadpool(
                    mailer.send, settings.support_email, "Mailroom feedback",
                    f"Feedback #{row.id} from account {scope.user.id} ({scope.user.email}), "
                    f"screen {screen or 'unknown'}"
                    f"{', with a screenshot (see the admin page)' if data else ''}.\n\n{text}\n",
                    headers={"Reply-To": scope.user.email})
        except Exception as e:
            log.warning("feedback mail failed error_type=%s", type(e).__name__)
        log.info("feedback saved id=%s user_id=%s", row.id, scope.user.id)
        return render(request, "feedback.html", user=scope.user, sent=True)

    @app.get("/checkin/stop")
    def checkin_stop_page(request: Request, u: str = "", t: str = "", db=Depends(get_db)):
        ok = bool(u.isascii() and u.isdecimal() and len(u) <= 9 and beta.optout_ok(settings.secret_key, int(u), t))
        return render(request, "checkin_stop.html", ok=ok, u=u if ok else "", t=t if ok else "",
                      done=False, status=200 if ok else 400)

    @app.post("/checkin/stop")
    def checkin_stop_do(request: Request, u: str = Form(""), t: str = Form(""), db=Depends(get_db)):
        ok = bool(u.isascii() and u.isdecimal() and len(u) <= 9 and beta.optout_ok(settings.secret_key, int(u), t))
        if ok:
            auth.set_checkin_optout(db, int(u))
        return render(request, "checkin_stop.html", ok=ok, u="", t="", done=ok, status=200 if ok else 400)

    # --- Admin: counts and measures, for ADMIN_EMAILS only ---------------------------
    @app.get("/admin")
    def admin_page(request: Request, user=Depends(current_user), db=Depends(get_db)):
        # Anyone who is not an admin (signed in or not) gets exactly what an unknown path gets.
        if user is None or user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        return render(request, "admin.html", user=user,
                      data=admin.collect(db, settings, secretbox, utcnow()), invited=request.query_params.get("invited") == "1",
                      google_done=request.query_params.get("google", ""),
                      pay=payments.counts(db), ending=ending.load(settings), end_text=_end_text(), unreached=_unreached(),
                      ending_ok=bool(settings.state_dir), end_phrase=ending.PHRASE,
                      end_error="",
                      end_days=ending.NOTICE_DAYS)

    def _end_text():
        st = ending.load(settings)
        return ending.date_text(st) if st else ""

    def _unreached():
        st = ending.load(settings)
        return ending.unreached(st) if st else []

    @app.post("/admin/end")
    def admin_end(request: Request, phrase: str = Form(""), user=Depends(require_user), db=Depends(get_db)):
        if user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        try:
            ending.announce(settings, phrase, utcnow())
        except ending.EndingError as e:
            return render(request, "admin.html", user=user, status=400,
                          data=admin.collect(db, settings, secretbox, utcnow()), pay=payments.counts(db),
                          ending=ending.load(settings), end_text=_end_text(), unreached=_unreached(), ending_ok=bool(settings.state_dir),
                          end_phrase=ending.PHRASE, end_days=ending.NOTICE_DAYS, end_error=str(e))
        admin.log_action(db, "admin_end", user.id)
        return RedirectResponse("/admin", status_code=303)

    @app.post("/admin/end/cancel")
    def admin_end_cancel(request: Request, user=Depends(require_user), db=Depends(get_db)):
        if user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")          # the same page as any unknown address
        try:
            ending.cancel(settings, utcnow())
        except ending.EndingError as e:
            return render(request, "admin.html", user=user, status=400,
                          data=admin.collect(db, settings, secretbox, utcnow()), pay=payments.counts(db),
                          ending=ending.load(settings), end_text=_end_text(), unreached=_unreached(), ending_ok=bool(settings.state_dir),
                          end_phrase=ending.PHRASE, end_days=ending.NOTICE_DAYS, end_error=str(e))
        admin.log_action(db, "admin_end_cancel", user.id)
        return RedirectResponse("/admin", status_code=303)

    @app.get("/admin/support/{user_id}")
    def admin_support_view(request: Request, user_id: int, user=Depends(current_user), db=Depends(get_db)):
        """Slice 67: only while that user allows support access (24 hours, their own switch); every look is logged
        for them. Otherwise exactly the page an unknown address gets."""
        if user is None or user.email.lower() not in settings.admin_emails:
            raise HTTPException(404, "Not Found")
        view = supportview.support_view(db, settings, secretbox, user_id, user.id, utcnow())
        if view is None:
            raise HTTPException(404, "Not Found")
        return render(request, "admin_support.html", user=user, view=view)

    @app.get("/admin/")
    def admin_slash():
        raise HTTPException(404, "Not Found")          # the same page as any unknown address

    # --- Legal pages (public) -----------------------------------------------------
    def legal_page(name):
        def page(request: Request, user=Depends(current_user)):
            return render(request, f"legal/{name}.html", user=user, limits=legal_limits(settings),
                          price=f"{settings.price_cents / 100:.0f}")
        return page
    for _name in ("privacy", "terms", "subprocessors", "dpa", "security"):
        app.add_api_route(f"/{_name}", legal_page(_name), methods=["GET"])

    # --- Your data ---------------------------------------------------------------
    def zip_response(scope):
        body = export.make_zip(scope.export_data())
        return Response(body, media_type="application/zip", headers={
            "Content-Disposition": 'attachment; filename="mailroom-data.zip"'})

    @app.get("/data")
    def data_page(request: Request, scope=Depends(scope_for), db=Depends(get_db)):
        # Your data is a page of the settings popup. A locked account (rule 13) has no popup: it keeps the plain page.
        if scope.user.is_demo or (settings.payment_required and not payments.is_unlocked(db, settings, scope.user)):
            return _data_view(request, scope)
        return RedirectResponse(_settings_url("data", saved=request.query_params.get("saved")), status_code=303)

    def _data_view(request, scope, status=200, error="", typed=""):
        gone = utcnow() + timedelta(days=settings.backup_days)
        return render(request, "data.html", user=scope.user, status=status, error=error, typed=typed, backup_days=settings.backup_days,
                      payment_on=settings.payment_required, access_log=scope.access_log(),
                      support=scope.support_status(),
                      gone_by=gone.strftime("%d %B %Y"))

    @app.get("/data/export.zip")
    def data_export(scope=Depends(scope_for)):
        return zip_response(scope)

    @app.get("/data/download")
    def data_download(request: Request, e: str = "", t: str = "", scope=Depends(scope_for)):
        # The link in the monthly mail: expires after 7 days, needs sign-in.
        if not export.link_ok(settings.secret_key, scope.user.id, e, t, utcnow()):
            raise HTTPException(404, "This download link has expired. Get a fresh one on Your data.")
        return zip_response(scope)

    @app.post("/data/monthly")
    def data_monthly(monthly: str = Form(""), scope=Depends(scope_for)):
        scope.set_export_monthly(monthly == "yes")
        if settings.payment_required and not payments.is_unlocked(scope.db, settings, scope.user):
            return RedirectResponse("/data", status_code=303)     # a locked account keeps the plain Your data page (rule 13)
        return RedirectResponse("/settings?page=data&saved=1", status_code=303)

    @app.get("/data/changes")
    def data_changes(request: Request, scope=Depends(scope_for)):
        return render(request, "changes.html", user=scope.user, rows=scope.change_journal())

    @app.post("/data/delete")
    def data_delete(request: Request, confirm: str = Form(""), scope=Depends(scope_for)):
        if confirm.strip().lower() != "delete":
            msg = "Type the word delete to confirm."
            if settings.payment_required and not payments.is_unlocked(scope.db, settings, scope.user):
                return _data_view(request, scope, status=400, error=msg, typed=confirm[:40])
            return _settings_view(request, scope, status=400, refused=msg, refused_section="data",
                                  typed={"confirm": [confirm[:40]]}, typed_action="/data/delete")
        scope.delete_everything()
        resp = render(request, "deleted.html", user=None, backup_days=settings.backup_days,
                      gone_by=(utcnow() + timedelta(days=settings.backup_days)).strftime("%d %B %Y"))
        resp.delete_cookie(auth.SESSION_COOKIE, path="/")
        return resp

    # --- Sign in with Google for a mailbox (googlemail.py; not the login above) -------------------------------
    def google_page(request, user, message, status=400, buttons=(), mailbox_id=None):
        """A plain page with what happened and what to press. `buttons`: (label, kind, value), kind one of
        "google" (sign in), "hint" (which mailbox), "code"/"nohop" (the code screens), "use" (a kept code)."""
        return render(request, "google_result.html", user=user, status=status, message=message,
                      buttons=buttons, mailbox_id=mailbox_id)

    @app.post("/mailboxes/google/start")
    def google_mail_start(request: Request, email: str = Form(""), mailbox_id: str = Form(""),
                          scope=Depends(scope_for)):
        if gmail is None:
            return google_page(request, scope.user, "Sign in with Google is not switched on here.")
        if not googlemail.allowed(settings, scope.user):
            raise HTTPException(403, "Sign in with Google is not switched on for your account.")
        if not ai_limiter.allow(("gmail", scope.user.id), 20, 600, time.time()):
            return google_page(request, scope.user, "Too many tries. Please wait a few minutes.", 429)
        box_id = None
        if mailbox_id:                              # "Sign in with Google" again, for this mailbox only
            plain = mailbox_id.isascii() and mailbox_id.isdecimal() and len(mailbox_id) <= 9   # "²".isdigit() is true
            box = scope.mailbox(int(mailbox_id) if plain else 0)     # 404 if not yours
            if box.auth_type != "google":
                raise HTTPException(404, "Not found")
            box_id, address = box.id, box.username
        else:
            address = auth.clean_email(email)
            if address is None:
                return render(request, "connect.html", user=scope.user, status=400, typed=email[:320],
                              error="Type your whole email address, like name@example.com.")
            if scope.gmail_connected(address):
                return google_page(request, scope.user, ALREADY_CONNECTED)
            if scope.mailbox_count() >= settings.mailbox_limit:
                return google_page(request, scope.user, f"You can connect up to {settings.mailbox_limit} "
                                   "mailboxes. Remove one to add another.")
            if not googlemail.may_offer(scope.db, settings, scope.user, address):
                return provider_form(request, scope, providers.PROVIDERS["gmail"], address, code_only=True)
        verifier, challenge = msauth.pkce_pair()
        state = scope.start_google_mail(verifier, address, box_id)
        return RedirectResponse(gmail.authorize_url(state, challenge, address), status_code=303)

    @app.post("/mailboxes/google/hint")
    def google_hint_start(request: Request, email: str = Form(""), scope=Depends(scope_for)):
        """"First show Google which mailbox you mean": asks for the address only (openid email)."""
        address = auth.clean_email(email)
        if address is None:
            return render(request, "connect.html", user=scope.user, status=400, typed=email[:320],
                          error="Type your whole email address, like name@example.com.")
        if gmail is None:
            return provider_form(request, scope, providers.PROVIDERS["gmail"], address, code_only=True)
        if scope.gmail_connected(address):
            return google_page(request, scope.user, ALREADY_CONNECTED)
        if not ai_limiter.allow(("gmail", scope.user.id), 20, 600, time.time()):
            return google_page(request, scope.user, "Too many tries. Please wait a few minutes.", 429)
        verifier, challenge = msauth.pkce_pair()
        state = scope.start_google_mail(verifier, address, hint=True)
        return RedirectResponse(gmail.hint_url(state, challenge, address), status_code=303)

    def google_hint_callback(request, code, state, error, db):
        user = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
        if user is None:
            return render(request, "login.html", status=400,
                          error="Log in to Mailroom first, then connect your mailbox again.")
        gone = "This Google page has expired or was already used. Go to Add a mailbox and start again."
        if gmail is None or user.is_demo or not payments.is_unlocked(db, settings, user):
            return google_page(request, user, gone)
        scope = TenantScope(db, user, settings, secretbox)
        crypto.store_new_key(db)
        pending = scope.finish_google_mail(state, hint=True)
        if pending is None:
            return google_page(request, user, gone)
        verifier, _box, typed = pending
        without = ("Get the code without this step", "nohop", typed)

        def stop(message, buttons=(("Try again", "hint", typed), without)):
            return google_page(request, user, message, buttons=buttons)
        if error or not code:
            return stop("You stopped at Google. Nothing was connected.")
        try:
            tokens = gmail.exchange_code(code, verifier)
        except googlemail.GoogleMailError:
            log.warning("google address check failed error_type=GoogleMailError")
            return stop("Google did not accept the request. Nothing was connected.")
        if not tokens.email or not tokens.verified:
            return stop("Google did not confirm an email address. Nothing was connected.")
        scope.add_google_address(tokens.email)
        if googlemail.same_key(tokens.email) != googlemail.same_key(typed):
            return stop(f"You chose {tokens.email} at Google, not {typed}.",
                        (("Choose again", "hint", typed), (f"Connect {tokens.email}", "hint", tokens.email)))
        number = request.query_params.get("authuser", "")
        number = number if number.isascii() and number.isdigit() and len(number) <= 2 else ""
        sealed = secretbox.encrypt(json.dumps({"a": tokens.email, "n": number, "x": time.time() + 1800}), user.id)
        resp = RedirectResponse("/mailboxes/new/gmail-code", status_code=303)
        resp.set_cookie(GCODE_COOKIE, sealed, max_age=1800, httponly=True, samesite="lax",
                        secure=settings.secure_cookies, path="/mailboxes")
        return resp

    def google_mail_callback(request, code, state, error, db):
        user = auth.user_for_session(db, request.cookies.get(auth.SESSION_COOKIE))
        if user is None:
            return render(request, "login.html", status=400,
                          error="Log in to Mailroom first, then connect your mailbox again.")
        gone = "This Google page has expired or was already used. Go to Add a mailbox and start again."
        if (gmail is None or user.is_demo or not googlemail.allowed(settings, user)
                or not payments.is_unlocked(db, settings, user)):
            return google_page(request, user, gone)
        scope = TenantScope(db, user, settings, secretbox)
        crypto.store_new_key(db)
        scope.ms, scope.gm = ms, gmail
        pending = scope.finish_google_mail(state)
        if pending is None:
            return google_page(request, user, gone)
        verifier, mailbox_id, typed = pending
        again = [("Try again", "google", typed)] + ([] if mailbox_id else [("Use a code instead", "code", typed)])
        def stop(message, buttons=again):
            return google_page(request, user, message, buttons=buttons, mailbox_id=mailbox_id)
        if error in ("admin_policy_enforced", "org_internal"):
            return stop("Your organisation must allow Mailroom first. Ask your administrator.")
        if error or not code:
            return stop("You stopped at Google. Nothing was connected.")
        try:
            tokens = gmail.exchange_code(code, verifier)
        except googlemail.GoogleMailError as e:
            log.warning("google mailbox sign-in failed error_type=GoogleMailError")
            return stop(str(e) if "Could not reach" in str(e) else
                        "Google did not accept the request. Nothing was connected.")
        if tokens.has_mail and tokens.verified and tokens.email:
            googlemail.record_seat(db, settings, tokens.email)
        if tokens.verified and tokens.email:
            scope.add_google_address(tokens.email)
        if not tokens.email or not tokens.verified:
            return stop("Google did not confirm an email address. Nothing was connected.")
        if not tokens.has_mail:
            return stop("Google did not give Mailroom access to your mail. Try again and tick the box for Gmail.")
        if not tokens.refresh_token:
            return stop("Google did not give Mailroom a lasting permission. Nothing was connected.")
        if googlemail.same_key(tokens.email) != googlemail.same_key(typed):
            buttons = [("Choose again", "google", typed)]
            if not mailbox_id:
                buttons.append((f"Connect {tokens.email}", "google", tokens.email))
            return stop(f"You chose {tokens.email} at Google, not {typed}.", buttons)
        if mailbox_id is None and scope.gmail_connected(tokens.email):
            return google_page(request, user, ALREADY_CONNECTED)
        ok, _message = connection_tester(dict(
            label=tokens.email, imap_host=googlemail.IMAP_HOST, imap_port=googlemail.IMAP_PORT,
            username=tokens.email, password="", access_token=tokens.access_token, smtp_host="",
            smtp_port=googlemail.SMTP_PORT))
        if not ok:
            return stop("Google let you in, but the mailbox did not open. If this is a work account, your "
                        "organisation may have switched access from other apps (IMAP) off. Ask your administrator.")
        try:
            scope.save_google_mailbox(tokens.email, tokens.refresh_token, mailbox_id)
        except MailboxLimitReached:
            return google_page(request, user, f"You can connect up to {settings.mailbox_limit} mailboxes. "
                               "Remove one to add another.")
        except ValueError:
            return stop("That is a different Google account than this mailbox. Choose the same one.")
        return RedirectResponse("/mailboxes?saved=1" if mailbox_id else "/?connected=1", status_code=303)

    # --- Sign in with Microsoft ----------------------------------------------
    redirect_uri = settings.base_url + "/mailboxes/microsoft/callback"

    def ms_error(request, scope, message):
        return render(request, "error.html", user=scope.user, status=400,
                      title="Sign in with Microsoft", message=message)

    @app.post("/mailboxes/microsoft/start")
    def microsoft_start(request: Request, mailbox_id: str = Form(""), email: str = Form(""),
                        scope=Depends(scope_for)):
        if ms is None:
            return ms_error(request, scope, "Sign in with Microsoft is not set up yet.")
        verifier, challenge = msauth.pkce_pair()
        box_id = int(mailbox_id) if mailbox_id.isdigit() else None
        state = scope.start_oauth(verifier, box_id)
        hint = scope.mailbox(box_id).username if box_id is not None else (auth.clean_email(email) or "")
        return RedirectResponse(ms.authorize_url(state, challenge, redirect_uri, hint),
                                status_code=303)

    @app.get("/mailboxes/microsoft/callback")
    def microsoft_callback(request: Request, code: str = "", state: str = "",
                           error: str = "", error_description: str = "", scope=Depends(scope_for)):
        pending = scope.finish_oauth(state) if ms is not None else None
        if pending is None:
            return ms_error(request, scope, "This sign-in link has expired or was already "
                            "used. Go to Add a mailbox and start again.")
        verifier, mailbox_id = pending
        if error or not code:
            # Only fixed codes are looked for; Microsoft's own text is never shown or logged.
            if error == "consent_required" or any(c in error_description for c in
                                                  ("AADSTS90093", "AADSTS90094", "AADSTS90095")):
                return ms_error(request, scope, "Your organisation's administrator must approve Mailroom first. "
                                "Ask them, then try again. Nothing was connected.")
            return ms_error(request, scope, "Microsoft sign-in was cancelled or refused. "
                            "Nothing was connected. If Microsoft asked for approval, ask your organisation's "
                            "administrator to approve Mailroom.")
        try:
            tokens = ms.exchange_code(code, verifier, redirect_uri)
            if not tokens.email or not tokens.refresh_token:
                raise msauth.MsAuthError("Microsoft did not share the address or a lasting "
                                         "sign-in. Try again.")
            if mailbox_id is None and scope.has_mailbox(msauth.IMAP_HOST, tokens.email):
                return ms_error(request, scope, ALREADY_CONNECTED)
            # Some organisations switch sending from other apps off: say so now, not at the first reply.
            ok, message = connection_tester(dict(
                label=tokens.email, imap_host=msauth.IMAP_HOST, imap_port=msauth.IMAP_PORT, username=tokens.email,
                password="", access_token=tokens.access_token, smtp_host=msauth.SMTP_HOST,
                smtp_port=msauth.SMTP_PORT, timeout=15))
            sending = not (not ok and message.startswith("Incoming mail works, but")
                           and ("SmtpClientAuthentication" in message or "5.7.139" in message))
            scope.save_microsoft_mailbox(tokens.email, tokens.refresh_token, mailbox_id, sending=sending)
        except MailboxLimitReached:
            return ms_error(request, scope, f"You can connect up to {settings.mailbox_limit} "
                            "mailboxes. Remove one to add another.")
        except ValueError:
            return ms_error(request, scope, "That is a different Microsoft account than this "
                            "mailbox. Sign in with the same account.")
        except msauth.MsAuthError as e:
            log.warning("microsoft sign-in failed error_type=MsAuthError")
            return ms_error(request, scope, str(e))
        done = "/mailboxes?saved=1" if mailbox_id else "/?connected=1"
        if not sending:
            return render(request, "google_result.html", user=scope.user, heading="Connect your Outlook",
                          message="Reading works. Your organisation has switched off sending from other apps.",
                          buttons=(), go_on=done)
        return RedirectResponse(done, status_code=303)

    def preflight_send(scope, message_id):
        """The Mac's `preflight` (serve.py:766): everything that can be known before the undo window is checked
        before it, so a wrong or missing password shows at once, not 30 s after Send. Raises ReplyError."""
        mb = scope.reply_context(message_id)["mailbox"]
        if mb.auth_type != "password":
            return
        try:
            pw = scope.saved_password(mb.id)
        except Exception:
            pw = ""
        if not pw:
            raise sender.ReplyError("The saved password for this mailbox cannot be read. Open Mailboxes and "
                                    "enter it again; nothing was sent.")
        ok, message = connection_tester(dict(label=mb.label, imap_host=mb.imap_host, imap_port=mb.imap_port,
                                             username=mb.username, smtp_host=mb.smtp_host,
                                             smtp_port=mb.smtp_port, password=pw))
        if not ok:
            raise sender.ReplyError(providers.plain_error(message) + " Nothing was sent; fix it under Mailboxes.")

    ALREADY_CONNECTED = "This mailbox is already connected. Open Mailboxes to change or remove it."
    _LOGIN_TROUBLE = tuple(p.refused for p in providers.PROVIDERS.values() if p.refused) + (
                      "The server did not accept", "Mailroom could not reach ", "Enter the mailbox password", "The saved password cannot be read",
                      "Google did not accept this code", "We could not find your mail server",
                      "This mailbox is already connected", "You can connect up to")

    def server_trouble(errors):
        """True when an error is about the server details, so the form opens Advanced. A refused login, a missing
        password or a full account is fixed in the two boxes on top: Advanced stays closed for those."""
        return any(not e.startswith(_LOGIN_TROUBLE) for e in errors or [])

    def vet_login(data, password, adding=False):
        """Test the login before anything is saved: ('ok'|'outgoing'|'fail', plain message).
        'outgoing' = incoming mail works, only sending does not."""
        ok, message = connection_tester(dict(data, password=password))
        if ok:
            return "ok", ""
        if (message or "").startswith("Incoming mail works, but"):
            return "outgoing", providers.plain_error(message)
        return "fail", providers.plain_error(message, data.get("imap_host", ""), adding)

    @app.post("/mailboxes/test")
    def mailbox_test(label: str = Form(""), imap_host: str = Form(""),
                     imap_port: str = Form("993"), username: str = Form(""),
                     password: str = Form(""), smtp_host: str = Form(""),
                     smtp_port: str = Form("587"), mailbox_id: str = Form(""),
                     scope=Depends(scope_for)):
        data, errors = read_form(label, imap_host, imap_port, username, smtp_host, smtp_port)
        password = providers.clean_app_password(password, data["imap_host"], data["username"])
        if errors:
            return JSONResponse({"ok": False, "message": errors[0]})
        signed = scope.mailbox(int(mailbox_id)).auth_type if mailbox_id.isdigit() else "password"
        if signed != "password":
            return JSONResponse({"ok": True, "message": "This mailbox signs in with "
                                 f"{signed.title()}. Nothing to test here."})
        if not password and mailbox_id.isdigit():
            password = scope.saved_password(int(mailbox_id))   # 404 if not yours
        if not password:
            return JSONResponse({"ok": False, "message": "Enter the password to test."})
        ok, message = connection_tester(dict(data, password=password))
        return JSONResponse({"ok": ok, "message": message if ok else providers.plain_error(message, data["imap_host"])})

    def discover(data, password):
        """Find the server of the person's own domain on Connect: imap.<domain>, then mail.<domain>, port 993. The
        password only goes over a connection whose certificate is valid for that name (the connector checks before it
        logs in), and these names are inside the person's own domain. Returns (host, (state, message)) as vet_login
        would, or ("", None) when neither answers. On success data's outgoing server is filled in, or left empty."""
        incoming, outgoing = domainlookup.guesses(data["username"].rsplit("@", 1)[-1])
        refused = None
        for host in incoming:
            ok, message = connection_tester(dict(data, imap_host=host, imap_port=993, smtp_host="",
                                                 password=password, timeout=8))
            if ok:
                data["imap_port"], data["smtp_host"] = 993, ""
                for smtp_host, port in outgoing:
                    if connection_tester(dict(data, imap_host=host, smtp_host=smtp_host, smtp_port=port,
                                              password=password, timeout=8))[0]:
                        data["smtp_host"], data["smtp_port"] = smtp_host, port
                        break
                return host, ("ok", "")
            if "holds your sent mail" in message or "would not list its folders" in message:
                # The server is found and let this password in; say what is wrong there, not "no server".
                data["imap_port"] = 993
                return host, ("fail", providers.plain_error(message, host, True))
            if refused is None and ("rejected the login" in message or "refused the login" in message):
                refused = (host, message)
        if refused:
            data["imap_port"] = 993
            return refused[0], ("fail", providers.plain_error(refused[1], refused[0], True))
        return "", None

    def code_fits_elsewhere(scope, data, password):
        """Google refused a code. Was it made in another of THIS user's own Google accounts? Tries at most three of
        them, reading only, and connects nothing."""
        if not ai_limiter.allow(("codeprobe", scope.user.id), 10, 600, time.time()):
            return ""
        for other in scope.other_google_addresses(data["username"]):
            if connection_tester(dict(data, username=other, smtp_host="", password=password, timeout=10))[0]:
                return other
        return ""

    def other_account_page(request, scope, typed, other, password):
        buttons = [(f"Make a code for {typed}", "hint" if gmail is not None else "nohop", typed)]
        if not scope.gmail_connected(other):
            # The code is kept only for this one press, sealed for this user (never readable in the page).
            kept = secretbox.encrypt(json.dumps({"a": other, "p": password, "x": time.time() + 600}), scope.user.id)
            buttons.insert(0, (f"Connect {other}", "use", kept))
        return google_page(request, scope.user, f"This code belongs to {other}, not {typed}.", buttons=buttons)

    @app.post("/mailboxes/google/use-code")
    def mailbox_use_code(request: Request, kept: str = Form(""), scope=Depends(scope_for)):
        """[Connect <other>]: the code fits another of the user's own accounts and they asked for that one."""
        try:
            got = json.loads(secretbox.decrypt(kept[:4000], scope.user.id))
            address, password, until = got["a"], got["p"], got["x"]
        except Exception:
            until = 0
        if until < time.time():
            return google_page(request, scope.user, "That took too long. Go to Add a mailbox and paste the code again.")
        p = providers.PROVIDERS["gmail"]
        data = dict(label=address, imap_host=p.imap_host, imap_port=p.imap_port, username=address,
                    smtp_host=p.smtp_host, smtp_port=p.smtp_port)
        if scope.gmail_connected(address):
            return google_page(request, scope.user, ALREADY_CONNECTED)
        state, message = vet_login(data, password, adding=True)
        if state == "fail":
            return google_page(request, scope.user, message)
        if state == "outgoing":
            data["smtp_host"] = ""
        try:
            scope.create_mailbox(password=password, **data)
        except MailboxLimitReached:
            return google_page(request, scope.user, f"You can connect up to {settings.mailbox_limit} mailboxes. "
                               "Remove one to add another.")
        return RedirectResponse("/?connected=1" + ("&replies=off" if state == "outgoing" else ""), status_code=303)

    @app.post("/mailboxes")
    def mailbox_create(request: Request, label: str = Form(""), imap_host: str = Form(""),
                       imap_port: str = Form("993"), username: str = Form(""),
                       password: str = Form(""), smtp_host: str = Form(""),
                       smtp_port: str = Form("587"), provider: str = Form(""), hosts_shown: str = Form(""),
                       scope=Depends(scope_for)):
        data, errors = read_form(label, imap_host, imap_port, username, smtp_host, smtp_port)
        password = providers.clean_app_password(password, data["imap_host"], data["username"])
        # Own domain, address and password only: find the server now. Server boxes come only when that fails.
        unknown = not data["imap_host"] and hosts_shown != "1" and "@" in data["username"]
        if unknown:
            errors = [e for e in errors if e != "Incoming server and username are required."]
        discovery = unknown and bool(password) and not errors
        lost, found_state = False, None
        if discovery:
            host, found_state = discover(data, password)
            if host:
                data["imap_host"] = host
            else:
                lost = True
                errors.append("We could not find your mail server. Your provider's help calls it the IMAP server.")
        if not password:
            errors.append("Enter the mailbox password (an app password works best).")
        if (providers.is_microsoft_host(data["imap_host"])
                or providers.is_microsoft_host(data["smtp_host"])):
            errors.append("Outlook, Hotmail and Microsoft 365 mailboxes connect with "
                          "Sign in with Microsoft"
                          + (": pick it on the Add a mailbox page." if ms is not None
                             else ", which is not set up yet.")
                          + " A password box does not work for them.")
        if not errors and scope.has_mailbox(data["imap_host"], data["username"]):
            errors.append(ALREADY_CONNECTED)                   # a second copy would list every message twice
        replies_off, refused_google = False, False
        if not errors:
            state, message = found_state or vet_login(data, password, adding=True)
            if state == "fail" and message == providers.PROVIDERS["gmail"].refused:
                typed = data["username"]
                fits = code_fits_elsewhere(scope, data, password)
                if fits:
                    return other_account_page(request, scope, typed, fits, password)
                refused_google = True
                errors.append(f"Google did not accept this code for {typed}. Often it was made in another "
                              "Google account. Make a new one.")
            elif state == "fail":
                errors.append(message)
            elif state == "outgoing":
                data["smtp_host"], replies_off = "", True      # reading works, replies stay off
            elif discovery and not data["smtp_host"]:
                replies_off = True
        if not errors:
            try:
                if scope.has_mailbox(data["imap_host"], data["username"]):   # a double press while the login was tested
                    return RedirectResponse("/?connected=1", status_code=303)
                scope.create_mailbox(password=password, **data)
                return RedirectResponse("/?connected=1" + ("&replies=off" if replies_off else ""),
                                        status_code=303)
            except MailboxLimitReached:
                errors.append(f"You can connect up to {settings.mailbox_limit} mailboxes. "
                              "Remove one to add another.")
        show_servers = hosts_shown == "1" or lost or (server_trouble(errors) and not refused_google)
        return render(request, "mailbox_form.html", user=scope.user, box=None,
                      form=data, errors=errors, status=400, advanced_open=server_trouble(errors),
                      provider=providers.PROVIDERS.get(provider) or providers.PROVIDERS["other"],
                      hosts_known=not show_servers, start_on_code=True, confirmed=False,
                      code_url=providers.google_codes_url(data["username"] if "@" in data["username"] else ""),
                      code_link=refused_google)

    @app.get("/mailboxes/{mailbox_id}/edit")
    def mailbox_edit(request: Request, mailbox_id: int, scope=Depends(scope_for)):
        box = scope.mailbox(mailbox_id)
        form = dict(label=box.label, imap_host=box.imap_host, imap_port=box.imap_port,
                    username=box.username, smtp_host=box.smtp_host, smtp_port=box.smtp_port)
        return render(request, "mailbox_form.html", user=scope.user, box=box, form=form,
                      note=providers.APP_PASSWORD_NOTE)

    @app.post("/mailboxes/{mailbox_id}")
    def mailbox_update(request: Request, mailbox_id: int, label: str = Form(""),
                       imap_host: str = Form(""), imap_port: str = Form("993"),
                       username: str = Form(""), password: str = Form(""),
                       smtp_host: str = Form(""), smtp_port: str = Form("587"),
                       scope=Depends(scope_for)):
        box = scope.mailbox(mailbox_id)
        data, errors = read_form(label, imap_host, imap_port, username, smtp_host, smtp_port)
        password = providers.clean_app_password(password, data["imap_host"], data["username"])
        if errors:
            return render(request, "mailbox_form.html", user=scope.user, box=box, advanced_open=True,
                          form=data, errors=errors, status=400, note=providers.APP_PASSWORD_NOTE)
        replies_off = False
        changed = bool(password) or (box.imap_host, box.imap_port, box.username, box.smtp_host,
                                     box.smtp_port) != (data["imap_host"], data["imap_port"],
                                                        data["username"], data["smtp_host"],
                                                        data["smtp_port"])
        if box.auth_type == "password" and changed:        # a rename alone needs no login
            try:
                check_pw = password or scope.saved_password(mailbox_id)
            except security.DecryptError:
                check_pw = ""
            if not check_pw:
                return render(request, "mailbox_form.html", user=scope.user, box=box,
                              form=data, status=400, note=providers.APP_PASSWORD_NOTE,
                              errors=["The saved password cannot be read. Please enter it again."])
            state, message = vet_login(data, check_pw)
            if state == "fail":
                return render(request, "mailbox_form.html", user=scope.user, box=box,
                              form=data, errors=[message], status=400, advanced_open=server_trouble([message]),
                              note=providers.APP_PASSWORD_NOTE)
            if state == "outgoing":
                replies_off = True
                if data["smtp_host"] != box.smtp_host:       # keep a server that worked before
                    data["smtp_host"] = box.smtp_host
        scope.update_mailbox(mailbox_id, password=password, **data)
        return RedirectResponse("/mailboxes?saved=1" + ("&replies=off" if replies_off else ""),
                                status_code=303)

    @app.post("/mailboxes/{mailbox_id}/delete")
    def mailbox_delete(mailbox_id: int, scope=Depends(scope_for)):
        scope.delete_mailbox(mailbox_id)
        return RedirectResponse("/mailboxes?removed=1", status_code=303)

    @app.post("/mailboxes/{mailbox_id}/sync")
    def mailbox_sync(mailbox_id: int, scope=Depends(scope_for)):
        scope.request_sync(mailbox_id)      # the worker picks this up
        return RedirectResponse("/mailboxes?syncing=1", status_code=303)

    # --- import (slice 37): registered before the contact routes so /contacts/import wins ------
    importroutes.register(app, scope_for=scope_for, render=render, settings=settings, google=google,
                          dav_transport=dav_transport)

    # --- contacts (slice 31) -------------------------------------------------------
    def _import_note(request, scope):
        """Undo bar after an import (?imported=<run id>): counts only, undo for 30 days."""
        rid = _id_param(request, "imported")
        if rid is None:
            return None
        try:
            run = scope.import_run(rid)
        except HTTPException:
            return None
        if run.undone_at is not None:
            return None
        bits = [f"{run.n_new} added"] + ([f"{run.n_filled} filled in"] if run.n_filled else []) \
            + ([f"{run.n_skipped} left out"] if run.n_skipped else [])
        return {"text": "Imported: " + ", ".join(bits) + ".", "action": f"/import/runs/{run.id}/undo"}

    def _contact_note(request, scope):
        """Undo bar after an edit, a merge or "Not a contact", from ?edit= / ?merge= / ?hidden=."""
        note = _import_note(request, scope)
        if note:
            return note
        rid = _id_param(request, "edit")
        e = scope.contact_edit(rid) if rid is not None else None
        if e and not e.undone:
            return {"text": "Saved.", "action": f"/contacts/edits/{e.id}/undo"}
        rid = _id_param(request, "merge")
        m = scope.contact_merge(rid) if rid is not None else None
        if m and not m.undone and utcnow() - m.created_at <= timedelta(seconds=contacts_mod.MERGE_UNDO_SECONDS):
            return {"text": "Merged. You can undo this for 30 seconds.",
                    "action": f"/contacts/merges/{m.id}/undo"}
        rid = _id_param(request, "hidden")
        if rid is not None:
            try:
                c = scope.contact(rid, hidden_ok=True)
            except HTTPException:
                c = None
            if c is not None and c.hidden:
                return {"text": "Removed from your contacts. Mailroom will not add it again.",
                        "action": f"/contacts/{c.id}/show"}
        return None

    @app.get("/contacts")
    def contacts_page(request: Request, q: str = "", kind: str = "", tag: str = "", sort: str = "last",
                      scope=Depends(scope_for)):
        if "crm" in settings.carbon_views:             # CARBON_VIEWS=crm: the carbon-copy CRM replaces this page
            qs = request.url.query
            return RedirectResponse("/m/crm" + ("?" + qs if qs else ""), status_code=303)
        rows = scope.contacts_list(q=q[:100], kind=kind, tag=tag[:40], sort=sort)
        return render(request, "contacts.html", user=scope.user, contacts=rows, q=q[:100], kind=kind,
                      tag=tag[:40], sort=sort, tags=scope.contact_tags(),
                      note=_contact_note(request, scope))

    @app.get("/contacts/{contact_id}")
    def contact_page(request: Request, contact_id: int, scope=Depends(scope_for)):
        c = scope.contact(contact_id)
        if "crm" in settings.carbon_views:
            qs = request.url.query
            return RedirectResponse(f"/m/crm?open={c.id}" + ("&" + qs if qs else ""), status_code=303)
        waiting, recent = scope.contact_conversations(contact_id)
        try:
            org = scope.contact(c.org_contact_id) if c.org_contact_id else None
        except HTTPException:
            org = None                      # a hidden organisation is not linked
        return render(request, "contact.html", user=scope.user, c=c, emails=scope.contact_emails(c.id),
                      waiting=waiting, recent=recent, org=org, kinds=contacts_mod.KINDS,
                      others=[o for o in scope.contacts_list(sort="name") if o.id != c.id],
                      projects=scope.contact_projects(c.id), stage_names=_all_names(scope)[0],
                      tag_list=contacts_mod.tag_list(c.tags), links=c.links.splitlines(),
                      note=_contact_note(request, scope))

    @app.post("/contacts/{contact_id}/edit")
    def contact_edit(contact_id: int, name: str = Form(""), kind: str = Form("unknown"),
                     org_name: str = Form(""), job_title: str = Form(""), phone: str = Form(""),
                     links: str = Form(""), location: str = Form(""), tags: str = Form(""),
                     notes: str = Form(""), follow_up: str = Form(""), scope=Depends(scope_for)):
        e = scope.update_contact(contact_id, dict(name=name, kind=kind, org_name=org_name,
                                                  job_title=job_title, phone=phone, links=links,
                                                  location=location, tags=tags, notes=notes,
                                                  follow_up=follow_up))
        return RedirectResponse(f"/contacts/{contact_id}?edit={e.id}", status_code=303)

    @app.post("/contacts/edits/{edit_id}/undo")
    def contact_edit_undo(edit_id: int, scope=Depends(scope_for)):
        c = scope.undo_contact_edit(edit_id)
        return RedirectResponse(f"/contacts/{c.id}", status_code=303)

    @app.post("/contacts/{contact_id}/hide")
    def contact_hide(contact_id: int, scope=Depends(scope_for)):
        scope.set_contact_hidden(contact_id, True)
        return RedirectResponse(f"/contacts?hidden={contact_id}", status_code=303)

    @app.post("/contacts/{contact_id}/show")
    def contact_show(contact_id: int, scope=Depends(scope_for)):
        scope.set_contact_hidden(contact_id, False)
        return RedirectResponse(f"/contacts/{contact_id}", status_code=303)

    @app.post("/contacts/{contact_id}/merge")
    def contact_merge(contact_id: int, other_id: int = Form(...), scope=Depends(scope_for)):
        log = scope.merge_contacts(contact_id, other_id)
        return RedirectResponse(f"/contacts/{contact_id}?merge={log.id}", status_code=303)

    @app.post("/contacts/merges/{merge_id}/undo")
    def contact_merge_undo(merge_id: int, scope=Depends(scope_for)):
        c = scope.undo_merge(merge_id)
        return RedirectResponse(f"/contacts/{c.id}", status_code=303)

    # --- projects (slice 32) -------------------------------------------------------
    def _project_note(request, scope):
        note = _import_note(request, scope)
        if note:
            return note
        rid = _id_param(request, "edit")
        e = scope.project_edit(rid) if rid is not None else None
        if e and not e.undone:
            text = {"moved": "Moved.", "archived": "Archived.", "deleted": "Deleted."}.get(
                request.query_params.get("what", ""), "Saved.")
            return {"text": text, "action": f"/projects/edits/{e.id}/undo"}
        return None

    def _contact_choices(scope):
        return scope.contacts_list(sort="name")

    def _all_names(scope):
        defs = scope.board_defs()
        return ({s["key"]: s["name"] for d in defs for s in d["stages"]},
                {o["key"]: o["name"] for d in defs for o in d["outcomes"]})

    @app.get("/projects")
    def projects_page(request: Request, archived: str = "", scope=Depends(scope_for)):
        if "pipeline" in settings.carbon_views:        # CARBON_VIEWS=pipeline: the carbon-copy board replaces this page
            return RedirectResponse("/m/pipeline?archived=1" if archived == "1" else "/m/pipeline", status_code=303)
        show_archived = archived == "1"
        return render(request, "projects.html", user=scope.user, board=scope.projects_board(show_archived),
                      stages=[(x["key"], x["name"]) for x in scope.board_def()["stages"]],
                      outcome_names=_all_names(scope)[1], names=scope.project_contact_names(),
                      archived=show_archived, note=_project_note(request, scope))

    @app.post("/projects")
    def project_create(title: str = Form(""), contact_id: str = Form(""), scope=Depends(scope_for)):
        p = scope.create_project({"title": title}, contact_id=contact_id or None)
        return RedirectResponse(f"/projects/{p.id}", status_code=303)

    @app.get("/projects/{project_id}")
    def project_page(request: Request, project_id: int, scope=Depends(scope_for)):
        p = scope.project(project_id)
        if "pipeline" in settings.carbon_views:
            return RedirectResponse(f"/m/pipeline?opp={p.id}", status_code=303)
        return render(request, "project.html", user=scope.user, p=p,
                      stages=[(x["key"], x["name"]) for x in scope.board_def(p.board_id)["stages"]],
                      outcomes=[(x["key"], x["name"]) for x in scope.board_def(p.board_id)["outcomes"]],
                      outcome_names=_all_names(scope)[1], contacts=_contact_choices(scope),
                      contact=(scope.contact(p.contact_id, hidden_ok=True) if p.contact_id else None),
                      convs=scope.project_conversations(p.id), note=_project_note(request, scope))

    @app.post("/projects/{project_id}/edit")
    def project_edit(project_id: int, title: str = Form(""), org_name: str = Form(""), notes: str = Form(""),
                     next_step: str = Form(""), due: str = Form(""), contact_id: str = Form(""),
                     scope=Depends(scope_for)):
        e = scope.update_project(project_id, dict(title=title, org_name=org_name, notes=notes,
                                                  next_step=next_step, due=due), contact_id=contact_id or None)
        return RedirectResponse(f"/projects/{project_id}?edit={e.id}", status_code=303)

    @app.post("/projects/{project_id}/move")
    def project_move(request: Request, project_id: int, stage: str = Form(""), outcome: str | None = Form(None),
                     outcome_set: str = Form(""),
                     before_id: str = Form(""), back: str = Form(""), scope=Depends(scope_for)):
        e = scope.move_project(project_id, stage, outcome or ("" if outcome_set else None),
                               before_id or None)
        dest = f"/projects/{project_id}" if back == "card" else "/projects"
        return RedirectResponse(f"{dest}?edit={e.id}&what=moved", status_code=303)

    @app.post("/projects/{project_id}/archive")
    def project_archive(project_id: int, undo: str = Form(""), scope=Depends(scope_for)):
        e = scope.set_project_archived(project_id, undo != "1")
        return RedirectResponse(f"/projects?edit={e.id}&what=archived" if undo != "1"
                                else f"/projects/{project_id}?edit={e.id}", status_code=303)

    @app.post("/projects/{project_id}/delete")
    def project_delete(project_id: int, scope=Depends(scope_for)):
        e = scope.delete_project(project_id)
        return RedirectResponse(f"/projects?edit={e.id}&what=deleted", status_code=303)

    @app.post("/projects/edits/{edit_id}/undo")
    def project_edit_undo(edit_id: int, scope=Depends(scope_for)):
        p = scope.undo_project_edit(edit_id)
        return RedirectResponse(f"/projects/{p.id}", status_code=303)

    @app.post("/messages/{message_id}/track")
    def message_track(message_id: int, scope=Depends(scope_for)):
        p = scope.track_message(message_id)
        if "pipeline" in settings.carbon_views:
            return RedirectResponse(f"/m/pipeline?opp={p.id}", status_code=303)
        return RedirectResponse(f"/projects/{p.id}", status_code=303)

    @app.post("/projects/{project_id}/link")
    def project_link(project_id: int, message_id: int = Form(...), scope=Depends(scope_for)):
        scope.link_conversation(project_id, message_id)
        return RedirectResponse(f"/projects/{project_id}", status_code=303)

    # --- replies -----------------------------------------------------------
    # The recipient is never read from the request: To comes from the stored
    # original, Cc may only be unticked. Anything named `to` is ignored.
    @app.get("/messages/{message_id}")
    def message_page(request: Request, message_id: int, scope=Depends(scope_for)):
        scope.message(message_id)           # 404 before any mail server is contacted
        text, error = "", None
        try:
            full = scope.read_full_message(message_id, imap_connect)
            text = full["text"]
        except Exception as e:
            if isinstance(e, HTTPException):
                raise
            # Class name only in the log; the shown text is already safe.
            log.warning("message fetch failed error_type=%s", type(e).__name__)
            error = (str(e) if isinstance(e, imap_client.ImapError)
                     else "Could not read this message right now. Try again in a moment.")
        msg = scope.message(message_id)
        card = scope.contact_ids_by_email().get((msg.from_addr or "").lower())
        def people(raw):
            try:
                return [(p.get("name") or "", p.get("email") or "") for p in json.loads(raw or "[]") if p.get("email")]
            except ValueError:
                return []
        filed = None
        try:
            filed = scope.filed_here(msg, utcnow())
        except HTTPException:
            raise
        except Exception as e:
            log.warning("filed-here failed error_type=%s", type(e).__name__)
        return render(request, "m/message.html", user=scope.user, msg=msg, text=text, error=error,
                      contact_id=card, to_people=people(msg.to_json), cc_people=people(msg.cc_json), filed=filed,
                      view="today", can_reply=msg.direction == "inbox")

    @app.post("/messages/{message_id}/no-reply")
    def message_no_reply(message_id: int, scope=Depends(scope_for)):
        rule = scope.no_reply_conversation(message_id)
        return RedirectResponse(f"/?rule=conversation&id={rule.id}", status_code=303)

    @app.post("/messages/{message_id}/never-reply")
    def message_never_reply(message_id: int, scope=Depends(scope_for)):
        rule = scope.never_reply_sender(message_id)
        return RedirectResponse(f"/?rule=sender&id={rule.id}", status_code=303)

    @app.post("/rules/{kind}/{rule_id}/undo")
    def rule_undo(kind: str, rule_id: int, scope=Depends(scope_for)):
        scope.undo_rule(kind, rule_id)
        return RedirectResponse("/", status_code=303)

    def reply_page(request, scope, message_id, body="", cc=None, errors=None,
                   status=200, review=False, ai_note=None, notice=None):
        ctx = scope.reply_context(message_id)
        chosen = ctx["cc_options"] if cc is None else cc
        used, limit = scope.ai_usage(utcnow())
        return render(request, "reply_review.html" if review else "reply.html",
                      user=scope.user, ctx=ctx, undo_seconds=settings.undo_seconds, body=body, chosen=chosen,
                      errors=errors or [], status=status, ai_note=ai_note, notice=notice,
                      ai_used=used, ai_limit=limit)

    # An AI draft only fills the reply box. It is never sent on its own: the
    # usual Review and Send (with confirmation and undo) still follow.
    @app.post("/messages/{message_id}/reply/ai-draft")
    def reply_ai_draft(request: Request, message_id: int, body: str = Form(""),
                       cc: list[str] = Form([]), scope=Depends(scope_for)):
        try:
            out = scope.ai_draft(message_id, imap_connect, ai, utcnow(), own_ai_http)
        except ai_mod.AiError as e:
            return reply_page(request, scope, message_id, body=body, cc=cc,
                              errors=[str(e)], status=200)
        except HTTPException:
            raise
        except Exception as e:
            log.warning("ai draft failed error_type=%s", type(e).__name__)
            return reply_page(request, scope, message_id, body=body, cc=cc,
                              errors=["Could not write a draft right now."])
        note = ("This first draft was written by an AI. Read it and change it before you "
                "send. " + (f"Removed before it was sent to the AI: {out['removed']}."
                            if out["removed"] else "Nothing private had to be removed."))
        typed = body.strip()
        return reply_page(request, scope, message_id, cc=cc, ai_note=note,
                          body=(typed + "\n\n" + out["body"]) if typed else out["body"])

    @app.get("/messages/{message_id}/reply")
    def reply_compose(request: Request, message_id: int, scope=Depends(scope_for)):
        return reply_page(request, scope, message_id)

    @app.post("/messages/{message_id}/reply/edit")
    def reply_edit(request: Request, message_id: int, body: str = Form(""),
                   cc: list[str] = Form([]), scope=Depends(scope_for)):
        return reply_page(request, scope, message_id, body=body, cc=cc)

    @app.post("/messages/{message_id}/reply/review")
    def reply_review(request: Request, message_id: int, body: str = Form(""),
                     cc: list[str] = Form([]), scope=Depends(scope_for)):
        try:
            scope.check_reply(message_id, body, cc)
        except sender.ReplyError as e:
            return reply_page(request, scope, message_id, body=body, cc=cc,
                              errors=[str(e)], status=400)
        return reply_page(request, scope, message_id, body=sender.clean_body(body),
                          cc=cc, review=True)

    @app.post("/messages/{message_id}/reply/send")
    def reply_send(request: Request, message_id: int, body: str = Form(""),
                   cc: list[str] = Form([]), confirm: str = Form(""),
                   scope=Depends(scope_for)):
        try:
            if confirm != "yes":
                raise sender.ReplyError("Tick the box to confirm before sending.")
            if scope.user.is_demo:
                scope.check_reply(message_id, body, cc)       # same checks, then nowhere to go
                return render(request, "demo_reply.html", user=scope.user,
                              ctx=scope.reply_context(message_id))
            preflight_send(scope, message_id)
            row = scope.queue_reply(message_id, body, cc)
        except sender.ReplyError as e:
            return reply_page(request, scope, message_id, body=body, cc=cc,
                              errors=[str(e)], status=400)
        return RedirectResponse(f"/outbox/{row.id}", status_code=303)

    @app.get("/outbox/{outbox_id}")
    def outbox_page(request: Request, outbox_id: int, scope=Depends(scope_for)):
        row = scope.outbox_item(outbox_id)
        wait = max(0, int((row.send_after - utcnow()).total_seconds())) if row.status == "queued" else 0
        return render(request, "outbox.html", user=scope.user, row=row, wait=wait)

    # A reply the mail server refused (owner decision 18 Dec 2026): its text is kept sealed for 7 days. Try again
    # only OPENS the normal reply box with the words filled in (nothing is sent, nothing changes: pressing it
    # twice is harmless); the usual Review, confirm=yes, undo window and a NEW outbox row follow.
    @app.get("/outbox/{outbox_id}/retry")
    def failed_retry(request: Request, outbox_id: int, scope=Depends(scope_for)):
        row = scope.failed_reply(outbox_id, utcnow())
        notice = "This reply was not sent. Your words are filled in below; read them and send again."
        try:
            ctx = scope.reply_context(row.message_ref) if row.message_ref is not None else None
        except HTTPException:
            ctx = None
        if ctx is None or not ctx["can_send"]:        # the original is gone: the words can be copied, nothing can be sent
            return render(request, "failed_text.html", user=scope.user, row=row, to=json.loads(row.to_json or "[]"))
        return reply_page(request, scope, row.message_ref, body=row.body_text, notice=notice)

    @app.post("/outbox/{outbox_id}/discard")
    def failed_discard(outbox_id: int, request: Request, scope=Depends(scope_for)):
        scope.discard_failed_reply(outbox_id)
        if "application/json" in request.headers.get("accept", ""):
            return JSONResponse({"ok": True})
        return RedirectResponse("/", status_code=303)

    @app.post("/outbox/{outbox_id}/undo")
    def outbox_undo(outbox_id: int, scope=Depends(scope_for)):
        scope.cancel_outbox(outbox_id)
        return RedirectResponse(f"/outbox/{outbox_id}", status_code=303)

    return app
