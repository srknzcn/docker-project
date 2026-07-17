#!/usr/bin/env python3
"""Read-only runtime and topology detection for docker-project."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


SKIP_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "dist",
    "build",
    ".next",
    ".expo",
    "coverage",
    "logs",
    "recordings",
    "docker",
    "etc",
}

NODE_BACKEND = {
    "express",
    "fastify",
    "koa",
    "hapi",
    "@hapi/hapi",
    "@nestjs/core",
    "adonisjs",
}
NODE_FRONTEND = {
    "react",
    "react-dom",
    "vue",
    "svelte",
    "vite",
    "next",
    "nuxt",
    "@angular/core",
}
NODE_MOBILE = {"expo", "react-native", "@react-native-community/cli"}

BACKEND_DIR_NAMES = {"api", "backend", "server", "service", "services"}
FRONTEND_DIR_NAMES = {"frontend", "ui", "web", "client", "admin", "dashboard"}
MOBILE_DIR_NAMES = {"mobile", "ios-app", "android-app", "native"}
EMPTY_FOLDER_METADATA = {".DS_Store", ".git", ".gitattributes", ".gitignore"}


def _folder_entries(project_root: Path) -> list[str]:
    """Return non-metadata root entries without reading their contents."""
    try:
        entries = sorted(project_root.iterdir(), key=lambda path: path.name.lower())
    except OSError:
        return []
    return [entry.name for entry in entries if entry.name not in EMPTY_FOLDER_METADATA]


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _load_text(path: Path, limit: int = 200_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except OSError:
        return ""


def _node_metadata(directory: Path) -> dict[str, Any]:
    package_path = directory / "package.json"
    package = _load_json(package_path)
    dependencies: dict[str, Any] = {}
    for field in ("dependencies", "devDependencies", "peerDependencies"):
        value = package.get(field, {})
        if isinstance(value, dict):
            dependencies.update(value)
    scripts = package.get("scripts", {})
    if not isinstance(scripts, dict):
        scripts = {}
    return {
        "dependencies": sorted(str(key) for key in dependencies),
        "scripts": {str(key): str(value) for key, value in scripts.items()},
        "workspaces": bool(package.get("workspaces")),
    }


def _node_framework(dependencies: set[str]) -> str | None:
    ordered = (
        ("@nestjs/core", "nestjs"),
        ("next", "next"),
        ("nuxt", "nuxt"),
        ("fastify", "fastify"),
        ("express", "express"),
        ("koa", "koa"),
        ("@hapi/hapi", "hapi"),
        ("hapi", "hapi"),
        ("vite", "vite"),
        ("react", "react"),
        ("vue", "vue"),
        ("svelte", "svelte"),
    )
    return next((framework for dependency, framework in ordered if dependency in dependencies), None)


def _python_framework(directory: Path) -> str | None:
    requirement_files = sorted(directory.glob("requirements*.txt"))
    sample = "\n".join(
        _load_text(path)
        for path in (
            directory / "pyproject.toml",
            directory / "main.py",
            directory / "app.py",
            directory / "manage.py",
            *requirement_files,
        )
        if path.exists()
    ).lower()
    if "fastapi" in sample:
        return "fastapi"
    if "django" in sample or (directory / "manage.py").exists():
        return "django"
    if "flask" in sample:
        return "flask"
    return None


def _php_framework(directory: Path) -> str | None:
    if (directory / "artisan").exists():
        return "laravel"
    composer = _load_json(directory / "composer.json")
    dependencies: dict[str, Any] = {}
    for field in ("require", "require-dev"):
        value = composer.get(field, {})
        if isinstance(value, dict):
            dependencies.update(value)
    names = set(dependencies)
    if "laravel/framework" in names:
        return "laravel"
    if "symfony/framework-bundle" in names:
        return "symfony"
    return None


def _path_role(relative: Path) -> str | None:
    names = {part.lower() for part in relative.parts}
    if names & MOBILE_DIR_NAMES:
        return "mobile"
    if names & BACKEND_DIR_NAMES:
        return "backend"
    if names & FRONTEND_DIR_NAMES:
        return "frontend"
    return None


def _analyze_directory(project_root: Path, directory: Path, files: set[str]) -> dict[str, Any] | None:
    relative = directory.relative_to(project_root)
    relative_text = "." if not relative.parts else relative.as_posix()
    evidence: list[str] = []
    runtimes: list[str] = []
    framework: str | None = None
    node = {"dependencies": [], "scripts": {}, "workspaces": False}

    requirement_files = sorted(
        name for name in files if name.startswith("requirements") and name.endswith(".txt")
    )
    php_marker = "composer.json" in files or "artisan" in files
    python_marker = bool({"pyproject.toml", "uv.lock", "manage.py"} & files) or bool(requirement_files)
    php_entrypoint = next((name for name in ("index.php", "app.php") if name in files), None)
    python_entrypoint = next(
        (name for name in ("main.py", "app.py", "manage.py", "wsgi.py", "asgi.py") if name in files),
        None,
    )
    has_php = php_marker or php_entrypoint is not None
    has_python = python_marker or python_entrypoint is not None
    has_node = "package.json" in files

    if has_php:
        runtimes.append("php")
        if "composer.json" in files:
            evidence.append(f"{relative_text}/composer.json")
        elif "artisan" in files:
            evidence.append(f"{relative_text}/artisan")
        else:
            evidence.append(f"{relative_text}/{php_entrypoint}")
        framework = _php_framework(directory)
    if has_python:
        runtimes.append("python")
        python_markers = ("pyproject.toml", "uv.lock", "manage.py", *requirement_files)
        for marker in python_markers:
            if marker in files:
                evidence.append(f"{relative_text}/{marker}")
        if not any(marker in files for marker in python_markers) and python_entrypoint:
            evidence.append(f"{relative_text}/{python_entrypoint}")
        framework = framework or _python_framework(directory)
    if has_node:
        node = _node_metadata(directory)
        evidence.append(f"{relative_text}/package.json")
        # package.json beside PHP/Python is normally asset tooling, not a second service.
        if not has_php and not has_python:
            runtimes.append("node")

    if not runtimes:
        return None

    explicit_role = _path_role(relative)
    dependencies = set(node["dependencies"])
    if has_node and not has_php and not has_python:
        framework = _node_framework(dependencies)
    if dependencies & NODE_MOBILE:
        role = "mobile"
        framework = "expo" if "expo" in dependencies else "react-native"
    elif explicit_role:
        role = explicit_role
    elif runtimes[0] in {"php", "python"}:
        role = "backend"
    elif dependencies & NODE_BACKEND:
        role = "backend"
    elif dependencies & NODE_FRONTEND:
        role = "app" if relative_text == "." else "frontend"
    else:
        role = "app" if relative_text == "." else "unknown"

    conflict = len(runtimes) > 1
    return {
        "path": relative_text,
        "runtime": runtimes[0] if not conflict else None,
        "runtimes": runtimes,
        "role": role,
        "framework": framework,
        "scripts": node["scripts"],
        "workspace_manifest": bool(node["workspaces"]),
        "evidence": sorted(set(evidence)),
        "conflict": conflict,
        "source_only": not php_marker and not python_marker and not has_node,
    }


def detect_project(project_root: Path, max_depth: int = 4) -> dict[str, Any]:
    root = project_root.resolve()
    if not root.is_dir():
        raise ValueError(f"Project root is not a directory: {root}")

    folder_entries = _folder_entries(root)
    candidates: list[dict[str, Any]] = []
    for current, dirnames, filenames in os.walk(root):
        current_path = Path(current)
        relative = current_path.relative_to(root)
        depth = len(relative.parts)
        dirnames[:] = sorted(
            name for name in dirnames if name not in SKIP_DIRS and not name.startswith(".worktree")
        )
        if depth >= max_depth:
            dirnames[:] = []
        candidate = _analyze_directory(root, current_path, set(filenames))
        if candidate:
            candidates.append(candidate)

    # Source files inside a manifest-owned application (for example Laravel's
    # public/index.php or FastAPI's api/main.py) are not separate services.
    filtered_candidates: list[dict[str, Any]] = []
    for candidate in candidates:
        nested_duplicate = False
        if candidate["source_only"] and candidate["runtime"]:
            candidate_path = candidate["path"]
            for owner in candidates:
                if owner is candidate or owner["runtime"] != candidate["runtime"]:
                    continue
                owner_path = owner["path"]
                owns_path = owner_path == "." or candidate_path.startswith(owner_path + "/")
                if owns_path and owner_path != candidate_path:
                    nested_duplicate = True
                    break
        if not nested_duplicate:
            filtered_candidates.append(candidate)
    candidates = filtered_candidates

    # Ignore a root workspace-only package when concrete child applications exist.
    if len(candidates) > 1:
        candidates = [
            candidate
            for candidate in candidates
            if not (candidate["path"] == "." and candidate["workspace_manifest"] and candidate["runtime"] == "node")
        ]

    result: dict[str, Any] = {
        "project_root": str(root),
        "folder_state": "populated" if folder_entries else "empty",
        "folder_entries": folder_entries,
        "status": "needs_input",
        "confidence": "low",
        "selection": None,
        "candidates": candidates,
        "questions": [],
    }

    if not candidates:
        if result["folder_state"] == "empty":
            result["questions"] = [
                "Klasör boş; proje adı, runtime/framework, topoloji, kaynak dizinleri ve gerekli komut/port bilgileri nedir?"
            ]
        else:
            result["questions"] = [
                "Klasörde içerik var ancak runtime/topoloji güvenle belirlenemedi; mevcut kod incelendikten sonra hangi deploy sınırları hâlâ belirsiz?"
            ]
        return result

    if any(candidate["conflict"] for candidate in candidates):
        result["questions"] = ["Aynı servis dizininde birden fazla backend runtime bulundu; hangisi deploy edilecek?"]
        return result

    backend = [candidate for candidate in candidates if candidate["role"] == "backend"]
    frontend = [candidate for candidate in candidates if candidate["role"] == "frontend"]
    mobile = [candidate for candidate in candidates if candidate["role"] == "mobile"]
    app = [candidate for candidate in candidates if candidate["role"] == "app"]
    unknown = [candidate for candidate in candidates if candidate["role"] == "unknown"]

    if len(candidates) == 1:
        candidate = candidates[0]
        if candidate["role"] == "mobile":
            result["questions"] = ["Mobil uygulamanın backend'i var mı; yoksa yalnız local Metro container'ı mı oluşturulsun?"]
            return result
        result.update(
            status="detected",
            confidence="high",
            selection={
                "topology": "single",
                "runtime": candidate["runtime"],
                "source_path": candidate["path"],
                "framework": candidate["framework"],
            },
        )
        return result

    if len(backend) == 1 and len(frontend) == 1 and not mobile and not app and not unknown:
        result.update(
            status="detected",
            confidence="high",
            selection={
                "topology": "split-web",
                "runtime": backend[0]["runtime"],
                "backend_path": backend[0]["path"],
                "backend_framework": backend[0]["framework"],
                "frontend_path": frontend[0]["path"],
                "frontend_framework": frontend[0]["framework"],
            },
        )
        return result

    if len(backend) == 1 and len(mobile) == 1 and not frontend and not app and not unknown:
        result.update(
            status="detected",
            confidence="high",
            selection={
                "topology": "mobile-backend",
                "runtime": backend[0]["runtime"],
                "backend_path": backend[0]["path"],
                "backend_framework": backend[0]["framework"],
                "mobile_path": mobile[0]["path"],
                "mobile_framework": mobile[0]["framework"],
            },
        )
        return result

    roles = ", ".join(f"{candidate['path']}={candidate['role']}/{candidate['runtime']}" for candidate in candidates)
    result["questions"] = [f"Birden fazla olası servis bulundu ({roles}); backend/frontend/mobile sınırları nedir?"]
    return result


def _text_result(result: dict[str, Any]) -> str:
    lines = [
        f"folder_state={result['folder_state']}",
        f"status={result['status']}",
        f"confidence={result['confidence']}",
    ]
    for entry in result["folder_entries"]:
        lines.append(f"folder_entry={entry}")
    if result["selection"]:
        for key, value in result["selection"].items():
            lines.append(f"{key}={value}")
    for candidate in result["candidates"]:
        lines.append(f"candidate={candidate['path']} role={candidate['role']} runtime={candidate['runtime']}")
    for question in result["questions"]:
        lines.append(f"question={question}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--max-depth", type=int, default=4)
    parser.add_argument("--format", choices=("json", "text"), default="json")
    args = parser.parse_args()

    try:
        result = detect_project(args.project_root, max_depth=args.max_depth)
    except ValueError as exc:
        parser.error(str(exc))
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(_text_result(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
