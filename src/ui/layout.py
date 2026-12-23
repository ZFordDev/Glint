"""Load, validate, instantiate, and save user widget layouts."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.core.settings_storage import config_dir
from src.ui.widgets import WIDGET_TYPES, BaseWidget

GEOMETRY_FIELDS = ("x", "y", "width", "height")
# ZFordDev: allow an 8K-wide HUD while keeping geometry well below Qt's overflow and huge-window limits.
MAX_GEOMETRY = 8192

DEFAULT_LAYOUT: dict[str, Any] = {
    "schema_version": 1,
    "width": 280,
    "height": 332,
    "widgets": [
        {"type": "cpu", "x": 22, "y": 30, "width": 236, "height": 38},
        {"type": "cpu_temp", "x": 22, "y": 72, "width": 236, "height": 38},
        {"type": "ram", "x": 22, "y": 114, "width": 236, "height": 38},
        {"type": "disk", "x": 22, "y": 156, "width": 236, "height": 38},
        {"type": "gpu_usage", "x": 22, "y": 198, "width": 236, "height": 38},
        {"type": "gpu_temp", "x": 22, "y": 240, "width": 236, "height": 38},
        {"type": "network", "x": 22, "y": 286, "width": 236, "height": 28},
    ],
}


def layout_path(name: str = "default") -> Path:
    safe_name = "".join(character for character in name if character.isalnum() or character in "-_") or "default"
    return config_dir() / f"{safe_name}_layout.json"


def _is_number(value: object) -> bool:
    # ZFordDev: bounds also reject NaN, infinity and huge integers without converting them to floats.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -MAX_GEOMETRY <= value <= MAX_GEOMETRY


def _valid_widget(definition: object) -> bool:
    """Accept only widget entries whose geometry fields will not crash QRectF."""
    # ZFordDev: malformed type values and reserved constructor arguments must not discard otherwise valid widgets.
    if not isinstance(definition, dict) or "self" in definition or not isinstance(definition.get("type"), str):
        return False
    if definition["type"] not in WIDGET_TYPES:
        return False
    for field in GEOMETRY_FIELDS:
        if field in definition:
            value = definition[field]
            if not _is_number(value) or (field in ("width", "height") and value <= 0):
                return False
    disk = definition.get("disk")
    return disk is None or isinstance(disk, str)


def load_layout(name: str = "default", path: Path | None = None) -> dict[str, Any]:
    target = path or layout_path(name)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("widgets"), list):
            raise TypeError  # caught below so wrong shapes fall back instead of escaping
        # ZFordDev: invalid dimensions use their defaults without losing valid widget definitions.
        for field in ("width", "height"):
            value = data.get(field)
            if not _is_number(value) or value < 1:
                data[field] = DEFAULT_LAYOUT[field]
        widgets = data["widgets"]
        data["widgets"] = [item for item in widgets if _valid_widget(item)]
        # ZFordDev: recover an entirely malformed list, but keep a deliberately empty layout empty.
        if widgets and not data["widgets"]:
            data["widgets"] = deepcopy(DEFAULT_LAYOUT["widgets"])
        return data
    except (OSError, json.JSONDecodeError, ValueError, TypeError, RecursionError):
        # ZFordDev: deeply nested corrupt JSON uses the same recovery path as other malformed layouts.
        return deepcopy(DEFAULT_LAYOUT)


def create_widgets(layout: dict[str, Any]) -> list[BaseWidget]:
    widgets = []
    for definition in layout.get("widgets", []):
        widget_type = definition.get("type")
        if widget_type in WIDGET_TYPES:
            options = {key: value for key, value in definition.items() if key != "type"}
            widgets.append(WIDGET_TYPES[widget_type](**options))
    return widgets


def save_layout(
    widgets: list[BaseWidget], width: int, height: int, name: str = "default", path: Path | None = None
) -> None:
    target = path or layout_path(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "width": width,
        "height": height,
        "widgets": [widget.serialize() for widget in widgets],
    }
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
