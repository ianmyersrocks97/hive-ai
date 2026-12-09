"""Trusted default configuration resource lookup for source and wheel installs."""
from __future__ import annotations

from importlib import resources
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parents[2]
SOURCE_CONFIGS = SOURCE_ROOT / "configs"
_SOURCE_LAYOUT = (
    Path(__file__).resolve() == SOURCE_ROOT / "src" / "hive" / "resources.py"
    and (SOURCE_ROOT / "pyproject.toml").is_file()
)


def config_path(*parts: str) -> Path:
    """Resolve a trusted default config, preferring this source checkout when present.

    Installed defaults always come from package data. The process working directory is
    intentionally never consulted, so an unrelated ``configs/`` cannot shadow policy.
    """
    source = SOURCE_CONFIGS.joinpath(*parts)
    if _SOURCE_LAYOUT and (source.is_file() or source.is_dir()):
        return source
    packaged = resources.files("hive").joinpath("_data", *parts)
    path = Path(str(packaged))
    if path.exists():
        return path
    raise FileNotFoundError(f"HIVE packaged configuration resource not found: {'/'.join(parts)}")
