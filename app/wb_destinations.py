"""Persistent user-managed Wildberries destination list."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

DEFAULT_DESTINATIONS = {
    "Москва": "-1257786",
    "Санкт-Петербург": "-1205339",
    "Казань": "-2133462",
    "Сыктывкар": "123585595",
}


class DestinationStoreError(RuntimeError):
    """The saved WB destination list could not be read or written."""


def destinations_path() -> Path:
    root = os.environ.get("LOCALAPPDATA")
    base = Path(root) if root else Path.home() / "AppData" / "Local"
    return base / "JKeratinPriceParser-Test" / "wb_destinations.json"


def validate_city_name(value: str) -> str:
    name = str(value or "").strip()
    if not name or len(name) > 60 or any(ord(char) < 32 for char in name):
        raise ValueError("Название города должно содержать от 1 до 60 символов.")
    if name.casefold() in {item.casefold() for item in DEFAULT_DESTINATIONS}:
        raise ValueError("Этот город уже есть в стандартном списке.")
    return name


def validate_dest_code(value: str) -> str:
    dest = str(value or "").strip()
    if not re.fullmatch(r"-?\\d{1,12}", dest):
        raise ValueError("DEST должен быть числовым кодом, например -1257786.")
    return dest


def load_destinations(path: Path | None = None) -> dict[str, str]:
    result = dict(DEFAULT_DESTINATIONS)
    target = path or destinations_path()
    if not target.is_file():
        return result
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("version") != 1:
            raise ValueError("Неизвестный формат файла городов WB.")
        custom = payload.get("custom", {})
        if not isinstance(custom, dict):
            raise ValueError("Список пользовательских городов повреждён.")
        seen = {name.casefold() for name in result}
        for raw_name, raw_dest in custom.items():
            name = str(raw_name).strip()
            dest = validate_dest_code(raw_dest)
            if not name or len(name) > 60 or any(ord(char) < 32 for char in name):
                raise ValueError("В файле сохранён некорректный город.")
            if name.casefold() in seen:
                raise ValueError(f"Город «{name}» повторяется в списке.")
            result[name] = dest
            seen.add(name.casefold())
        return result
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise DestinationStoreError(
            "Не удалось прочитать сохранённые города WB. "
            "Проверьте файл wb_destinations.json в LocalAppData."
        ) from exc


def save_destinations(destinations: dict[str, str], path: Path | None = None) -> None:
    target = path or destinations_path()
    custom: dict[str, str] = {}
    seen = {name.casefold() for name in DEFAULT_DESTINATIONS}
    for raw_name, raw_dest in destinations.items():
        name = str(raw_name).strip()
        dest = validate_dest_code(raw_dest)
        if name.casefold() in {item.casefold() for item in DEFAULT_DESTINATIONS}:
            default_name = next(
                item for item in DEFAULT_DESTINATIONS if item.casefold() == name.casefold()
            )
            if dest != DEFAULT_DESTINATIONS[default_name]:
                raise ValueError(f"Нельзя изменить стандартный DEST города «{default_name}».")
            continue
        if not name or len(name) > 60 or any(ord(char) < 32 for char in name):
            raise ValueError("Название города должно содержать от 1 до 60 символов.")
        if name.casefold() in seen:
            raise ValueError(f"Город «{name}» указан несколько раз.")
        custom[name] = dest
        seen.add(name.casefold())

    payload = json.dumps(
        {"version": 1, "custom": custom},
        ensure_ascii=False, indent=2
    )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, target)
    except OSError as exc:
        raise DestinationStoreError("Не удалось сохранить список городов WB.") from exc
