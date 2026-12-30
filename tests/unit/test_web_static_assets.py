"""The built web UI must ship with the package (committed under web/static/)."""

from pathlib import Path

import cli_agentic_society.web as web_pkg


def test_static_index_html_is_present() -> None:
    static = Path(web_pkg.__file__).parent / "static"
    index = static / "index.html"
    assert index.is_file(), "web/static/index.html is missing: run `npm run build` in web/frontend"
    assert any((static / "assets").glob("*.js")), "web/static/assets has no built JS bundle"
