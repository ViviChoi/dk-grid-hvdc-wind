"""Configuration loading and repository path-containment helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = REPO_ROOT / "config.yaml"
DEFAULT_EDS_SCHEMA_PATH = REPO_ROOT / "config" / "eds_schema_verified.yaml"


def resolve_within_repo(path: str | Path, base_dir: Path | None = None) -> Path:
    """Resolve a path and enforce strict containment within ``base_dir`` (default ``REPO_ROOT``)."""
    root = (base_dir or REPO_ROOT).resolve()
    candidate = Path(path)
    resolved = (root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Path escapes allowed root {root.name}: {path}")
    return resolved


def load_yaml_file(path: Path) -> dict[str, Any]:
    """Safely load a YAML mapping contained inside ``REPO_ROOT``."""
    safe_path = resolve_within_repo(path)
    with safe_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {safe_path.name}, got {type(data).__name__}")
    return data


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load ``config.yaml`` (single source of truth)."""
    target = resolve_within_repo(path) if path is not None else DEFAULT_CONFIG_PATH
    return load_yaml_file(target)


def load_eds_schema(path: str | Path | None = None) -> dict[str, Any]:
    """Load verified Energi Data Service metadata from ``config/eds_schema_verified.yaml``."""
    target = resolve_within_repo(path) if path is not None else DEFAULT_EDS_SCHEMA_PATH
    return load_yaml_file(target)
