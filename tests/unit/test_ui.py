"""Rich vs plain output (rich-cli-output, task 3.1).

NO_COLOR semantics: ``is_rich`` returns False when NO_COLOR is set, even with
CAS_FORCE_COLOR=1, so ``NO_COLOR`` switches to the plain tab-separated format. There are no
colors and no table borders either; borders do not remain in that case.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_cli_list_show import empty_ws, populated, smoke_ws  # noqa: F401  (fixtures)
from typer.testing import CliRunner

from cli_agentic_society import ui
from cli_agentic_society.cli import app

runner = CliRunner()
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
BOX = ("╭", "│", "╰", "─")
CONFIG = ["--config", "config/e2e.yaml"]


def _force(monkeypatch: pytest.MonkeyPatch, columns: int = 100) -> None:
    monkeypatch.setenv("CAS_FORCE_COLOR", "1")
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.delenv("NO_COLOR", raising=False)


@contextmanager
def _forced_env(columns: int) -> Iterator[None]:
    """Like ``_force`` for Hypothesis tests, where function-scoped fixtures are not allowed."""
    mp = pytest.MonkeyPatch()
    try:
        _force(mp, columns)
        yield
    finally:
        mp.undo()


def _strip(text: str) -> str:
    return ANSI.sub("", text)


class _TtyStringIO(io.StringIO):
    def isatty(self) -> bool:
        return True


# ---- fixture isolation -------------------------------------------------------------------
def test_session_fixture_clears_color_env() -> None:
    import os

    assert "CAS_FORCE_COLOR" not in os.environ
    assert "NO_COLOR" not in os.environ
    assert os.environ["TERM"] == "xterm"
    assert ui.is_rich(stream=io.StringIO()) is False


# ---- is_rich -----------------------------------------------------------------------------
def test_is_rich_rules() -> None:
    tty = _TtyStringIO()
    assert ui.is_rich({}, tty) is True
    assert ui.is_rich({}, io.StringIO()) is False
    assert ui.is_rich({"CAS_FORCE_COLOR": "1"}, io.StringIO()) is True
    assert ui.is_rich({"CAS_FORCE_COLOR": "1", "NO_COLOR": "1"}, tty) is False
    assert ui.is_rich({"CAS_FORCE_COLOR": "1", "TERM": "dumb"}, tty) is False


# ---- forced terminal through the CLI -----------------------------------------------------
def _assert_bordered(out: str, headers: list[str]) -> None:
    plain = _strip(out)
    for ch in ("╭", "│", "╰"):
        assert ch in plain, ch
    header_line = next(ln for ln in plain.splitlines() if headers[0] in ln and "│" in ln)
    for h in headers:
        assert h in header_line, h
    assert "\t" not in plain


def test_skills_list_forced_terminal(empty_ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    _force(monkeypatch)
    res = runner.invoke(app, ["skills", "list", "--skills-dir", "skills"])
    assert res.exit_code == 0, res.output
    _assert_bordered(res.output, ["name", "version", "content hash"])
    assert "\x1b[" in res.output


def test_architectures_list_forced_terminal(
    empty_ws: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _force(monkeypatch)
    res = runner.invoke(app, ["architectures", "list", *CONFIG])
    assert res.exit_code == 0, res.output
    _assert_bordered(res.output, ["file", "name", "nodes", "coordination", "status"])


def test_experiment_list_forced_terminal(
    populated: tuple[Path, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, exp = populated
    # At 100 columns the fixed id column does not fit next to the others and folds onto
    # several lines (nothing is cut); 120 columns keep it on one line.
    _force(monkeypatch, 120)
    res = runner.invoke(app, ["experiment", "list", *CONFIG])
    assert res.exit_code == 0, res.output
    _assert_bordered(res.output, ["EXPERIMENT_ID", "NAME", "STATE", "CREATED", "RUNS"])
    assert exp in _strip(res.output)
    assert all(len(ln) <= 120 for ln in _strip(res.output).splitlines())


def test_doctor_mock_forced_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "ws"
    assert runner.invoke(app, ["init", str(ws)]).exit_code == 0
    monkeypatch.chdir(ws)
    _force(monkeypatch)
    res = runner.invoke(app, ["doctor", "--runtime", "mock"])
    assert res.exit_code == 0, res.output
    _assert_bordered(res.output, ["check", "status", "detail"])
    assert "doctor: ok" in _strip(res.output)


# ---- NO_COLOR and plain output -----------------------------------------------------------
def test_no_color_overrides_force_color(
    empty_ws: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _force(monkeypatch)
    monkeypatch.setenv("NO_COLOR", "1")
    assert ui.is_rich() is False
    res = runner.invoke(app, ["skills", "list", "--skills-dir", "skills"])
    assert res.exit_code == 0, res.output
    assert not ANSI.search(res.output)
    assert not any(ch in res.output for ch in BOX)
    assert "\t" in res.output


def test_no_color_print_error_and_line_have_no_ansi(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _force(monkeypatch)
    monkeypatch.setenv("NO_COLOR", "1")
    err = _TtyStringIO()
    monkeypatch.setattr("sys.stderr", err)
    ui.print_error("boom")
    ui.print_problem("bad")
    ui.print_line([("doctor: ", ""), ("ok", "bold green")])
    ui.print_table("t", ["state"], [("failed",)], status_columns=["state"])
    assert err.getvalue() == "error: boom\nproblem: bad\n"
    out = capsys.readouterr().out
    assert not ANSI.search(out)
    assert out == "doctor: ok\nstate\nfailed\n"


def test_print_error_colors_prefix_on_tty_without_no_color(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    err = _TtyStringIO()
    monkeypatch.setattr("sys.stderr", err)
    ui.print_error("boom")
    text = err.getvalue()
    assert ANSI.search(text)
    assert _strip(text) == "error: boom\n"


def test_plain_output_without_tty_has_no_box_or_ansi(
    empty_ws: Path,  # noqa: F811
) -> None:
    for argv in (
        ["skills", "list", "--skills-dir", "skills"],
        ["architectures", "list", *CONFIG],
    ):
        res = runner.invoke(app, argv)
        assert res.exit_code == 0, res.output
        assert not ANSI.search(res.output)
        assert not any(ch in res.output for ch in BOX)
        assert "\t" in res.output


# ---- print_table unit tests --------------------------------------------------------------
def _rich_lines(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    term_width: int,
    **kw: object,
) -> list[str]:
    _force(monkeypatch, term_width)
    ui.print_table(**kw)  # type: ignore[arg-type]
    return _strip(capsys.readouterr().out).splitlines()


@pytest.mark.parametrize("width", [80, 100])
def test_rich_table_columns_aligned_and_fit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], width: int
) -> None:
    lines = _rich_lines(
        monkeypatch,
        capsys,
        width,
        title="T",
        columns=["name", "count"],
        rows=[("alpha", 1), ("b", 12345)],
        right_align=["count"],
    )
    body = [ln for ln in lines if ln.startswith(("╭", "│", "├", "╰"))]
    assert len({len(ln) for ln in body}) == 1
    assert all(len(ln) <= width for ln in lines)
    row = next(ln for ln in lines if "alpha" in ln)
    assert re.search(r"\s1 │$", row)  # right aligned numeric column


@pytest.mark.parametrize("width", [80, 100])
def test_rich_table_empty_rows_prints_header_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], width: int
) -> None:
    lines = _rich_lines(
        monkeypatch, capsys, width, title="Empty", columns=["a", "b"], rows=[]
    )
    text = "\n".join(lines)
    assert "╭" in text and "╰" in text
    assert "a" in text and "b" in text
    assert sum(1 for ln in lines if ln.startswith("│")) == 1  # header only


def test_plain_table_empty_rows(capsys: pytest.CaptureFixture[str]) -> None:
    ui.print_table("t", ["a", "b"], [])
    assert capsys.readouterr().out == "a\tb\n"


@pytest.mark.parametrize("width", [80, 100])
def test_wide_value_wraps_and_fixed_column_not_truncated(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], width: int
) -> None:
    ident = "exp_" + "0123456789abcdef" * 2
    lines = _rich_lines(
        monkeypatch,
        capsys,
        width,
        title="Wide",
        columns=["id", "note"],
        rows=[(ident, "word " * 60)],
        wrap=["note"],
        fixed=["id"],
    )
    assert any(ident in ln for ln in lines)
    assert all(len(ln) <= width for ln in lines)
    assert sum("word" in ln for ln in lines) > 1  # the wide note wrapped over several lines


@pytest.mark.parametrize("width", [80, 100])
def test_wide_unwrapped_short_columns_not_truncated(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], width: int
) -> None:
    lines = _rich_lines(
        monkeypatch,
        capsys,
        width,
        title="S",
        columns=["name", "state"],
        rows=[("meta-designer", "completed")],
        status_columns=["state"],
    )
    text = "\n".join(lines)
    assert "meta-designer" in text and "completed" in text
    assert "…" not in text


# ---- property ----------------------------------------------------------------------------
_cell = st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=126), max_size=200)


@settings(max_examples=100, deadline=None)
@given(
    rows=st.lists(st.tuples(_cell, _cell, _cell), max_size=5),
    width=st.sampled_from([80, 100]),
)
def test_property_rich_lines_never_exceed_terminal_width(
    rows: list[tuple[str, str, str]], width: int
) -> None:
    """**Validates: Requirements 3.1** (rich table lines fit the terminal width)."""
    with _forced_env(width):
        buf = io.StringIO()
        with redirect_stdout(buf):
            ui.print_table(
                "Property",
                ["name", "state", "detail"],
                rows,
                wrap=["detail"],
                status_columns=["state"],
            )
    for line in _strip(buf.getvalue()).splitlines():
        assert len(line) <= width, line


