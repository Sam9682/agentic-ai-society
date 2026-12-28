from __future__ import annotations

import json
import re
from pathlib import Path

from test_report_builder import store  # noqa: F401  (fixture reuse)

from cli_agentic_society.reports import FICTITIOUS_BANNER, ReportBuilder, render_dashboard
from cli_agentic_society.storage import Store


def test_dashboard_self_contained_with_banner_and_filters(
    store: Store, tmp_path: Path  # noqa: F811
) -> None:
    out = ReportBuilder(store).build_and_write(tmp_path / "out")
    html = out["html"].read_text(encoding="utf-8")
    assert out["html"].name == "dashboard.html"
    assert 'id="banner"' in html and FICTITIOUS_BANNER in html
    for f in ("experiment_id", "family", "domain", "model", "status"):
        assert f'"{f}"' in html
    assert "innerHTML" not in html
    assert not re.search(r"(?:src|href)\s*=", html)
    assert not re.search(r"https?://|//cdn|fetch\(|XMLHttpRequest|@import|url\(", html)
    m = re.search(r'id="cas-data">(.*?)</script>', html, re.S)
    assert m is not None
    data = json.loads(m.group(1))
    assert len(data["rows"]) == 4 and all(r["fictitious"] for r in data["rows"])
    assert {r["status"] for r in data["rows"]} == {"success", "failure", "timeout", "missing"}


def test_dashboard_escapes_embedded_markup() -> None:
    html = render_dashboard({"fictitious": False}, [{"run_id": "</script><b>x"}])
    assert "</script><b>" not in html
    assert 'id="banner"' not in html
