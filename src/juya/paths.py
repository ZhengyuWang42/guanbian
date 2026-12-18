"""Local path configuration shared by command-line entry points."""

import os
from pathlib import Path


def configured_path(override: Path | None, variable: str, default: Path) -> Path:
    if override is not None:
        return override
    value = os.environ.get(variable)
    if value is None:
        return default
    if not value.strip():
        raise ValueError(f"{variable} is set but empty")
    return Path(value)


def data_root(override: Path | None = None) -> Path:
    return configured_path(override, "JUYA_DATA_DIR", Path("data"))


def report_root() -> Path:
    root = configured_path(None, "JUYA_REPORT_DIR", Path("local-reports"))
    project = Path(__file__).resolve().parents[2]
    resolved = root.resolve()
    if resolved.is_relative_to(project) and not resolved.is_relative_to(project / "local-reports"):
        raise ValueError("An in-repository report root must be under ignored local-reports")
    return root


def require_archive(root: Path) -> None:
    if (root / ".restore-incomplete").exists() or (root / ".backup-incomplete").exists():
        raise ValueError("Incomplete archive; select a verified data root")
    if not (root / "atlas.sqlite3").is_file():
        raise ValueError("Archive database does not exist in the selected data root (atlas.sqlite3)")
