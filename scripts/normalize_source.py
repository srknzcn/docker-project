#!/usr/bin/env python3
"""Normalize application payload under the mandatory project-root www directory."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from detect_project import detect_project


VALID_RUNTIME = {"node", "php", "python"}
VALID_TOPOLOGY = {"single", "split-web", "mobile-backend"}
PRESERVE_NAMES = {
    ".DS_Store",
    ".codex",
    ".circleci",
    ".dockerignore",
    ".git",
    ".gitattributes",
    ".github",
    ".gitignore",
    ".gitmodules",
    ".gitlab-ci.yml",
    ".idea",
    ".vscode",
    "AGENTS.md",
    "Dockerfile",
    "Jenkinsfile",
    "CLAUDE.md",
    "azure-pipelines.yml",
    "bitbucket-pipelines.yml",
    "compose.yaml",
    "compose.yml",
    "docker",
    "docker-compose.yaml",
    "docker-compose.yml",
    "docs",
    "etc",
    "www",
}
MANAGED_ROOT_ENV = {".env.dev", ".env.prod", ".env.dev.example", ".env.prod.example"}
PRESERVE_PREFIXES = (
    "CHANGELOG",
    "CODE_OF_CONDUCT",
    "CONTRIBUTING",
    "LICENSE",
    "README",
)


class NormalizeError(RuntimeError):
    pass


def _has_managed_docker_manifest(root: Path) -> bool:
    path = root / "docker" / "project.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(manifest, dict) and manifest.get("generator") == "docker-project"


def _is_preserved(path: Path, preserve_root_env: bool) -> bool:
    if preserve_root_env and path.name in MANAGED_ROOT_ENV:
        return True
    return path.name in PRESERVE_NAMES or path.name.upper().startswith(PRESERVE_PREFIXES)


def _resolve_selection(
    detection: dict[str, Any], runtime_arg: str, topology_arg: str
) -> tuple[str, str]:
    selected = detection.get("selection") or {}
    runtime = selected.get("runtime") if runtime_arg == "auto" else runtime_arg
    topology = selected.get("topology") if topology_arg == "auto" else topology_arg
    if runtime not in VALID_RUNTIME:
        raise NormalizeError("Runtime cannot be inferred safely; obtain node, php, or python from the user")
    if topology not in VALID_TOPOLOGY:
        raise NormalizeError(
            "Topology cannot be inferred safely; obtain single, split-web, or mobile-backend from the user"
        )
    return runtime, topology


def _desired_directories(topology: str) -> list[str]:
    if topology == "single":
        return ["www"]
    if topology == "split-web":
        return ["www", "www/backend", "www/frontend"]
    return ["www", "www/backend", "www/mobile"]


def _payload_entries(root: Path, preserve_root_env: bool) -> list[Path]:
    return [
        entry
        for entry in sorted(root.iterdir(), key=lambda item: item.name.lower())
        if not _is_preserved(entry, preserve_root_env)
    ]


def _ensure_supported_git_layout(root: Path, payload: list[Path]) -> None:
    if payload and (root / ".gitmodules").is_file():
        raise NormalizeError(
            "Git submodules require a dedicated path migration; do not move them with the generic normalizer"
        )
    nested = [entry.name for entry in payload if entry.is_dir() and (entry / ".git").exists()]
    if nested:
        raise NormalizeError(
            "Nested Git repositories require a dedicated migration: " + ", ".join(sorted(nested))
        )


def build_plan(root: Path, runtime_arg: str, topology_arg: str) -> dict[str, Any]:
    detection = detect_project(root)
    runtime, topology = _resolve_selection(detection, runtime_arg, topology_arg)
    www = root / "www"
    if www.is_symlink():
        raise NormalizeError("www must be a real directory inside the project root, not a symlink")
    if www.exists() and not www.is_dir():
        raise NormalizeError("www exists but is not a directory")

    preserve_root_env = _has_managed_docker_manifest(root)
    payload = _payload_entries(root, preserve_root_env)
    _ensure_supported_git_layout(root, payload)
    moves = [{"from": item.name, "to": f"www/{item.name}"} for item in payload]
    collisions = [move["to"] for move in moves if (root / move["to"]).exists()]
    if collisions:
        raise NormalizeError("www target collisions must be resolved first: " + ", ".join(collisions))

    candidates = detection.get("candidates") or []
    desired = ["www"] if payload or candidates else _desired_directories(topology)
    create = [relative for relative in desired if not (root / relative).is_dir()]
    candidate_paths = [str(candidate.get("path", "")) for candidate in candidates]
    normalized_candidates = [path for path in candidate_paths if path == "www" or path.startswith("www/")]

    if moves:
        mode = "normalize-existing"
    elif detection.get("folder_state") == "empty" or not candidates:
        mode = "initialize-empty"
    elif len(normalized_candidates) == len(candidate_paths):
        mode = "already-normalized"
    else:
        mode = "initialize-layout"

    return {
        "project_root": str(root),
        "folder_state": detection.get("folder_state"),
        "mode": mode,
        "runtime": runtime,
        "topology": topology,
        "create": create,
        "move": moves,
        "preserve": [
            entry.name
            for entry in sorted(root.iterdir(), key=lambda item: item.name.lower())
            if _is_preserved(entry, preserve_root_env) and entry.name != "www"
        ],
        "rerun_detector": bool(moves),
    }


def apply_plan(root: Path, plan: dict[str, Any]) -> dict[str, Any]:
    moves = [(root / item["from"], root / item["to"]) for item in plan["move"]]
    for source, target in moves:
        if not source.exists() and not source.is_symlink():
            raise NormalizeError(f"Source disappeared before apply: {source.name}")
        if target.exists() or target.is_symlink():
            raise NormalizeError(f"Target appeared before apply: {target.relative_to(root)}")

    created: list[Path] = []
    completed: list[tuple[Path, Path]] = []
    try:
        for relative in plan["create"]:
            directory = root / relative
            if not directory.exists():
                directory.mkdir(parents=True, exist_ok=False)
                created.append(directory)
        (root / "www").mkdir(exist_ok=True)
        for source, target in moves:
            os.replace(source, target)
            completed.append((source, target))
    except Exception as exc:
        rollback_errors: list[str] = []
        for source, target in reversed(completed):
            try:
                if target.exists() or target.is_symlink():
                    os.replace(target, source)
            except OSError as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        for directory in sorted(created, key=lambda item: len(item.parts), reverse=True):
            try:
                directory.rmdir()
            except OSError:
                pass
        suffix = ""
        if rollback_errors:
            suffix = " Rollback errors: " + "; ".join(rollback_errors)
        raise NormalizeError(f"Source normalization failed: {exc}.{suffix}") from exc

    result = dict(plan)
    result["status"] = "applied"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--runtime", choices=("auto", "node", "php", "python"), default="auto")
    parser.add_argument(
        "--topology", choices=("auto", "single", "split-web", "mobile-backend"), default="auto"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--dry-run", action="store_true")
    action.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    root = args.project_root.resolve()
    if not root.is_dir():
        parser.error(f"Project root is not a directory: {root}")
    try:
        plan = build_plan(root, args.runtime, args.topology)
        result = plan if args.dry_run else apply_plan(root, plan)
    except NormalizeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
