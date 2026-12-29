"""Terminal output helpers: Rich tables and panels in a terminal, plain text otherwise.

Plain output (pipe, file, CI, ``NO_COLOR``, ``TERM=dumb``) is byte-compatible with the
historic format so scripts and tests keep parsing it. Rich objects are built per call and
write to the current ``sys.stdout`` so ``CliRunner`` and monkeypatching keep working.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import TextIO

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

FORCE_COLOR_ENV = "CAS_FORCE_COLOR"

_GREEN = frozenset({"ok", "completed", "passed"})
_RED = frozenset({"failed", "invalid", "error", "blocked", "problem"})
_YELLOW = frozenset({"partial", "skipped", "running", "pending"})
_DIM = frozenset({"null", "none", ""})


def _no_color(env: Mapping[str, str]) -> bool:
    return "NO_COLOR" in env


def _is_tty(stream: TextIO) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def is_rich(env: Mapping[str, str] | None = None, stream: TextIO | None = None) -> bool:
    """True if stdout is a TTY (or CAS_FORCE_COLOR=1), NO_COLOR is unset and TERM is not dumb."""
    env = os.environ if env is None else env
    if _no_color(env) or env.get("TERM") == "dumb":
        return False
    if env.get(FORCE_COLOR_ENV) == "1":
        return True
    return _is_tty(sys.stdout if stream is None else stream)


def status_style(value: str | None) -> str:
    """Rich style for a state or status word; unknown values get the empty style."""
    key = "null" if value is None else value.strip().lower()
    # Values such as "invalid: reason" are classified by their leading word.
    head = key.split(":", 1)[0].strip()
    for word in (key, head):
        if word in _GREEN:
            return "green"
        if word in _RED:
            return "red"
        if word in _YELLOW:
            return "yellow"
        if word in _DIM:
            return "dim"
    return ""


def _console() -> Console:
    """A Console bound to the current sys.stdout; created per call, never cached."""
    return Console(file=sys.stdout, force_terminal=True, soft_wrap=False)


def _plain_table(
    columns: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    plain_header: bool,
    plain_aligned: bool,
) -> list[str]:
    table: list[Sequence[str]] = [*([columns] if plain_header else []), *rows]
    if plain_aligned:
        widths = [max(len(r[i]) for r in table) for i in range(len(columns))]
        return [
            "  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip() for r in table
        ]
    return ["\t".join(r) for r in table]


_MIN_SHRUNK = 6
_SHORT_MAX = 16


def _overhead(columns: int, pad_edge: bool) -> int:
    """Border and padding cells: 3 per column plus 1, minus 2 without edge padding."""
    return 3 * columns + 1 - (0 if pad_edge else 2)


def _fit_widths(
    natural: Sequence[int],
    fixed: Sequence[bool],
    available: int,
    *,
    wrap: Sequence[bool] | None = None,
    overhead: int | None = None,
    fold_fixed: bool = False,
) -> list[int]:
    """Column content widths that fit ``available`` cells (borders and padding included).

    Long free-text columns (named in ``wrap`` or wider than ``_SHORT_MAX``) shrink first, the
    widest one at a time. If that is not enough and ``fold_fixed`` is set, fixed columns
    (hashes, ids) shrink too (the caller folds them). Short columns (names, states) shrink
    only as a last resort. Without ``fold_fixed`` fixed columns keep their natural width. No
    column goes below ``_MIN_SHRUNK`` (or its natural width if smaller).
    """
    widths = list(natural)
    if overhead is None:
        overhead = _overhead(len(widths), True)
    wraps = list(wrap) if wrap is not None else [False] * len(widths)
    free = [i for i, f in enumerate(fixed) if not f]
    tiers = [
        [i for i in free if wraps[i] or natural[i] > _SHORT_MAX],
        [i for i, f in enumerate(fixed) if f and fold_fixed],
        [i for i in free if not (wraps[i] or natural[i] > _SHORT_MAX)],
    ]
    excess = sum(widths) + overhead - available
    for tier in tiers:
        while excess > 0:
            candidates = [i for i in tier if widths[i] > min(natural[i], _MIN_SHRUNK)]
            if not candidates:
                break
            widest = max(candidates, key=lambda i: widths[i])
            widths[widest] -= 1
            excess -= 1
    return widths


def print_table(
    title: str,
    columns: Sequence[str],
    rows: Iterable[Sequence[object]],
    *,
    plain_header: bool = True,
    plain_aligned: bool = False,
    right_align: Collection[str] = (),
    wrap: Collection[str] = (),
    status_columns: Collection[str] = (),
    fixed: Collection[str] = (),
) -> None:
    """Print a table.

    Plain: tab-separated lines (header first when ``plain_header``), or two-space aligned
    columns when ``plain_aligned``. The title is not printed in plain mode.
    Rich: bordered table; columns are no_wrap unless named in ``wrap``, numeric columns
    named in ``right_align`` are right-aligned, ``status_columns`` cells are colored.
    ``fixed`` columns (hashes, ids) never wrap or shrink below their natural width; the other
    columns give up space first.
    """
    cells = [[str(c) for c in row] for row in rows]
    if not is_rich():
        for line in _plain_table(
            columns, cells, plain_header=plain_header, plain_aligned=plain_aligned
        ):
            typer.echo(line)
        return
    natural = [max([len(name), *(len(r[i]) for r in cells)]) for i, name in enumerate(columns)]
    available = _console().width
    is_fixed_col = [name in fixed for name in columns]
    is_wrap_col = [name in wrap for name in columns]
    # Edge padding is dropped only when it is what keeps a short column from being truncated.
    pad_edge = True
    overhead = _overhead(len(columns), pad_edge)
    if sum(natural) + overhead > available:
        shrunk = _fit_widths(
            natural, is_fixed_col, available, wrap=is_wrap_col, overhead=overhead, fold_fixed=True
        )
        short_cut = any(
            w < n and (is_fixed_col[i] or not (is_wrap_col[i] or n > _SHORT_MAX))
            for i, (w, n) in enumerate(zip(shrunk, natural, strict=True))
        )
        if short_cut:
            pad_edge = False
            overhead = _overhead(len(columns), pad_edge)
    widths = _fit_widths(
        natural, is_fixed_col, available, wrap=is_wrap_col, overhead=overhead, fold_fixed=True
    )
    table = Table(
        title=title or None,
        box=box.ROUNDED,
        pad_edge=pad_edge,
        header_style="bold cyan",
        title_style="bold",
        min_width=len(title) + 2 if title else None,
    )
    for i, name in enumerate(columns):
        # A fixed column that still had to shrink folds instead of being cropped.
        is_fixed = name in fixed and widths[i] == natural[i]
        folds = not is_fixed and (name in wrap or name in fixed)
        table.add_column(
            name,
            justify="right" if name in right_align else "left",
            no_wrap=not folds,
            overflow="fold" if folds else "ellipsis",
            width=widths[i] if widths[i] < natural[i] else None,
            min_width=natural[i] if is_fixed else None,
        )
    styled = {i for i, name in enumerate(columns) if name in status_columns}
    for row in cells:
        table.add_row(
            *(Text(c, style=status_style(c)) if i in styled else Text(c) for i, c in enumerate(row))
        )
    _console().print(table)


def print_kv(title: str, pairs: Sequence[tuple[str, object]]) -> None:
    """Print key/value pairs: a Panel with a two-column grid in a terminal, else ``key: value``."""
    if not is_rich():
        for key, value in pairs:
            typer.echo(f"{key}: {value}")
        return
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold cyan", no_wrap=True)
    grid.add_column(overflow="fold")
    for key, value in pairs:
        grid.add_row(Text(key), Text(str(value)))
    _console().print(Panel(grid, title=title or None, box=box.ROUNDED, expand=False))


def print_panel(title: str, body: str) -> None:
    """Print free text: a Panel in a terminal, else a blank line followed by the text."""
    if not is_rich():
        typer.echo("")
        typer.echo(body)
        return
    _console().print(Panel(Text(body), title=title or None, box=box.ROUNDED))


def print_line(segments: Sequence[tuple[str, str]]) -> None:
    """Print one line made of ``(text, style)`` segments; plain mode prints the joined text."""
    if not is_rich():
        typer.echo("".join(text for text, _ in segments))
        return
    line = Text()
    for text, style in segments:
        line.append(text, style=style or None)
    _console().print(line, soft_wrap=True)


def print_error(message: str, prefix: str = "error", color: str = typer.colors.RED) -> None:
    """Write ``prefix: message`` to stderr; colored prefix only on a TTY with NO_COLOR unset."""
    if _is_tty(sys.stderr) and not _no_color(os.environ):
        typer.echo(typer.style(f"{prefix}:", fg=color) + f" {message}", err=True)
    else:
        typer.echo(f"{prefix}: {message}", err=True)


def print_problem(message: str) -> None:
    """Write ``problem: message`` to stderr with a red prefix on a TTY."""
    print_error(message, "problem", typer.colors.RED)


def print_note(message: str) -> None:
    """Write ``note: message`` to stderr with a yellow prefix on a TTY."""
    print_error(message, "note", typer.colors.YELLOW)
