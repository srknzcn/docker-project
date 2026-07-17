# Docker Project

`docker-project` is an Agent Skill that creates a consistent, runtime-specific Docker structure for new and existing projects. It supports Codex and Claude Code, detects the application stack when possible, and asks only for information that cannot be inferred safely.

The Docker image namespace or owner is always requested explicitly. It is never inferred from Git remotes, environment files, organization names, or previous projects.

## Install

On macOS or Linux, start the interactive installer with one command:

```bash
curl -fsSL https://raw.githubusercontent.com/srknzcn/docker-project/main/install.sh | bash
```

No GitHub account is required. The machine needs `curl`, `git`, and `python3`.

The installer detects Codex and Claude Code, shows whether each one was found, and asks where to install the skill. Both are selected by default; press Enter to install for both, choose `1` for Codex only, choose `2` for Claude Code only, or choose `q` to cancel. Selecting an agent that is not installed prepares its skill directory for later use.

When no interactive terminal is available, the installer defaults to both clients. Automation can select explicitly:

```bash
curl -fsSL https://raw.githubusercontent.com/srknzcn/docker-project/main/install.sh | DOCKER_PROJECT_AGENTS=codex bash
curl -fsSL https://raw.githubusercontent.com/srknzcn/docker-project/main/install.sh | DOCKER_PROJECT_AGENTS=claude bash
curl -fsSL https://raw.githubusercontent.com/srknzcn/docker-project/main/install.sh | DOCKER_PROJECT_AGENTS=both bash
```

The installer:

- Creates or reuses one shared Git checkout.
- Exposes it only to the selected client or clients.
- Adds an automatic-update `SessionStart` hook only to selected clients.
- Leaves unselected client skill and config files untouched.
- Preserves unrelated settings and creates timestamped backups before changing existing config files.
- Stops without deleting anything if it finds a conflicting installation.

After installation, restart the selected clients. If Codex was selected, open `/hooks` once and trust the `docker-project` hook. The install command is idempotent, so it can be run again safely to repair missing links or hook entries.

## Use

From the target project directory, invoke the skill in Codex:

```text
$docker-project kullanarak bu projeye Docker yapısı oluştur.
```

In Claude Code:

```text
/docker-project
```

For an existing project, the skill inspects manifests, entrypoints, framework files, current Docker files, and Git state before proposing changes. It then safely moves the application payload below `www/` when needed.

For an empty directory, it asks for the project name, runtime or framework, topology, and any commands or ports that cannot use safe defaults. Requested frameworks are bootstrapped below `www/`.

In every case, the skill stops and asks for the Docker image namespace or owner before generating files.

Start generated projects with:

```bash
./docker/build.dev.sh
./docker/build.prod.sh
```

`build.dev.sh` runs local development configuration. `build.prod.sh` runs production configuration on the current machine; it does not deploy, connect through SSH, push images, or operate on a remote Docker context.

## Automatic updates

Each new session in a selected client checks the shared checkout for updates and runs a fast-forward-only pull.

- Local changes are never overwritten.
- Concurrent updates are skipped safely.
- Network or GitHub failures do not prevent the session from starting.
- Resume, clear, and compaction events do not trigger extra updates.

To check for updates manually and display errors:

```bash
~/.codex/skills/docker-project/scripts/update_skill.sh --verbose
```

## Capabilities

- Detects Node.js, PHP, and Python applications from manifests and framework markers.
- Supports single-service, backend plus web frontend, and backend plus mobile topologies.
- Requires a root `www/` source directory plus root `docker/` and `etc/` directories.
- Bootstraps requested frameworks into `www/` for empty projects.
- Moves existing application code below `www/` through guarded dry-run and apply steps.
- Generates only the runtime-specific packages and Dockerfiles required by each service.
- Includes Supervisor and cron in every generated container.
- Uses PHP 8.4 or newer for PHP projects.
- Creates `.env.dev` and `.env.prod` orchestration profiles.
- Preserves application-level environment resolution when root values are blank.
- Generates health checks and restores the previous container when replacement startup fails.

## Supported layouts

Single service:

```text
www/
docker/
etc/
.env.dev
.env.prod
```

Backend and web frontend:

```text
www/
├── backend/
└── frontend/
docker/
etc/
```

Backend and mobile application:

```text
www/
├── backend/
└── mobile/
docker/
etc/
```

Native mobile production artifacts remain outside Docker. Production mode starts only deployable backend or web services.

## Safety

- Existing Docker structures and orchestration env files are not overwritten without explicit approval.
- Existing projects are normalized only after reviewing dry-run output.
- Nested Git repositories, submodules, symlinked targets, collisions, and populated destination paths stop the generic move workflow.
- Actual env files and secrets are excluded from Git and Docker build contexts; tracked `.example` files document available values.
- Framework bootstrap commands stage output before moving it into the project.
- Images are built before running containers are replaced.
- Startup and health failures trigger rollback to the previous container.
- Stateful services such as databases and Redis remain external unless project-owned containers are explicitly requested.

## Client compatibility

Both clients use the same `SKILL.md`, scripts, references, and templates.

- Codex can use `agents/openai.yaml` for UI metadata.
- Claude Code uses `${CLAUDE_SKILL_DIR}` to locate bundled resources.
- When both clients are selected, the installer keeps them on the same revision.

## Development

Validate the skill metadata:

```bash
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py ~/.codex/skills/docker-project
```

Validate a generated project:

```bash
python3 "<skill-root>/scripts/validate_project.py" --project-root <generated-project>
```
