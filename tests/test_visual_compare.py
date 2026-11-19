"""Picture comparison against the real Mac page (not in the normal run): pytest -m browser tests/test_visual_compare.py"""
import pytest

pytestmark = pytest.mark.browser


def test_digest_compare_runs_and_reports_a_share(tmp_path):
    from .visual import compare
    pct = compare.main(["digest"], out_root=tmp_path)["digest"]
    assert 0 <= pct <= 100
