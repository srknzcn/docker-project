#!/usr/bin/env python3
"""Render the guarded docker-project structure for a detected or explicit profile."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import stat
import sys
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from textwrap import dedent
from typing import Any

from detect_project import detect_project


SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
TEMPLATE_DIR = SKILL_DIR / "assets" / "templates"
VALID_RUNTIME = {"node", "php", "python"}
VALID_TOPOLOGY = {"single", "split-web", "mobile-backend"}
MANAGED_ENV_FILES = {".env.dev", ".env.prod"}
NAMESPACE_COMPONENT = r"[a-z0-9]+(?:[._-][a-z0-9]+)*"
DOCKER_NAMESPACE_RE = re.compile(
    rf"(?:{NAMESPACE_COMPONENT}(?::[0-9]{{1,5}})?/)?{NAMESPACE_COMPONENT}(?:/{NAMESPACE_COMPONENT})*"
)


class RenderError(RuntimeError):
    pass


@dataclass(frozen=True)
class Service:
    name: str
    role: str
    runtime: str
    source_path: str
    framework: str | None
    docker_dir: str
    etc_dir: str
    env_prefix: str
    host_port: int
    internal_port: int
    health_path: str
    prod_enabled: bool = True
    node_build: bool = False

    @property
    def workdir(self) -> str:
        return "/var/www" if self.runtime == "php" else "/app"


def _template(name: str) -> str:
    return (TEMPLATE_DIR / name).read_text(encoding="utf-8")


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not normalized or len(normalized) > 63:
        raise RenderError("Project name must normalize to 1-63 lowercase letters, digits, or hyphens")
    return normalized


def _docker_namespace(value: str) -> str:
    namespace = value.strip()
    if not namespace or not DOCKER_NAMESPACE_RE.fullmatch(namespace):
        raise RenderError(
            "Docker namespace must be explicitly supplied in lowercase, for example example-org or ghcr.io/example-org"
        )
    first_component = namespace.split("/", 1)[0]
    if ":" in first_component:
        port = int(first_component.rsplit(":", 1)[1])
        if not 1 <= port <= 65535:
            raise RenderError("Docker namespace registry port must be between 1 and 65535")
    return namespace


def _safe_relative(value: str, label: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise RenderError(f"{label} must stay inside the project root: {value}")
    normalized = path.as_posix()
    return "." if normalized in {"", "."} else normalized.rstrip("/")


def _safe_source(value: str, label: str) -> str:
    source = _safe_relative(value, label)
    if source != "www" and not source.startswith("www/"):
        raise RenderError(
            f"{label} must be www or a path below www; normalize the project source before rendering"
        )
    return source


def _version_tuple(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.split("."))
    except ValueError as exc:
        raise RenderError(f"Invalid PHP version: {value}") from exc


def _selected_candidate(detection: dict[str, Any], path: str) -> dict[str, Any] | None:
    return next((candidate for candidate in detection["candidates"] if candidate["path"] == path), None)


def _uses_auxiliary_node_build(root: Path, source_path: str, runtime: str) -> bool:
    return runtime != "node" and (root / source_path / "package.json").is_file()


def _resolve_selection(args: argparse.Namespace, root: Path) -> tuple[str, str, dict[str, Any], dict[str, Any]]:
    detection = detect_project(root)
    detected = detection.get("selection") or {}
    topology = detected.get("topology") if args.topology == "auto" else args.topology
    runtime = detected.get("runtime") if args.runtime == "auto" else args.runtime

    if topology not in VALID_TOPOLOGY:
        questions = " ".join(detection.get("questions") or [])
        raise RenderError(f"Topology cannot be selected safely. Ask the user. {questions}".strip())
    if runtime not in VALID_RUNTIME:
        questions = " ".join(detection.get("questions") or [])
        raise RenderError(f"Runtime cannot be selected safely. Ask the user. {questions}".strip())
    return topology, runtime, detected, detection


def _build_services(
    args: argparse.Namespace,
    root: Path,
    topology: str,
    runtime: str,
    detected: dict[str, Any],
    detection: dict[str, Any],
) -> list[Service]:
    if _version_tuple(args.php_version) < (8, 4):
        raise RenderError("PHP 8.4 is the minimum supported version")

    if topology == "single":
        source = _safe_source(args.source_path or detected.get("source_path") or "www", "source path")
        candidate = _selected_candidate(detection, source)
        framework = args.framework or detected.get("framework") or (candidate or {}).get("framework")
        internal = args.internal_port or {"node": 3000, "php": 9000, "python": 8000}[runtime]
        return [
            Service(
                name="app",
                role="app",
                runtime=runtime,
                source_path=source,
                framework=framework,
                docker_dir="docker",
                etc_dir="etc",
                env_prefix="APP",
                host_port=args.host_port or 8080,
                internal_port=internal,
                health_path=args.health_path or "/",
                node_build=_uses_auxiliary_node_build(root, source, runtime),
            )
        ]

    backend_path = _safe_source(
        args.backend_path or detected.get("backend_path") or "www/backend", "backend path"
    )
    backend_candidate = _selected_candidate(detection, backend_path)
    backend_framework = (
        args.backend_framework
        or args.framework
        or detected.get("backend_framework")
        or (backend_candidate or {}).get("framework")
    )
    backend = Service(
        name="backend",
        role="backend",
        runtime=runtime,
        source_path=backend_path,
        framework=backend_framework,
        docker_dir="docker/backend",
        etc_dir="etc",
        env_prefix="BACKEND",
        host_port=args.backend_port or 8080,
        internal_port=args.internal_port or {"node": 3000, "php": 9000, "python": 8000}[runtime],
        health_path=args.health_path or "/",
        node_build=_uses_auxiliary_node_build(root, backend_path, runtime),
    )

    if topology == "split-web":
        frontend_path = _safe_source(
            args.frontend_path or detected.get("frontend_path") or "www/frontend", "frontend path"
        )
        return [
            backend,
            Service(
                name="frontend",
                role="frontend",
                runtime="node",
                source_path=frontend_path,
                framework=args.frontend_framework or detected.get("frontend_framework") or "web",
                docker_dir="docker/frontend",
                etc_dir="etc/frontend",
                env_prefix="FRONTEND",
                host_port=args.frontend_port or 3001,
                internal_port=5173,
                health_path="/",
            ),
        ]

    mobile_path = _safe_source(
        args.mobile_path or detected.get("mobile_path") or "www/mobile", "mobile path"
    )
    return [
        backend,
        Service(
            name="mobile",
            role="mobile",
            runtime="node",
            source_path=mobile_path,
            framework=args.mobile_framework or detected.get("mobile_framework") or "react-native",
            docker_dir="docker/mobile",
            etc_dir="etc/mobile",
            env_prefix="MOBILE",
            host_port=args.mobile_port or 8081,
            internal_port=8081,
            health_path="/status",
            prod_enabled=False,
        ),
    ]


def _validate_source_manifests(root: Path, services: list[Service]) -> None:
    for service in services:
        source = root / service.source_path
        if not source.is_dir():
            raise RenderError(f"Source directory does not exist: {service.source_path}")
        if service.runtime == "node":
            valid = (source / "package.json").is_file()
            expected = "package.json"
        elif service.runtime == "php":
            valid = (source / "composer.json").is_file()
            expected = "composer.json"
        else:
            valid = (source / "pyproject.toml").is_file() or any(source.glob("requirements*.txt"))
            expected = "pyproject.toml or requirements*.txt"
        if not valid:
            raise RenderError(
                f"{service.source_path} is missing {expected}; bootstrap or prepare the application before rendering"
            )


# Dependency manifests that show a PostgreSQL driver or datasource.
POSTGRESQL_MARKERS = {
    "pyproject.toml": r"\b(psycopg|psycopg2|asyncpg|psycopg-binary|psycopg2-binary)\b",
    "package.json": r'"(pg|pg-promise|postgres|@prisma/adapter-pg)"\s*:',
    "prisma/schema.prisma": r'provider\s*=\s*"postgresql"',
    ".env.example": r"(?m)^DB_CONNECTION=pgsql\s*$|postgres(ql)?(\+\w+)?://",
}


def _uses_postgresql(root: Path, services: list[Service]) -> bool:
    for service in services:
        source = root / service.source_path
        candidates = [(source / name, pattern) for name, pattern in POSTGRESQL_MARKERS.items()]
        python_pattern = POSTGRESQL_MARKERS["pyproject.toml"]
        for folder in (source, source / "requirements"):
            candidates.extend((path, python_pattern) for path in sorted(folder.glob("*.txt")))
        for path, pattern in candidates:
            if path.is_file() and re.search(pattern, path.read_text(encoding="utf-8", errors="ignore")):
                return True
    return False


def _nginx_proxy(service: Service) -> str:
    return dedent(
        f"""\
        server {{
            listen 80 default_server;
            server_name _;

            add_header X-Frame-Options "SAMEORIGIN";
            add_header X-Content-Type-Options "nosniff";

            location / {{
                proxy_pass http://127.0.0.1:{service.internal_port};
                proxy_http_version 1.1;
                proxy_set_header Host $http_host;
                proxy_set_header X-Real-IP $remote_addr;
                proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
                proxy_set_header X-Forwarded-Proto $scheme;
                proxy_set_header Upgrade $http_upgrade;
                proxy_set_header Connection "upgrade";
                proxy_read_timeout 600s;
                proxy_send_timeout 600s;
            }}
        }}
        """
    )


def _nginx_php(service: Service) -> str:
    web_root = "/var/www/public" if service.framework == "laravel" else "/var/www"
    return dedent(
        f"""\
        server {{
            listen 80 default_server;
            server_name _;
            root {web_root};
            index index.php index.html;

            add_header X-Frame-Options "SAMEORIGIN";
            add_header X-Content-Type-Options "nosniff";

            location / {{
                try_files $uri $uri/ /index.php?$query_string;
            }}

            location ~ \\.php$ {{
                include fastcgi_params;
                fastcgi_pass 127.0.0.1:{service.internal_port};
                fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
                fastcgi_param HTTP_X_FORWARDED_PROTO $http_x_forwarded_proto;
                fastcgi_param HTTP_X_FORWARDED_FOR $proxy_add_x_forwarded_for;
            }}

            location ~ /\\. {{
                deny all;
            }}
        }}
        """
    )


def _supervisor(service: Service) -> str:
    program_name = "php-fpm" if service.runtime == "php" else service.role
    queue = ""
    if service.runtime == "php" and service.framework == "laravel":
        queue = dedent(
            """

            [program:queue-worker]
            command=/usr/local/bin/php /var/www/artisan queue:work --sleep=1 --tries=3 --timeout=120
            directory=/var/www
            autostart=true
            autorestart=true
            stopasgroup=true
            killasgroup=true
            stopwaitsecs=360
            stdout_logfile=/dev/stdout
            stdout_logfile_maxbytes=0
            stderr_logfile=/dev/stderr
            stderr_logfile_maxbytes=0
            """
        ).rstrip()
    return dedent(
        f"""\
        [unix_http_server]
        file=/var/run/supervisor.sock
        chmod=0700

        [supervisord]
        nodaemon=true
        user=root
        loglevel=info

        [rpcinterface:supervisor]
        supervisor.rpcinterface_factory=supervisor.rpcinterface:make_main_rpcinterface

        [supervisorctl]
        serverurl=unix:///var/run/supervisor.sock

        [program:{program_name}]
        command=/usr/local/bin/start-app
        directory={service.workdir}
        autostart=true
        autorestart=true
        startretries=10
        stopasgroup=true
        killasgroup=true
        stdout_logfile=/dev/stdout
        stdout_logfile_maxbytes=0
        stderr_logfile=/dev/stderr
        stderr_logfile_maxbytes=0

        [program:nginx]
        command=/usr/sbin/nginx -g "daemon off;"
        autostart=true
        autorestart=true
        startretries=10
        stdout_logfile=/dev/stdout
        stdout_logfile_maxbytes=0
        stderr_logfile=/dev/stderr
        stderr_logfile_maxbytes=0

        [program:cron]
        command=/usr/sbin/cron -f
        autostart=true
        autorestart=true
        startretries=10
        stdout_logfile=/dev/stdout
        stdout_logfile_maxbytes=0
        stderr_logfile=/dev/stderr
        stderr_logfile_maxbytes=0
        """
    ).rstrip() + queue + "\n"


def _start_node(service: Service) -> str:
    role = service.role
    return dedent(
        f"""\
        #!/usr/bin/env bash
        set -Eeuo pipefail
        cd /app

        has_script() {{
            node -e 'const p=require("./package.json"); process.exit(p.scripts && p.scripts[process.argv[1]] ? 0 : 1)' "$1"
        }}

        sync_dev_dependencies() {{
            local fingerprint marker current
            marker="node_modules/.docker-project-lock"
            if [ -f package-lock.json ]; then
                current="$(sha256sum package.json package-lock.json | sha256sum | awk '{{print $1}}')"
                fingerprint="$(cat "$marker" 2>/dev/null || true)"
                if [ "$current" != "$fingerprint" ]; then
                    npm ci --no-audit --no-fund
                    printf '%s' "$current" > "$marker"
                fi
            else
                current="$(sha256sum package.json | sha256sum | awk '{{print $1}}')"
                fingerprint="$(cat "$marker" 2>/dev/null || true)"
                if [ "$current" != "$fingerprint" ]; then
                    npm install --no-audit --no-fund
                    printf '%s' "$current" > "$marker"
                fi
            fi
        }}

        run_custom() {{
            local command="$1"
            [ -n "$command" ] || return 1
            exec bash -lc "$command"
        }}

        export PORT="${{APP_INTERNAL_PORT:-{service.internal_port}}}"
        export HOST="${{HOST:-0.0.0.0}}"

        if [ "${{APP_ENV:-}}" = "dev" ]; then
            sync_dev_dependencies
            run_custom "${{APP_DEV_COMMAND:-}}" || true
            if [ "{role}" = "mobile" ]; then
                if has_script start; then
                    exec npm start -- --port "$PORT"
                fi
                if has_script dev; then
                    exec npm run dev -- --port "$PORT"
                fi
            else
                if has_script dev; then
                    exec npm run dev
                fi
                if has_script start; then
                    exec npm start
                fi
            fi
            if [ -f server.js ]; then
                exec node server.js
            fi
            if [ -f dist/index.js ]; then
                exec node dist/index.js
            fi
            echo "No development command could be inferred. Set {service.env_prefix}_DEV_COMMAND in .env.dev." >&2
            exit 1
        fi

        run_custom "${{APP_PROD_COMMAND:-}}" || true
        if has_script start; then
            exec npm start
        fi
        if [ "{role}" = "frontend" ] && has_script preview; then
            exec npm run preview -- --host 0.0.0.0 --port "${{APP_INTERNAL_PORT:-5173}}"
        fi
        if [ -f dist/index.js ]; then
            exec node dist/index.js
        fi
        if [ -f server.js ]; then
            exec node server.js
        fi

        echo "No production command could be inferred. Set {service.env_prefix}_PROD_COMMAND in .env.prod." >&2
        exit 1
        """
    )


def _start_python(service: Service) -> str:
    return dedent(
        f"""\
        #!/usr/bin/env bash
        set -Eeuo pipefail
        cd /app

        run_custom() {{
            local command="$1"
            [ -n "$command" ] || return 1
            exec bash -lc "$command"
        }}

        port="${{APP_INTERNAL_PORT:-{service.internal_port}}}"
        if [ "${{APP_ENV:-}}" = "dev" ]; then
            run_custom "${{APP_DEV_COMMAND:-}}" || true
        else
            run_custom "${{APP_PROD_COMMAND:-}}" || true
        fi

        if [ -f manage.py ]; then
            if [ "${{APP_ENV:-}}" = "dev" ]; then
                exec python manage.py runserver "0.0.0.0:$port"
            fi
            echo "Django production command is ambiguous. Set {service.env_prefix}_PROD_COMMAND in .env.prod." >&2
            exit 1
        fi
        if [ -f main.py ]; then
            exec python -m uvicorn main:app --host 0.0.0.0 --port "$port"
        fi
        if [ -f app.py ]; then
            exec python -m uvicorn app:app --host 0.0.0.0 --port "$port"
        fi
        if [ -f api/main.py ]; then
            exec python -m uvicorn api.main:app --host 0.0.0.0 --port "$port"
        fi

        echo "No Python entrypoint could be inferred. Set {service.env_prefix}_DEV_COMMAND and {service.env_prefix}_PROD_COMMAND." >&2
        exit 1
        """
    )


def _start_php(service: Service) -> str:
    return dedent(
        """\
        #!/usr/bin/env bash
        set -Eeuo pipefail
        cd /var/www

        if [ "${APP_ENV:-}" = "dev" ] && [ -f composer.json ]; then
            marker="vendor/.docker-project-lock"
            if [ -f composer.lock ]; then
                current="$(sha256sum composer.json composer.lock | sha256sum | awk '{print $1}')"
            else
                current="$(sha256sum composer.json | sha256sum | awk '{print $1}')"
            fi
            previous="$(cat "$marker" 2>/dev/null || true)"
            if [ "$current" != "$previous" ]; then
                composer install --no-interaction --prefer-dist --no-progress
                mkdir -p vendor
                printf '%s' "$current" > "$marker"
            fi
        fi

        exec php-fpm -F
        """
    )


def _dockerfile_node(service: Service) -> str:
    source = service.source_path
    source_copy = json.dumps((source.rstrip("/") or ".") + "/")
    docker_dir = service.docker_dir
    etc_dir = service.etc_dir
    return dedent(
        f"""\
        # syntax=docker/dockerfile:1
        FROM node:22-bookworm-slim

        ARG APP_ENV=dev
        ARG HEALTH_PATH={service.health_path}
        ENV APP_ENV=$APP_ENV \\
            HEALTH_PATH=$HEALTH_PATH \\
            DEBIAN_FRONTEND=noninteractive \\
            TZ=Europe/Istanbul

        RUN set -eux; \\
            apt-get update; \\
            apt-get install -y --no-install-recommends ca-certificates cron curl nginx supervisor tzdata; \\
            rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default; \\
            ln -sf /usr/share/zoneinfo/Europe/Istanbul /etc/localtime

        WORKDIR /app
        COPY [{source_copy}, "/app/"]
        RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; \\
            elif [ -f package.json ]; then npm install --no-audit --no-fund; \\
            else echo 'package.json is required' >&2; exit 1; fi; \\
            if [ "$APP_ENV" = "prod" ]; then npm run build --if-present; fi

        COPY {docker_dir}/start-app.sh /usr/local/bin/start-app
        COPY {docker_dir}/supervisord.conf /etc/supervisor/conf.d/project.conf
        COPY {etc_dir}/nginx/nginx.conf /etc/nginx/nginx.conf
        COPY {etc_dir}/nginx/sites-enabled/default.conf /etc/nginx/sites-enabled/default.conf
        COPY {etc_dir}/crontab /etc/cron.d/project
        RUN chmod +x /usr/local/bin/start-app; chmod 0644 /etc/cron.d/project

        EXPOSE 80
        HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \\
            CMD curl -fsS "http://127.0.0.1${{HEALTH_PATH:-/}}" || exit 1
        CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/conf.d/project.conf"]
        """
    )


def _auxiliary_node_stage(service: Service) -> str:
    if not service.node_build:
        return ""
    source_copy = json.dumps((service.source_path.rstrip("/") or ".") + "/")
    return dedent(
        f"""\
        FROM node:22-bookworm-slim AS frontend-assets
        ARG APP_ENV=dev
        WORKDIR /assets
        COPY [{source_copy}, "/assets/"]
        RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; \\
            else npm install --no-audit --no-fund; fi; \\
            if [ "$APP_ENV" = "prod" ]; then npm run build --if-present; fi; \\
            rm -rf node_modules
        """
    )


def _dockerfile_python(service: Service) -> str:
    source_copy = json.dumps((service.source_path.rstrip("/") or ".") + "/")
    source_instruction = (
        "COPY --from=frontend-assets /assets/ /app/"
        if service.node_build
        else f'COPY [{source_copy}, "/app/"]'
    )
    body = dedent(
        f"""\
        FROM python:3.12-slim

        ARG APP_ENV=dev
        ARG HEALTH_PATH={service.health_path}
        ENV APP_ENV=$APP_ENV \\
            HEALTH_PATH=$HEALTH_PATH \\
            DEBIAN_FRONTEND=noninteractive \\
            TZ=Europe/Istanbul \\
            VIRTUAL_ENV=/opt/venv \\
            UV_PROJECT_ENVIRONMENT=/opt/venv \\
            PATH=/opt/venv/bin:$PATH \\
            PYTHONPATH=/app

        RUN set -eux; \\
            apt-get update; \\
            apt-get install -y --no-install-recommends ca-certificates cron curl nginx supervisor tzdata; \\
            rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default; \\
            pip install --no-cache-dir 'uv==0.8.4'; \\
            python -m venv /opt/venv; \\
            ln -sf /usr/share/zoneinfo/Europe/Istanbul /etc/localtime

        WORKDIR /app
        {source_instruction}
        RUN if [ -f pyproject.toml ] && [ -f uv.lock ]; then \\
                if [ "$APP_ENV" = "prod" ]; then uv sync --frozen --no-dev --no-install-project; else uv sync --frozen --no-install-project; fi; \\
            elif [ -f pyproject.toml ]; then uv sync --no-install-project; \\
            elif [ -f "requirements.$APP_ENV.txt" ]; then pip install --no-cache-dir -r "requirements.$APP_ENV.txt"; \\
            elif [ -f "requirements-$APP_ENV.txt" ]; then pip install --no-cache-dir -r "requirements-$APP_ENV.txt"; \\
            elif [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt; \\
            else echo 'pyproject.toml, uv.lock, or requirements*.txt is required' >&2; exit 1; fi

        COPY {service.docker_dir}/start-app.sh /usr/local/bin/start-app
        COPY {service.docker_dir}/supervisord.conf /etc/supervisor/conf.d/project.conf
        COPY {service.etc_dir}/nginx/nginx.conf /etc/nginx/nginx.conf
        COPY {service.etc_dir}/nginx/sites-enabled/default.conf /etc/nginx/sites-enabled/default.conf
        COPY {service.etc_dir}/crontab /etc/cron.d/project
        RUN chmod +x /usr/local/bin/start-app; chmod 0644 /etc/cron.d/project

        EXPOSE 80
        HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \\
            CMD curl -fsS "http://127.0.0.1${{HEALTH_PATH:-/}}" || exit 1
        CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/conf.d/project.conf"]
        """
    )
    return "# syntax=docker/dockerfile:1\n" + _auxiliary_node_stage(service) + body


def _dockerfile_php(service: Service, php_version: str) -> str:
    prod_composer = "--no-dev --optimize-autoloader"
    source_copy = json.dumps((service.source_path.rstrip("/") or ".") + "/")
    source_instruction = (
        "COPY --from=frontend-assets /assets/ /var/www/"
        if service.node_build
        else f'COPY [{source_copy}, "/var/www/"]'
    )
    body = dedent(
        f"""\
        FROM php:{php_version}-fpm-bookworm

        ARG APP_ENV=dev
        ARG HEALTH_PATH={service.health_path}
        ENV APP_ENV=$APP_ENV \\
            HEALTH_PATH=$HEALTH_PATH \\
            DEBIAN_FRONTEND=noninteractive \\
            TZ=Europe/Istanbul

        RUN set -eux; \\
            apt-get update; \\
            apt-get install -y --no-install-recommends ca-certificates cron curl git libcurl4-openssl-dev libicu-dev libonig-dev libpq-dev libxml2-dev libzip-dev nginx supervisor tzdata unzip; \\
            docker-php-ext-install -j"$(nproc)" bcmath curl intl mbstring pcntl pdo_mysql pdo_pgsql opcache zip; \\
            rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default; \\
            ln -sf /usr/share/zoneinfo/Europe/Istanbul /etc/localtime; \\
            printf '%s\\n' '[www]' 'listen = 127.0.0.1:{service.internal_port}' 'clear_env = no' > /usr/local/etc/php-fpm.d/zz-docker-project.conf

        COPY --from=composer:2 /usr/bin/composer /usr/local/bin/composer
        WORKDIR /var/www
        {source_instruction}
        RUN if [ -f composer.json ]; then \\
                if [ "$APP_ENV" = "prod" ]; then composer install --no-interaction --prefer-dist --no-progress {prod_composer}; \\
                else composer install --no-interaction --prefer-dist --no-progress; fi; \\
            else echo 'composer.json is required' >&2; exit 1; fi

        COPY {service.docker_dir}/start-app.sh /usr/local/bin/start-app
        COPY {service.docker_dir}/supervisord.conf /etc/supervisor/conf.d/project.conf
        COPY {service.etc_dir}/nginx/nginx.conf /etc/nginx/nginx.conf
        COPY {service.etc_dir}/nginx/sites-enabled/default.conf /etc/nginx/sites-enabled/default.conf
        COPY {service.etc_dir}/crontab /etc/cron.d/project
        RUN chmod +x /usr/local/bin/start-app; chmod 0644 /etc/cron.d/project

        EXPOSE 80
        HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \\
            CMD curl -fsS "http://127.0.0.1${{HEALTH_PATH:-/}}" || exit 1
        CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/conf.d/project.conf"]
        """
    )
    return "# syntax=docker/dockerfile:1\n" + _auxiliary_node_stage(service) + body


def _cron(service: Service) -> str:
    base = _template("crontab").rstrip() + "\n"
    if service.runtime == "php" and service.framework == "laravel":
        return base + "* * * * * www-data cd /var/www && php artisan schedule:run >> /dev/stdout 2>> /dev/stderr\n"
    return base


def _case_function(name: str, services: list[Service], getter: Any) -> str:
    lines = [f"{name}() {{", '    case "$1" in']
    for service in services:
        lines.append(f"        {service.name}) printf '%s\\n' {shlex.quote(str(getter(service)))} ;;")
    lines.extend(["        *) return 1 ;;", "    esac", "}"])
    return "\n".join(lines)


def _build_script(project_name: str, topology: str, services: list[Service]) -> str:
    functions = "\n\n".join(
        [
            _case_function("service_runtime", services, lambda item: item.runtime),
            _case_function("service_role", services, lambda item: item.role),
            _case_function("service_source", services, lambda item: item.source_path),
            _case_function("service_docker_dir", services, lambda item: item.docker_dir),
            _case_function("service_etc_dir", services, lambda item: item.etc_dir),
            _case_function("service_env_prefix", services, lambda item: item.env_prefix),
            _case_function("service_default_host_port", services, lambda item: item.host_port),
            _case_function("service_default_internal_port", services, lambda item: item.internal_port),
            _case_function("service_default_health_path", services, lambda item: item.health_path),
            _case_function("service_workdir", services, lambda item: item.workdir),
            _case_function("service_prod_enabled", services, lambda item: "1" if item.prod_enabled else "0"),
        ]
    )
    functions_block = functions.replace("\n", "\n        ")
    service_names = " ".join(service.name for service in services)
    multi = "1" if len(services) > 1 else "0"
    return dedent(
        f"""\
        #!/usr/bin/env bash
        set -Eeuo pipefail
        shopt -s extglob

        SCRIPT_DIR="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
        PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
        DEFAULT_PROJECT_NAME={shlex.quote(project_name)}
        PROJECT_TOPOLOGY={shlex.quote(topology)}
        SERVICES=({service_names})
        MULTI_SERVICE={multi}

        if [ "${{APP_ENV:-}}" != "dev" ] && [ "${{APP_ENV:-}}" != "prod" ]; then
            echo "APP_ENV must be dev or prod. Use build.dev.sh or build.prod.sh." >&2
            exit 1
        fi

        FORCE_FRESH=0
        SKIP_HEALTH=0
        for arg in "$@"; do
            case "$arg" in
                --force-fresh) FORCE_FRESH=1 ;;
                --skip-health) SKIP_HEALTH=1 ;;
                *) echo "Unknown option: $arg" >&2; exit 1 ;;
            esac
        done

        ENV_FILE="$PROJECT_ROOT/.env.$APP_ENV"
        [ -f "$ENV_FILE" ] || {{ echo "Missing $ENV_FILE" >&2; exit 1; }}
        RUNTIME_ENV="$(mktemp "${{TMPDIR:-/tmp}}/docker-project-env.XXXXXX")"
        trap 'rm -f "$RUNTIME_ENV"' EXIT

        trim() {{
            local value="$1"
            value="${{value##+([[:space:]])}}"
            value="${{value%%+([[:space:]])}}"
            printf '%s' "$value"
        }}

        filter_non_empty_env() {{
            local raw key value line_number=0
            : > "$RUNTIME_ENV"
            while IFS= read -r raw || [ -n "$raw" ]; do
                line_number=$((line_number + 1))
                raw="${{raw%$'\\r'}}"
                [ -n "$(trim "$raw")" ] || continue
                [[ "$(trim "$raw")" == \#* ]] && continue
                [[ "$raw" == *=* ]] || {{ echo "$ENV_FILE:$line_number must be KEY=value" >&2; exit 1; }}
                key="$(trim "${{raw%%=*}}")"
                value="${{raw#*=}}"
                [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || {{ echo "$ENV_FILE:$line_number invalid key" >&2; exit 1; }}
                [ -n "$value" ] || continue
                printf '%s=%s\\n' "$key" "$value" >> "$RUNTIME_ENV"
            done < "$ENV_FILE"
        }}

        env_value() {{
            local key="$1" fallback="$2" value
            value="$(awk -v target="$key" 'index($0, target "=") == 1 {{sub(/^[^=]*=/, ""); print; exit}}' "$RUNTIME_ENV")"
            printf '%s' "${{value:-$fallback}}"
        }}

        {functions_block}

        validate_port() {{
            local port="$1"
            [[ "$port" =~ ^[0-9]+$ ]] && [ "$port" -ge 1 ] && [ "$port" -le 65535 ] || {{
                echo "Invalid port: $port" >&2
                exit 1
            }}
        }}

        validate_service_ports() {{
            local service host internal used=" "
            for service in "${{ACTIVE_SERVICES[@]}}"; do
                host="$(host_port_for "$service")"
                internal="$(internal_port_for "$service")"
                validate_port "$host"
                validate_port "$internal"
                case "$used" in
                    *" $host "*) echo "Duplicate host port: $host" >&2; exit 1 ;;
                esac
                used="$used$host "
            done
        }}

        project_name_for_runtime() {{
            local value
            value="$(env_value PROJECT_NAME "$DEFAULT_PROJECT_NAME")"
            [[ "$value" =~ ^[a-z0-9][a-z0-9-]{{0,62}}$ ]] || {{ echo "Invalid PROJECT_NAME: $value" >&2; exit 1; }}
            printf '%s' "$value"
        }}

        namespace_for_runtime() {{
            local value
            value="$(env_value DOCKER_NAMESPACE "")"
            [[ "$value" =~ ^[a-z0-9]+([._-][a-z0-9]+)*(:[0-9]{{1,5}})?(/[a-z0-9]+([._-][a-z0-9]+)*)*$ ]] || {{
                echo "DOCKER_NAMESPACE is required and must be a valid lowercase image namespace" >&2
                exit 1
            }}
            printf '%s' "$value"
        }}

        host_port_for() {{
            local service="$1" prefix key
            prefix="$(service_env_prefix "$service")"
            key="${{prefix}}_HOST_PORT"
            env_value "$key" "$(service_default_host_port "$service")"
        }}

        internal_port_for() {{
            local service="$1" prefix key
            prefix="$(service_env_prefix "$service")"
            key="${{prefix}}_INTERNAL_PORT"
            env_value "$key" "$(service_default_internal_port "$service")"
        }}

        health_path_for() {{
            local service="$1" prefix key value
            prefix="$(service_env_prefix "$service")"
            key="${{prefix}}_HEALTH_PATH"
            value="$(env_value "$key" "$(service_default_health_path "$service")")"
            [[ "$value" == /* ]] || {{ echo "$key must start with /" >&2; exit 1; }}
            printf '%s' "$value"
        }}

        container_name_for() {{
            local service="$1" project_name="$2"
            if [ "$MULTI_SERVICE" -eq 1 ]; then printf '%s-%s' "$project_name" "$service"; else printf '%s' "$project_name"; fi
        }}

        image_name_for() {{
            local service="$1" project_name="$2" namespace suffix
            namespace="$(namespace_for_runtime)"
            if [ "$MULTI_SERVICE" -eq 1 ]; then suffix="-$service"; else suffix=""; fi
            printf '%s/%s%s:%s' "$namespace" "$project_name" "$suffix" "$APP_ENV"
        }}

        active_services() {{
            local service
            for service in "${{SERVICES[@]}}"; do
                if [ "$APP_ENV" = "prod" ] && [ "$(service_prod_enabled "$service")" != "1" ]; then
                    echo "Skipping $service in prod: native mobile is not a long-lived production container." >&2
                    continue
                fi
                printf '%s\\n' "$service"
            done
        }}

        ensure_source_exists() {{
            local service="$1" source
            source="$(service_source "$service")"
            [ -d "$PROJECT_ROOT/$source" ] || {{ echo "Missing source directory: $source" >&2; exit 1; }}
        }}

        ensure_port_available() {{
            local container="$1" port="$2"
            validate_port "$port"
            if docker container inspect "$container" >/dev/null 2>&1; then return 0; fi
            if command -v lsof >/dev/null 2>&1 && lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
                echo "Port $port is used by another process; refusing to replace $container." >&2
                exit 1
            fi
        }}

        build_image() {{
            local service="$1" project_name="$2" image docker_dir health_path
            image="$(image_name_for "$service" "$project_name")"
            docker_dir="$(service_docker_dir "$service")"
            health_path="$(health_path_for "$service")"
            if [ "$FORCE_FRESH" -eq 1 ]; then
                set -- --no-cache --pull
            else
                set --
            fi
            docker build "$@" \\
                --build-arg APP_ENV="$APP_ENV" \\
                --build-arg HEALTH_PATH="$health_path" \\
                -f "$PROJECT_ROOT/$docker_dir/Dockerfile" \\
                -t "$image" \\
                "$PROJECT_ROOT"
        }}

        add_application_env_mounts() {{
            local source_abs="$1" workdir="$2" candidate
            for candidate in .env .env.dev .env.prod .env.development .env.production .dev.env .prod.env; do
                if [ "$source_abs" = "$PROJECT_ROOT" ] && {{ [ "$candidate" = ".env.dev" ] || [ "$candidate" = ".env.prod" ]; }}; then
                    continue
                fi
                if [ -f "$source_abs/$candidate" ]; then
                    APP_ENV_MOUNTS+=(--mount "type=bind,src=$source_abs/$candidate,dst=$workdir/$candidate,readonly")
                fi
            done
        }}

        wait_for_health() {{
            local container="$1" port="$2" path="$3" attempt health_status
            [ "$SKIP_HEALTH" -eq 0 ] || return 0
            for attempt in $(seq 1 30); do
                health_status="$(docker inspect --format '{{{{if .State.Health}}}}{{{{.State.Health.Status}}}}{{{{else}}}}none{{{{end}}}}' "$container" 2>/dev/null || printf 'unknown')"
                if [ "$health_status" = "healthy" ] && curl -fsS --max-time 2 "http://127.0.0.1:$port$path" >/dev/null; then
                    return 0
                fi
                sleep 2
            done
            echo "Health check failed for $container: http://127.0.0.1:$port$path" >&2
            docker logs --tail 100 "$container" >&2 || true
            return 1
        }}

        restore_previous() {{
            local container="$1" backup="$2"
            docker rm -f "$container" >/dev/null 2>&1 || true
            if [ -n "$backup" ] && docker container inspect "$backup" >/dev/null 2>&1; then
                docker rename "$backup" "$container"
                docker start "$container" >/dev/null
                echo "Restored previous container: $container" >&2
            fi
        }}

        replace_container() {{
            local service="$1" project_name="$2" container image port internal health source source_abs runtime workdir etc_dir prefix
            local backup=""
            container="$(container_name_for "$service" "$project_name")"
            image="$(image_name_for "$service" "$project_name")"
            port="$(host_port_for "$service")"
            internal="$(internal_port_for "$service")"
            health="$(health_path_for "$service")"
            source="$(service_source "$service")"
            source_abs="$(cd "$PROJECT_ROOT/$source" && pwd)"
            runtime="$(service_runtime "$service")"
            workdir="$(service_workdir "$service")"
            etc_dir="$(service_etc_dir "$service")"
            prefix="$(service_env_prefix "$service")"

            ensure_port_available "$container" "$port"
            local run_args=(docker run -d --name "$container" --restart unless-stopped -p "$port:80")
            [ "$MULTI_SERVICE" -eq 0 ] || run_args+=(--network "$project_name-net")
            [ ! -s "$RUNTIME_ENV" ] || run_args+=(--env-file "$RUNTIME_ENV")
            run_args+=(-e APP_ENV="$APP_ENV" -e APP_INTERNAL_PORT="$internal" -e HEALTH_PATH="$health")

            local command_value url_value
            local command_key generic_command_key
            if [ "$APP_ENV" = "dev" ]; then
                command_key="${{prefix}}_DEV_COMMAND"
                generic_command_key="APP_DEV_COMMAND"
            else
                command_key="${{prefix}}_PROD_COMMAND"
                generic_command_key="APP_PROD_COMMAND"
            fi
            command_value="$(env_value "$command_key" "")"
            [ -z "$command_value" ] || run_args+=(-e "$generic_command_key=$command_value")
            url_value="$(env_value "${{prefix}}_URL" "")"
            [ -z "$url_value" ] || run_args+=(-e APP_URL="$url_value")

            if [ "$APP_ENV" = "dev" ]; then
                run_args+=(--mount "type=bind,src=$source_abs,dst=$workdir")
                if [ "$runtime" = "node" ]; then
                    run_args+=(--mount "type=volume,src=$container-node_modules,dst=/app/node_modules")
                elif [ "$runtime" = "php" ]; then
                    run_args+=(--mount "type=volume,src=$container-vendor,dst=/var/www/vendor")
                fi
                run_args+=(
                    --mount "type=bind,src=$PROJECT_ROOT/$etc_dir/nginx/nginx.conf,dst=/etc/nginx/nginx.conf,readonly"
                    --mount "type=bind,src=$PROJECT_ROOT/$etc_dir/nginx/sites-enabled,dst=/etc/nginx/sites-enabled,readonly"
                    --mount "type=bind,src=$PROJECT_ROOT/$etc_dir/crontab,dst=/etc/cron.d/project,readonly"
                )
            else
                APP_ENV_MOUNTS=()
                add_application_env_mounts "$source_abs" "$workdir"
                if [ "${{#APP_ENV_MOUNTS[@]}}" -gt 0 ]; then
                    run_args+=("${{APP_ENV_MOUNTS[@]}}")
                fi
            fi
            run_args+=("$image")

            if docker container inspect "$container" >/dev/null 2>&1; then
                backup="$container-previous-$(date +%s)-$$"
                docker rename "$container" "$backup"
                docker stop "$backup" >/dev/null
            fi

            if ! "${{run_args[@]}}" >/dev/null; then
                restore_previous "$container" "$backup"
                return 1
            fi
            if ! wait_for_health "$container" "$port" "$health"; then
                restore_previous "$container" "$backup"
                return 1
            fi
            [ -z "$backup" ] || docker rm -f "$backup" >/dev/null
            echo "$container is healthy on http://127.0.0.1:$port$health"
        }}

        command -v docker >/dev/null 2>&1 || {{ echo "docker is required" >&2; exit 1; }}
        command -v curl >/dev/null 2>&1 || {{ echo "curl is required" >&2; exit 1; }}
        filter_non_empty_env
        PROJECT_NAME="$(project_name_for_runtime)"

        ACTIVE_SERVICES=()
        while IFS= read -r service; do ACTIVE_SERVICES+=("$service"); done < <(active_services)
        [ "${{#ACTIVE_SERVICES[@]}}" -gt 0 ] || {{ echo "No deployable service for APP_ENV=$APP_ENV" >&2; exit 1; }}
        for service in "${{ACTIVE_SERVICES[@]}}"; do ensure_source_exists "$service"; done
        validate_service_ports

        # Build every image before replacing any running container.
        for service in "${{ACTIVE_SERVICES[@]}}"; do build_image "$service" "$PROJECT_NAME"; done
        [ "$MULTI_SERVICE" -eq 0 ] || docker network create "$PROJECT_NAME-net" >/dev/null 2>&1 || true
        for service in "${{ACTIVE_SERVICES[@]}}"; do replace_container "$service" "$PROJECT_NAME"; done
        """
    )


def _env_content(
    project_name: str,
    topology: str,
    namespace: str,
    services: list[Service],
    environment: str,
    database: str,
) -> str:
    lines = [
        "# Generated by docker-project. Non-empty values override application env values.",
        "# Leave an optional value empty to let the application resolve its own env.",
        f"PROJECT_NAME={project_name}",
        f"PROJECT_TOPOLOGY={topology}",
        f"DOCKER_NAMESPACE={namespace}",
        "TZ=Europe/Istanbul",
        "",
    ]
    for service in services:
        prefix = service.env_prefix
        runtime_value = "mobile" if service.role == "mobile" else service.runtime
        lines.extend(
            [
                f"{prefix}_RUNTIME={runtime_value}",
                f"{prefix}_HOST_PORT={service.host_port}",
                f"{prefix}_INTERNAL_PORT={service.internal_port}",
                f"{prefix}_HEALTH_PATH={service.health_path}",
                f"{prefix}_URL=" + (f"http://localhost:{service.host_port}" if environment == "dev" else ""),
                f"{prefix}_DEV_COMMAND=",
                f"{prefix}_PROD_COMMAND=",
                "",
            ]
        )
    if database == "postgresql":
        lines.extend(_postgresql_env(services))
    return "\n".join(lines).rstrip() + "\n"


def _postgresql_env(services: list[Service]) -> list[str]:
    lines = [
        "# --- Database connections (docker-project: references/postgresql.md) ---",
        "# ONE PostgreSQL server is shared by ALL projects. If one project opens too many",
        "# connections, every project stops working.",
        "#",
        "# Upper limit for the WHOLE project: all web processes and all workers together,",
        "# plus 3 spare for migrations. The application must not start above it.",
        "# Do not raise it here alone: the same limit belongs on the database role",
        "# (CONNECTION LIMIT), and only the database administrator can change that one.",
        "# Ask first, then raise both.",
        "DB_CONNECTION_BUDGET=30",
        "# Most connections of all background processes together, including LISTEN.",
        "DB_WORKER_CONNECTIONS=0",
    ]
    if any(service.runtime == "php" for service in services):
        return [*lines, "# PHP-FPM has no pool: each busy child (pm.max_children, 5 by default) uses one connection."]
    return [
        *lines,
        "WEB_CONCURRENCY=1",
        "# Limits of ONE web process.",
        "# Connections kept open without traffic. 0: opened on demand, reused, closed when unused.",
        "DB_POOL_MIN_SIZE=0",
        "# Most connections of one web process. More requests than this wait for a free one.",
        "DB_POOL_MAX_SIZE=5",
        "# How long a request waits for a free connection, then it fails. Never cuts a running query.",
        "DB_POOL_WAIT_SECONDS=2",
        "# An unused connection is closed after this time.",
        "DB_POOL_MAX_IDLE_SECONDS=60",
    ]


def _manifest(
    project_name: str,
    topology: str,
    namespace: str,
    php_version: str,
    services: list[Service],
    database: str,
) -> str:
    data = {
        "schema_version": 1,
        "generator": "docker-project",
        "project_name": project_name,
        "docker_namespace": namespace,
        "topology": topology,
        "php_minimum": "8.4",
        "php_version": php_version,
        "database": database,
        "services": [asdict(service) for service in services],
    }
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _project_files(
    project_name: str,
    topology: str,
    namespace: str,
    php_version: str,
    services: list[Service],
    database: str,
) -> dict[str, tuple[str, int]]:
    files: dict[str, tuple[str, int]] = {
        "docker/build.sh": (_build_script(project_name, topology, services), 0o755),
        "docker/build.dev.sh": (
            '#!/usr/bin/env bash\nset -Eeuo pipefail\nAPP_ENV=dev exec "$(dirname "$0")/build.sh" "$@"\n',
            0o755,
        ),
        "docker/build.prod.sh": (
            '#!/usr/bin/env bash\nset -Eeuo pipefail\nAPP_ENV=prod exec "$(dirname "$0")/build.sh" "$@"\n',
            0o755,
        ),
        "docker/project.json": (_manifest(project_name, topology, namespace, php_version, services, database), 0o644),
        ".env.dev": (_env_content(project_name, topology, namespace, services, "dev", database), 0o600),
        ".env.prod": (_env_content(project_name, topology, namespace, services, "prod", database), 0o600),
        ".env.dev.example": (_env_content(project_name, topology, namespace, services, "dev", database), 0o644),
        ".env.prod.example": (_env_content(project_name, topology, namespace, services, "prod", database), 0o644),
    }
    for service in services:
        if service.runtime == "php":
            dockerfile = _dockerfile_php(service, php_version)
            start = _start_php(service)
            nginx = _nginx_php(service)
        elif service.runtime == "python":
            dockerfile = _dockerfile_python(service)
            start = _start_python(service)
            nginx = _nginx_proxy(service)
        else:
            dockerfile = _dockerfile_node(service)
            start = _start_node(service)
            nginx = _nginx_proxy(service)
        files[f"{service.docker_dir}/Dockerfile"] = (dockerfile, 0o644)
        files[f"{service.docker_dir}/start-app.sh"] = (start, 0o755)
        files[f"{service.docker_dir}/supervisord.conf"] = (_supervisor(service), 0o644)
        files[f"{service.etc_dir}/crontab"] = (_cron(service), 0o644)
        files[f"{service.etc_dir}/nginx/nginx.conf"] = (_template("nginx.conf"), 0o644)
        files[f"{service.etc_dir}/nginx/sites-enabled/default.conf"] = (nginx, 0o644)
    return files


def _merge_block(existing: str, block: str) -> str:
    required = [line for line in block.splitlines() if line and not line.startswith("#")]
    present = set(existing.splitlines())
    if all(line in present for line in required):
        return existing if existing.endswith("\n") else existing + "\n"
    prefix = existing.rstrip()
    return (prefix + "\n\n" if prefix else "") + block.rstrip() + "\n"


def _plan_writes(root: Path, files: dict[str, tuple[str, int]], overwrite: bool) -> tuple[list[str], list[str], list[str]]:
    create: list[str] = []
    replace: list[str] = []
    preserve: list[str] = []
    for relative in sorted(files):
        target = root / relative
        if not target.exists():
            create.append(relative)
        elif relative in MANAGED_ENV_FILES:
            preserve.append(relative)
        elif overwrite:
            replace.append(relative)
        else:
            preserve.append(relative)
    return create, replace, preserve


def _apply(root: Path, files: dict[str, tuple[str, int]], overwrite: bool) -> dict[str, list[str]]:
    create, replace, preserve = _plan_writes(root, files, overwrite)
    protected_conflicts = [path for path in preserve if path not in MANAGED_ENV_FILES]
    if protected_conflicts:
        joined = ", ".join(protected_conflicts)
        raise RenderError(f"Existing generated targets would be overwritten: {joined}. Re-run only with explicit --overwrite approval.")

    for relative, (content, mode) in files.items():
        target = root / relative
        if target.exists() and relative in MANAGED_ENV_FILES:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        os.chmod(target, mode)

    gitignore = root / ".gitignore"
    gitignore_existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    gitignore.write_text(_merge_block(gitignore_existing, _template("gitignore-block")), encoding="utf-8")

    dockerignore = root / ".dockerignore"
    dockerignore_existing = dockerignore.read_text(encoding="utf-8") if dockerignore.exists() else ""
    dockerignore.write_text(_merge_block(dockerignore_existing, _template("dockerignore")), encoding="utf-8")
    return {"created": create, "replaced": replace, "preserved": preserve}


def _dry_run(
    root: Path,
    project_name: str,
    namespace: str,
    topology: str,
    services: list[Service],
    files: dict[str, tuple[str, int]],
    overwrite: bool,
) -> dict[str, Any]:
    create, replace, preserve = _plan_writes(root, files, overwrite)
    return {
        "project_root": str(root),
        "project_name": project_name,
        "docker_namespace": namespace,
        "topology": topology,
        "services": [asdict(service) for service in services],
        "create": create,
        "replace": replace,
        "preserve": preserve,
        "merge": [".gitignore", ".dockerignore"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--project-name")
    parser.add_argument(
        "--namespace",
        required=True,
        help="User-confirmed Docker image namespace/owner, for example example-org or ghcr.io/example-org",
    )
    parser.add_argument("--runtime", choices=("auto", "node", "php", "python"), default="auto")
    parser.add_argument("--topology", choices=("auto", "single", "split-web", "mobile-backend"), default="auto")
    parser.add_argument("--database", choices=("auto", "none", "postgresql"), default="auto")
    parser.add_argument("--source-path")
    parser.add_argument("--backend-path")
    parser.add_argument("--frontend-path")
    parser.add_argument("--mobile-path")
    parser.add_argument("--framework")
    parser.add_argument("--backend-framework")
    parser.add_argument("--frontend-framework")
    parser.add_argument("--mobile-framework")
    parser.add_argument("--php-version", default="8.4")
    parser.add_argument("--host-port", type=int)
    parser.add_argument("--backend-port", type=int)
    parser.add_argument("--frontend-port", type=int)
    parser.add_argument("--mobile-port", type=int)
    parser.add_argument("--internal-port", type=int)
    parser.add_argument("--health-path")
    parser.add_argument("--overwrite", action="store_true")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--dry-run", action="store_true")
    action.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    root = args.project_root.resolve()
    if not root.is_dir():
        parser.error(f"Project root is not a directory: {root}")
    try:
        topology, runtime, detected, detection = _resolve_selection(args, root)
        project_name = _slug(args.project_name or root.name)
        namespace = _docker_namespace(args.namespace)
        services = _build_services(args, root, topology, runtime, detected, detection)
        _validate_source_manifests(root, services)
        for service in services:
            if service.runtime == "php" and _version_tuple(args.php_version) < (8, 4):
                raise RenderError("PHP 8.4 is the minimum supported version")
        database = args.database
        if database == "auto":
            database = "postgresql" if _uses_postgresql(root, services) else "none"
        files = _project_files(project_name, topology, namespace, args.php_version, services, database)
        if args.dry_run:
            result: dict[str, Any] = _dry_run(
                root, project_name, namespace, topology, services, files, args.overwrite
            )
        else:
            result = _apply(root, files, args.overwrite)
            result.update(
                project_root=str(root),
                project_name=project_name,
                docker_namespace=namespace,
                topology=topology,
            )
    except RenderError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
