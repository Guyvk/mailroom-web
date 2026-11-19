"""Render the real Mac Mailroom page from its own source with made-up data.

Usage: python docs/mac-mailroom/reference/render_mac.py fixtures.json out.html

The Mac page generator (docs/mac-mailroom/source/build_app.py) imports the
Mac app's `mailroom` package. Those modules are not in this repo, so they are
stubbed here: only TEMPLATE and the placeholder names are needed. The output is
the Mac page byte for byte, with DATA = the fixtures. Open it with every
non-GET and every non-local request blocked (it tries to call Mac-local
endpoints), then screenshot it next to the web view with the same fixtures.
"""
import json
import pathlib
import sys
import types

SRC = pathlib.Path(__file__).resolve().parents[1] / "source" / "build_app.py"


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


def load_template():
    pkg = _stub("mailroom")
    pkg.__path__ = []
    noop = lambda *a, **k: None
    for sub in ("classify", "config", "crm_lookup", "store", "whatsapp", "redact"):
        setattr(pkg, sub, _stub("mailroom." + sub))
    sys.modules["mailroom.classify"].__dict__.update(
        BUCKETS=[], classify=noop, thread_of=noop)
    sys.modules["mailroom.config"].dev_mode = lambda: False
    sys.modules["mailroom.whatsapp"].MAX_EXPORT_BYTES = 50 * 1024 * 1024
    sys.modules["mailroom.redact"].__dict__.update(redact_record=noop, summarise=noop)
    sys.modules["mailroom.config"].__getattr__ = lambda n: "/nonexistent"
    sys.modules["mailroom.store"].__getattr__ = lambda n: noop
    ns = {"__name__": "mac_build_app", "__file__": str(SRC)}
    exec(compile(SRC.read_text(), str(SRC), "exec"), ns)
    return ns


def render(data):
    ns = load_template()
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return (ns["TEMPLATE"].replace("__DATA__", payload)
            .replace("__MAX_DROP_MB__", "50")
            .replace("__DEV_RELOAD__", ""))


if __name__ == "__main__":
    data = json.loads(pathlib.Path(sys.argv[1]).read_text())
    pathlib.Path(sys.argv[2]).write_text(render(data))
