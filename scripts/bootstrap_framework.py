#!/usr/bin/env python3
"""Run a verified framework bootstrap command into an atomic www staging target."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

from detect_project import detect_project


VALID_RUNTIME = {"node", "php", "python"}
FRAMEWORK_ALIASES = {
    "nest": "nestjs",
    "nest.js": "nestjs",
    "reactnative": "react-native",
    "react_native": "react-native",
}
KNOWN_FRAMEWORKS = {
    "django",
    "expo",
    "express",
    "fastapi",
    "fastify",
    "flask",
    "laravel",
    "nestjs",
    "next",
    "nuxt",
    "react-native",
    "symfony",
    "vite",
}


class BootstrapError(RuntimeError):
    pass


def _safe_target(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise BootstrapError("Bootstrap target must stay inside the project root")
    normalized = path.as_posix().rstrip("/")
    if normalized != "www" and not normalized.startswith("www/"):
        raise BootstrapError("Bootstrap target must be www or a directory below www")
    return normalized


def _normalize_framework(value: str) -> str:
    framework = value.strip().lower()
    return FRAMEWORK_ALIASES.get(framework, framework)


def _command(value: str) -> list[str]:
    try:
        command = json.loads(value)
    except json.JSONDecodeError as exc:
        raise BootstrapError(f"--command-json must contain a JSON string array: {exc}") from exc
    if not isinstance(command, list) or not command or not all(
        isinstance(item, str) and item for item in command
    ):
        raise BootstrapError("--command-json must contain a non-empty JSON string array")
    if not any("{target}" in item for item in command):
        raise BootstrapError("Bootstrap command must contain a {target} placeholder")
    return command


def _target_is_empty(path: Path) -> bool:
    return path.is_dir() and next(path.iterdir(), None) is None


def _render_command(command: list[str], target: str) -> list[str]:
    return [item.replace("{target}", target) for item in command]


def _cleanup_staging(staging: Path) -> None:
    if not staging.name.startswith(".docker-project-bootstrap-"):
        return
    if staging.is_symlink():
        staging.unlink()
    elif staging.exists():
        shutil.rmtree(staging)


def _verify_generated_project(
    root: Path, target_relative: str, runtime: str, framework: str
) -> dict[str, Any]:
    target = root / target_relative
    if (target / ".git").exists():
        raise BootstrapError("Framework bootstrap created a nested Git repository; use its no-git option")
    detection = detect_project(root)
    candidate = next(
        (item for item in detection.get("candidates", []) if item.get("path") == target_relative),
        None,
    )
    if not candidate:
        raise BootstrapError("Bootstrapped target has no recognized runtime manifest or entrypoint")
    if candidate.get("runtime") != runtime:
        raise BootstrapError("Bootstrapped target runtime does not match the requested runtime")
    detected_framework = candidate.get("framework")
    if framework in KNOWN_FRAMEWORKS and detected_framework != framework:
        raise BootstrapError(
            "Bootstrapped target does not match the requested recognized framework "
            f"(detected: {detected_framework or 'unknown'})"
        )
    return {
        "runtime": candidate.get("runtime"),
        "framework": detected_framework,
        "evidence": candidate.get("evidence", []),
    }


def _preflight_executable(command: list[str]) -> None:
    executable = command[0]
    if os.path.isabs(executable):
        if not Path(executable).is_file():
            raise BootstrapError(f"Bootstrap executable does not exist: {executable}")
        return
    if shutil.which(executable) is None:
        raise BootstrapError(f"Bootstrap executable is not available locally: {executable}")


def apply_bootstrap(
    root: Path,
    target_relative: str,
    runtime: str,
    framework: str,
    command: list[str],
    target_mode: str,
) -> dict[str, Any]:
    target = root / target_relative
    if target.exists() and not _target_is_empty(target):
        raise BootstrapError(f"Bootstrap target is not empty: {target_relative}")
    if target.is_symlink():
        raise BootstrapError("Bootstrap target may not be a symlink")

    staging = target.parent / f".docker-project-bootstrap-{target.name}-{uuid.uuid4().hex[:10]}"
    staging_relative = staging.relative_to(root).as_posix()
    rendered = _render_command(command, str(staging))
    _preflight_executable(rendered)
    target.parent.mkdir(parents=True, exist_ok=True)
    had_empty_target = target.exists()

    try:
        if target_mode == "existing":
            staging.mkdir()
        result = subprocess.run(rendered, cwd=root, check=False)
        if result.returncode:
            raise BootstrapError(f"Framework bootstrap command failed with exit code {result.returncode}")
        if not staging.is_dir() or next(staging.iterdir(), None) is None:
            raise BootstrapError("Framework bootstrap command did not create a non-empty target")
        if had_empty_target:
            target.rmdir()
        os.replace(staging, target)
        try:
            detected = _verify_generated_project(root, target_relative, runtime, framework)
        except (BootstrapError, OSError):
            os.replace(target, staging)
            if had_empty_target:
                target.mkdir()
            raise
    except Exception:
        _cleanup_staging(staging)
        raise

    return {
        "status": "applied",
        "project_root": str(root),
        "target": target_relative,
        "runtime": runtime,
        "framework": framework,
        "command": _render_command(command, "{staging-target}"),
        "staging": staging_relative,
        "detected": detected,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--target", required=True)
    parser.add_argument("--runtime", required=True, choices=tuple(sorted(VALID_RUNTIME)))
    parser.add_argument("--framework", required=True)
    parser.add_argument("--command-json", required=True)
    parser.add_argument(
        "--target-mode",
        choices=("creates", "existing"),
        default="creates",
        help="Whether the framework command creates the target or requires an existing empty directory",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--dry-run", action="store_true")
    action.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    root = args.project_root.resolve()
    if not root.is_dir():
        parser.error(f"Project root is not a directory: {root}")
    try:
        target = _safe_target(args.target)
        framework = _normalize_framework(args.framework)
        if not framework:
            raise BootstrapError("Framework is required")
        command = _command(args.command_json)
        if args.dry_run:
            target_path = root / target
            if target_path.is_symlink():
                raise BootstrapError("Bootstrap target may not be a symlink")
            if target_path.exists() and not _target_is_empty(target_path):
                raise BootstrapError(f"Bootstrap target is not empty: {target}")
            result: dict[str, Any] = {
                "status": "planned",
                "project_root": str(root),
                "target": target,
                "runtime": args.runtime,
                "framework": framework,
                "target_mode": args.target_mode,
                "command": _render_command(command, "{staging-target}"),
            }
        else:
            result = apply_bootstrap(
                root, target, args.runtime, framework, command, args.target_mode
            )
    except (BootstrapError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
