"""Task wording templates: load, validate and render ``.txt`` files.

Grammar: ``{identifier}`` is a placeholder, ``{{`` and ``}}`` are literal
braces. Any other brace is an error. Rendering is one left-to-right regex
pass, so substituted values are never re-scanned. ``str.format``, ``eval``
and ``exec`` are not used.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from cli_agentic_society.data import data_path

_TOKEN = re.compile(r"\{\{|\}\}|\{([A-Za-z_][A-Za-z0-9_]*)\}|[{}]")


@dataclass(frozen=True)
class TemplateSpec:
    """A template file and its placeholders (the required set is also the allowed set)."""

    filename: str
    placeholders: frozenset[str]


def _spec(filename: str, *placeholders: str) -> TemplateSpec:
    return TemplateSpec(filename, frozenset(placeholders))


TEMPLATE_SPECS: dict[str, TemplateSpec] = {
    "logic": _spec("logic.txt", "expression"),
    "logic_modulo_note": _spec("logic_modulo_note.txt"),
    "python_multiples": _spec("python_multiples.txt", "k"),
    "python_digit": _spec("python_digit.txt", "d"),
    "python_clamp": _spec("python_clamp.txt", "lo", "hi"),
    "python_affine": _spec("python_affine.txt", "s", "m", "c", "mod"),
    "python_bugfix_prefix": _spec("python_bugfix_prefix.txt"),
    "planning": _spec("planning.txt", "workers"),
    "cloud": _spec("cloud.txt", "fault_types", "remediations"),
}


class TemplateError(ValueError):
    """Invalid or missing task template. The message names the file."""


def _scan(filename: str, text: str) -> set[str]:
    """Return the placeholder names used in ``text``; raise on any invalid brace."""
    used: set[str] = set()
    for m in _TOKEN.finditer(text):
        tok = m.group(0)
        if m.group(1) is not None:
            used.add(m.group(1))
        elif tok in ("{{", "}}"):
            continue
        else:
            raise TemplateError(
                f"{filename}: invalid or unbalanced brace {tok!r} at offset {m.start()} "
                "(only {name}, {{ and }} are allowed)"
            )
    return used


def parse_template(filename: str, text: str, allowed: frozenset[str]) -> None:
    """Validate ``text``. Placeholders in ``allowed`` are all required and the only ones allowed."""
    if not text.strip():
        raise TemplateError(f"{filename}: template is empty")
    used = _scan(filename, text)
    for name in sorted(used - allowed):
        raise TemplateError(f"{filename}: unknown placeholder {{{name}}}")
    for name in sorted(allowed - used):
        raise TemplateError(f"{filename}: missing required placeholder {{{name}}}")


def render_text(text: str, values: Mapping[str, str]) -> str:
    """Single-pass substitution of ``{name}`` and unescaping of ``{{``/``}}``."""

    def repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok == "{{":
            return "{"
        if tok == "}}":
            return "}"
        name = m.group(1)
        if name is None:
            raise TemplateError(f"invalid brace {tok!r} in template text")
        if name not in values:
            raise TemplateError(f"no value for placeholder {{{name}}}")
        return values[name]

    return _TOKEN.sub(repl, text)


@dataclass(frozen=True)
class TemplateSet:
    directory: Path
    texts: Mapping[str, str]

    def render(self, key: str, **values: object) -> str:
        spec = TEMPLATE_SPECS.get(key)
        if spec is None or key not in self.texts:
            raise TemplateError(f"unknown template key {key!r}")
        if set(values) != set(spec.placeholders):
            raise TemplateError(
                f"{spec.filename}: expected values for {sorted(spec.placeholders)}, "
                f"got {sorted(values)}"
            )
        return render_text(self.texts[key], {k: str(v) for k, v in values.items()})

    def content_hash(self) -> str:
        """SHA-256 over the sorted (filename, text) pairs."""
        pairs = sorted((TEMPLATE_SPECS[k].filename, t) for k, t in self.texts.items())
        blob = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def packaged_templates_dir() -> Path:
    return data_path("tasks")


def load_templates(directory: Path | None = None) -> TemplateSet:
    """Load and validate every template in ``directory`` (default: packaged)."""
    base = Path(directory) if directory is not None else packaged_templates_dir()
    texts: dict[str, str] = {}
    for key, spec in TEMPLATE_SPECS.items():
        path = base / spec.filename
        if not path.is_file():
            raise TemplateError(f"{spec.filename}: template file missing in {base}")
        try:
            raw = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TemplateError(f"{spec.filename}: not valid UTF-8 ({exc})") from exc
        except OSError as exc:
            raise TemplateError(f"{spec.filename}: cannot read file in {base} ({exc})") from exc
        text = raw[:-1] if raw.endswith("\n") else raw
        parse_template(spec.filename, text, spec.placeholders)
        texts[key] = text
    return TemplateSet(directory=base, texts=texts)
