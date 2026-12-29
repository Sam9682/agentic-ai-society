"""Packaged default data: skills, architectures, schemas and the integration audit."""

from __future__ import annotations

from importlib.resources import as_file, files
from pathlib import Path


def data_path(name: str) -> Path:
    """Return the filesystem path of a packaged data entry (e.g. ``skills``).

    The wheel is installed unpacked, so the resource is a real filesystem path.
    """
    resource = files(__package__).joinpath(name)
    with as_file(resource) as path:
        return Path(path)


AUDIT_PATH = data_path("integration-audit.yaml")
