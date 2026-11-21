"""Parity fixes A: Digest, reply, message, reminders (JS behaviour is asserted on the JS source)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1] / "mailroom_web"
JS = (ROOT / "static/m/digest.js").read_text()


def test_poll_never_rerenders_over_something_being_written():
    load = JS[JS.index("function load()"):JS.index("function startToasts")]
    assert "editing()" in load and "pendingRender" in load
    ed = JS[JS.index("function editing()"):JS.index("function load()")]
    for part in ("document.activeElement", "textarea", ".reply", ".laterq", "catform", "value.trim()"):
        assert part in ed
    # the poll render is the guarded one: no bare `D = d; render();`
    assert "D = d; render();" not in load
