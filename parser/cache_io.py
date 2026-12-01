import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


def read_json(path: str | None, default: Any) -> Any:
    """Read a JSON cache file without keeping it in memory afterwards."""
    if not path:
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError):
        logger.exception("Failed to read cache file %s", path)
        return default


def validate_json(path: str) -> None:
    """Fail fast on a corrupt cache file during startup."""
    with open(path, "r", encoding="utf-8") as f:
        json.load(f)


def write_json(path: str | None, data: Any) -> None:
    """Write a JSON cache atomically so a crash cannot leave a truncated file."""
    if not path:
        raise FileExistsError("No data path")
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    os.replace(tmp_path, path)
