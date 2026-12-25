"""Load YAML configuration into validated models."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from project_edge.config.validation import (
    EDGE_001_ALLOWED_OVERRIDES,
    ExperimentConfig,
    ExperimentFile,
    ProjectConfig,
)


class ConfigError(Exception):
    pass


def repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists() and (parent / "config").is_dir():
            return parent
    raise ConfigError("cannot locate the project-edge repository root")


def read_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_project(root: Path) -> ProjectConfig:
    return ProjectConfig.model_validate(read_yaml(root / "config" / "project.yaml"))


def _experiment_files(root: Path) -> dict[str, Path]:
    out = {}
    for p in sorted((root / "config" / "experiments").glob("*.yaml")):
        exp_id = read_yaml(p).get("experiment_id")
        if exp_id in out:
            raise ConfigError(f"duplicate experiment_id {exp_id} in {p} and {out[exp_id]}")
        out[exp_id] = p
    return out


def list_experiments(root: Path) -> list[str]:
    return list(_experiment_files(root))


def load_experiment(root: Path, experiment_id: str) -> ExperimentConfig:
    files = _experiment_files(root)
    if experiment_id not in files:
        raise ConfigError(f"unknown experiment {experiment_id}; known: {sorted(files)}")
    exp = ExperimentFile.model_validate(read_yaml(files[experiment_id]))
    base = load_project(root).model_dump(mode="json")
    for section, values in exp.overrides.items():
        if section not in ("strategy", "execution", "portfolio") or not isinstance(values, dict):
            raise ConfigError(f"{experiment_id}: overrides may only touch strategy/execution/portfolio")
        for key, value in values.items():
            if experiment_id.startswith("EDGE-001") and (section, key) not in EDGE_001_ALLOWED_OVERRIDES:
                raise ConfigError(f"{experiment_id}: EDGE-001 parameters are locked; cannot override {section}.{key}")
            if key not in base[section]:
                raise ConfigError(f"{experiment_id}: unknown parameter {section}.{key}")
            base[section][key] = value
    base.pop("market_hours")
    return ExperimentConfig.model_validate(
        {"experiment_id": exp.experiment_id, "hypothesis": exp.hypothesis.strip(), **base})


def config_hash(cfg: ExperimentConfig) -> str:
    canonical = json.dumps(cfg.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
