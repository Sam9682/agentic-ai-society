"""Configuration loading. YAML is parsed with ``yaml.safe_load`` only.

Loading a config has no side effects and never starts a real run.
Secrets are never stored in config files; they come from the environment.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from cli_agentic_society.data import data_path
from cli_agentic_society.enums import EnforcementMode, RuntimeMode


class ConfigError(Exception):
    """Invalid configuration (maps to exit code 2). ``errors`` holds field-level messages."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelEntry(_Strict):
    """A model catalog entry referenced by ``model_ref``."""

    backend: str
    name: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class PolicyConfig(_Strict):
    """Security and budget policy."""

    name: str
    mode: EnforcementMode = EnforcementMode.STRICT
    required_capabilities: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    max_total_tokens: int = Field(gt=0)
    max_parallel_agents: int = Field(default=1, gt=0)
    forbid_network: bool = True


class StorePaths(_Strict):
    runs_dir: Path = Path("runs")
    db_path: Path = Path("runs/cas.sqlite")
    # Default to the packaged data; a value from the config file overrides (relative to the cwd).
    architectures_dir: Path = Field(default_factory=lambda: data_path("architectures"))
    # Editable task text templates; relative values resolve against the cwd.
    tasks_dir: Path = Field(default_factory=lambda: data_path("tasks"))
    skills_dir: Path = Field(default_factory=lambda: data_path("skills"))
    schemas_dir: Path = Field(default_factory=lambda: data_path("schemas"))
    # Outside runs_dir and never mounted in agent volumes (Req 11.10).
    hidden_tests_dir: Path = Path("~/.cas/hidden_tests")
    # Days to keep regenerable artifacts of finished experiments. None keeps everything.
    retention_days: int | None = Field(default=None, gt=0)


class CaoSettings(_Strict):
    """Non-secret CAO settings. The base URL and token come from the environment."""

    provider: str = Field(min_length=1)
    # CAS skill name -> profile already installed in CAO (no profile is installed by CAS).
    profiles: dict[str, str] = Field(min_length=1)
    working_directory: str | None = None
    poll_interval_s: float = Field(default=1.0, gt=0)
    request_timeout_s: float = Field(default=30.0, gt=0)


class Config(_Strict):
    schema_version: int = 1
    runtime: RuntimeMode
    policy: PolicyConfig
    models: dict[str, ModelEntry] = Field(default_factory=dict)
    default_model: str | None = None
    store: StorePaths = Field(default_factory=StorePaths)
    upstream_paths: dict[str, Path] = Field(default_factory=dict)
    cao: CaoSettings | None = None

    @field_validator("schema_version")
    @classmethod
    def _version(cls, v: int) -> int:
        if v != 1:
            raise ValueError("unsupported schema_version")
        return v

    def resolve_model(self, model_ref: str) -> ModelEntry:
        try:
            return self.models[model_ref]
        except KeyError:
            raise ConfigError([f"unknown model_ref: {model_ref}"]) from None


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError([f"cannot read {path}: {exc.strerror or exc}"]) from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError([f"invalid YAML in {path}: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError([f"{path}: top-level value must be a mapping"])
    return data


def load_policy(path: str | Path) -> PolicyConfig:
    """Load a policy file such as ``config/policies/strict.yaml``."""
    data = _read_yaml(Path(path))
    try:
        return PolicyConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(_format(exc)) from exc


def load_config(path: str | Path, *, runtime: RuntimeMode | str | None = None) -> Config:
    """Load a config file.

    ``policy`` may be an inline mapping or a string path to a policy file (relative to the
    config file). ``runtime`` overrides the file value (the ``--runtime`` flag); it must be
    given in the file or as an argument, there is no default.
    """
    cfg_path = Path(path)
    data = _read_yaml(cfg_path)
    if runtime is not None:
        data["runtime"] = str(runtime)
    policy = data.get("policy")
    if isinstance(policy, str):
        pol_path = Path(policy)
        if not pol_path.is_absolute():
            pol_path = cfg_path.parent / pol_path
        data["policy"] = _read_yaml(pol_path)
    try:
        cfg = Config.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(_format(exc)) from exc
    errors: list[str] = []
    if cfg.default_model is not None and cfg.default_model not in cfg.models:
        errors.append(f"default_model {cfg.default_model!r} not in models")
    if errors:
        raise ConfigError(errors)
    return cfg


def _format(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}" for e in exc.errors()]
