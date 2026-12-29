from __future__ import annotations

import re

import pytest

from cli_agentic_society import ui


def test_status_style_mapping() -> None:
    assert ui.status_style("ok") == "green"
    assert ui.status_style("invalid: bad") == "red"
    assert ui.status_style("Running") == "yellow"
    assert ui.status_style(None) == "dim"
    assert ui.status_style("whatever") == ""


def test_plain_table_formats(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CAS_FORCE_COLOR", raising=False)
    ui.print_table("t", ["a", "b"], [("x", "y")])
    ui.print_table("t", ["a", "bb"], [("xxx", "y")], plain_header=False)
    ui.print_table("t", ["a", "bb"], [("x", "y")], plain_aligned=True)
    assert capsys.readouterr().out == "a\tb\nx\ty\nxxx\ty\na  bb\nx  y\n"


def test_rich_table_has_borders(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAS_FORCE_COLOR", "1")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
    ui.print_table("t", ["a", "n"], [("x", "1")], right_align=["n"])
    assert "╭" in capsys.readouterr().out


def test_fit_widths_shrinks_flexible_columns_first() -> None:
    # 36 + 5 + 9 + 27 + 15 content cells, 16 border/padding cells, 100 available.
    widths = ui._fit_widths([36, 5, 9, 27, 15], [True, False, True, True, False], 100)
    assert widths[0] == 36 and widths[2] == 9 and widths[3] == 27
    assert sum(widths) + 16 <= 100


def test_fixed_hash_column_never_wraps_at_100_columns(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAS_FORCE_COLOR", "1")
    monkeypatch.setenv("COLUMNS", "100")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
    digest = "sha256:" + "a" * 64
    ui.print_table(
        "Skills",
        ["name", "version", "content hash"],
        [("meta-designer", "1.0.0", digest)],
        fixed=["content hash"],
    )
    out = re.sub(r"\x1b\[[0-9;]*m", "", capsys.readouterr().out)
    assert digest in out
    assert all(len(line) <= 100 for line in out.splitlines())
