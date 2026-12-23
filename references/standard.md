# Docker project standard

## Contents

- Local-only boundary
- Source layout contract
- Environment contract
- Build contract
- Runtime contract
- Runtime-specific rules
- PostgreSQL connections
- Security and validation

## Local-only boundary

Generate, build, start, stop, inspect, and validate only local Docker resources. `build.prod.sh` selects production configuration on the current machine; it does not authorize SSH, a remote Docker context, registry push, or deployment.

## Source layout contract

Keep application source exclusively below root `www/`:

- `single`: `www/`
- `split-web`: `www/backend` and `www/frontend`
- `mobile-backend`: `www/backend` and `www/mobile`

For an existing project, detect runtime and topology before moving anything. Move root application payload entries together into `www/` so their relative relationships remain intact. Preserve `.git`, `.gitmodules`, repository instructions and documentation, `.github`, root orchestration env files, `docker/`, and `etc/`. Reject target collisions and generic moves of submodules or nested Git repositories. After relocation, rerun detection and repair verified root-level path references such as CI working directories.

For an empty project, create the topology's `www` targets. When the user names a framework, obtain its current non-interactive scaffold command from official documentation and bootstrap through `bootstrap_framework.py`; require a runtime manifest, matching framework detection, no nested Git repository, and a non-empty target before continuing.

Do not render Docker files for an empty source target. Require `package.json` for Node, `composer.json` for PHP, and `pyproject.toml` or `requirements*.txt` for Python so the generated image has a deterministic dependency-install path.

## Environment contract

Create all four files:

```text
.env.dev
.env.prod
.env.dev.example
.env.prod.example
```

Actual files are local and Git-ignored. Example files are safe to track.

Keep root env files limited to project orchestration, basic metadata, and intentionally shared overrides. Put service-specific secrets in that service's application env files so split containers do not receive each other's credentials.

Include basic metadata and service settings:

- `PROJECT_NAME`
- `PROJECT_TOPOLOGY`
- `DOCKER_NAMESPACE`
- `TZ`
- runtime identifiers
- host/internal ports
- public URL
- health path
- optional dev/prod command overrides

`DOCKER_NAMESPACE` is mandatory, not an optional override. Obtain it explicitly from the user for every skill invocation, pass it to the renderer with `--namespace`, and write the same confirmed value to all four root env files. Never provide a default or infer it from the project, Git remote, an existing env file, or a previous invocation. If actual env files already exist, request explicit confirmation before changing their namespace value.

Treat root env files as an override layer. Before `docker run`, create a temporary env file containing only valid `KEY=value` lines whose value is non-empty. Never pass `KEY=`. This preserves application-level env fallback.

Reject startup when `DOCKER_NAMESPACE` is missing, blank, or invalid; unlike optional application overrides, it has no fallback.

Do not bake actual env files into images. In production, mount recognized application env files read-only when present:

- `.env`
- `.env.dev`
- `.env.prod`
- `.env.development`
- `.env.production`
- `.dev.env`
- `.prod.env`

## Build contract

- Require `APP_ENV=dev` or `APP_ENV=prod`; wrapper scripts set it.
- Reject unknown arguments.
- Resolve project paths from the script location, never from the caller's current directory.
- Validate project name, service paths, ports, and env syntax before Docker mutations.
- Build before replacing the old container.
- Use `--force-fresh` only for explicit no-cache/image replacement.
- Rename and stop the existing container, start the candidate, wait for health, then delete the backup.
- Restore the previous container if candidate startup or health fails.
- Use `--restart unless-stopped`.
- Never use an unresolved glob or broad deletion target.

Dev mode:

- Bind-mount source.
- Use hot reload when the application supplies it.
- Keep `node_modules` or PHP `vendor` in named volumes.
- Keep Python virtual environments at `/opt/venv`, outside `/app`.

Prod mode:

- Copy source and dependencies into the image.
- Do not bind-mount source.
- Use production application commands.
- Mount only recognized application env files and other explicitly required runtime data.

## Runtime contract

Every generated container must contain:

- Supervisor as PID 1
- a local Supervisor control socket so `supervisorctl status` works inside the container
- cron running foreground under Supervisor
- nginx running foreground under Supervisor
- the application runtime running foreground under Supervisor when applicable
- stdout/stderr logging
- a Docker health check
- host HTTP smoke verification in `build.sh`

Use the root `etc/` structure for the primary service. For secondary services use `etc/<service>/` with the same `crontab` and `nginx/` shape.

## Runtime-specific rules

### PHP

- Use official `php:8.4-fpm-bookworm` or newer.
- Run `php-fpm -F`; never allow FPM to daemonize under Supervisor.
- Install Composer from the official Composer image.
- Support both MySQL and PostgreSQL PDO drivers by default.
- Include common Laravel/runtime extensions: bcmath, curl, intl, mbstring, pcntl, opcache, and zip.
- Detect Laravel from `artisan`; add scheduler cron and queue worker supervision only for Laravel.
- Do not install Node or Python in the final PHP image. If the PHP service contains `package.json`, use Node only in an isolated asset-build stage and remove `node_modules` before copying artifacts into the PHP image.

### Node.js

- Default to Node 22 on Debian slim.
- Use the lock file and `npm ci` when available.
- Mount `node_modules` only in dev.
- Use manifest scripts before inventing commands.
- Do not install PHP, Composer, Python, or pip in a Node-only image.

### Python

- Default to Python 3.12 slim.
- Prefer `uv.lock` plus `pyproject.toml`, then `requirements.txt`.
- Put the environment at `/opt/venv` so source mounts cannot mask or pollute it.
- Infer FastAPI, Django, or Flask entrypoints where possible; otherwise require command confirmation.
- Do not install PHP, Composer, or Node in the final Python image. If the Python service contains `package.json`, use Node only in an isolated asset-build stage.

### Frontend

- Treat browser frontend as a separate Node service in `split-web`.
- Run its dev or prod server behind nginx and under Supervisor.
- Actually consume `APP_ENV`; do not pass unused build arguments.

### Mobile

- Treat React Native/Expo as a mobile dev service, not a static web frontend.
- Proxy Metro/Expo through nginx only for local development.
- Do not run a native mobile container in production mode.

## PostgreSQL connections

Treat the database server as shared by many projects. When a service uses PostgreSQL, follow [postgresql.md](postgresql.md):

- One database and one `<project>_app` role per project; never the `postgres` superuser.
- One limit of 30 connections for every project (`DB_CONNECTION_BUDGET`), checked by the application at startup and enforced on the role with `CONNECTION LIMIT`.
- A pool with no idle connection and at most 5 connections per web process, configured through `DB_POOL_*` and actually read by the application.
- Workers, queue libraries, and `LISTEN` connections counted in `DB_WORKER_CONNECTIONS`.

The database itself stays outside the generated containers.

## Security and validation

- Add actual root env files to `.gitignore`.
- Exclude all actual env files, Git data, dependency directories, caches, logs, recordings, and virtual environments from Docker contexts.
- Preserve `.example` env files through Docker ignore negations.
- Refuse unresolved template placeholders.
- Warn if actual env files are already tracked; never display their values.
- Validate shell syntax, manifest consistency, PHP version, required Supervisor programs, cron config presence, nginx config paths, executable bits, and health settings.
- Validate that every service source path is `www` or below it and that each final image excludes unrelated language runtimes and package managers.
- Derive extra OS libraries from the selected framework, dependency manifests, lock files, or a reproduced build error. Keep build-only libraries out of the final stage when a multi-stage build can do so.
