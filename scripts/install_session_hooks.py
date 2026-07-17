#!/usr/bin/env python3
"""Install idempotent SessionStart hooks without replacing unrelated settings."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import tempfile
from datetime import datetime, timezone
from typing import Any


HOOK_MARKER = "docker-project-auto-update"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--updater", type=Path, required=True)
    parser.add_argument("--codex-config", type=Path)
    parser.add_argument("--claude-config", type=Path)
    args = parser.parse_args()
    if args.codex_config is None and args.claude_config is None:
        parser.error("at least one of --codex-config or --claude-config is required")
    return args


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}

    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw) if raw.strip() else {}
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} geçerli JSON olarak okunamadı: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"{path} üst seviyede bir JSON object içermeli")
    return data


def merged_config(config: dict[str, Any], command: str) -> dict[str, Any]:
    result = json.loads(json.dumps(config))
    hooks = result.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("'hooks' alanı bir JSON object olmalı")

    session_start = hooks.setdefault("SessionStart", [])
    if not isinstance(session_start, list):
        raise ValueError("'hooks.SessionStart' alanı bir JSON array olmalı")

    cleaned_groups: list[Any] = []
    for group in session_start:
        if not isinstance(group, dict):
            raise ValueError("SessionStart matcher kayıtları JSON object olmalı")

        handlers = group.get("hooks")
        if not isinstance(handlers, list):
            raise ValueError("Her SessionStart matcher kaydı bir 'hooks' array içermeli")

        kept_handlers = []
        for handler in handlers:
            if not isinstance(handler, dict):
                raise ValueError("SessionStart hook handler kayıtları JSON object olmalı")
            existing_command = handler.get("command", "")
            if isinstance(existing_command, str) and HOOK_MARKER in existing_command:
                continue
            kept_handlers.append(handler)

        if kept_handlers:
            cleaned_group = dict(group)
            cleaned_group["hooks"] = kept_handlers
            cleaned_groups.append(cleaned_group)

    cleaned_groups.append(
        {
            "matcher": "startup",
            "hooks": [
                {
                    "type": "command",
                    "command": command,
                    "timeout": 30,
                    "statusMessage": "docker-project skill güncelleniyor",
                }
            ],
        }
    )
    hooks["SessionStart"] = cleaned_groups
    return result


def write_config(path: Path, original: dict[str, Any], updated: dict[str, Any]) -> bool:
    if original == updated:
        return False

    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode = path.stat().st_mode & 0o777 if path.exists() else 0o600

    if path.exists():
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.name}.backup-{timestamp}")
        shutil.copy2(path, backup)

    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            json.dump(updated, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
            temporary_name = temporary.name
        os.chmod(temporary_name, existing_mode)
        os.replace(temporary_name, path)
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)

    return True


def main() -> int:
    args = parse_args()
    updater = args.updater.expanduser().resolve()
    if not updater.is_file():
        raise SystemExit(f"Güncelleme scripti bulunamadı: {updater}")

    command = f"{shlex.quote(str(updater))} --quiet # {HOOK_MARKER}"
    try:
        configs: list[tuple[str, Path]] = []
        if args.codex_config is not None:
            configs.append(("Codex", args.codex_config.expanduser()))
        if args.claude_config is not None:
            configs.append(("Claude Code", args.claude_config.expanduser()))

        prepared: list[tuple[str, Path, dict[str, Any], dict[str, Any]]] = []
        for label, path in configs:
            original = load_config(path)
            prepared.append((label, path, original, merged_config(original, command)))
    except ValueError as exc:
        raise SystemExit(f"Hook kurulamadı: {exc}") from exc

    for label, path, original, updated in prepared:
        changed = write_config(path, original, updated)
        print(f"{label} hook: {'güncellendi' if changed else 'zaten güncel'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
