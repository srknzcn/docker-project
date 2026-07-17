# Docker Project

`docker-project` is a Codex skill for creating a consistent, runtime-specific Docker structure for new and existing projects. It inspects the current folder before acting, detects the application stack when possible, and asks for missing project details only when they cannot be inferred safely.

The Docker image namespace or owner is always requested explicitly. It is never inferred from Git remotes, existing environment files, organization names, or previous projects.

## What it does

- Detects Node.js, PHP, and Python applications from manifests and framework markers.
- Supports single-service, backend plus web frontend, and backend plus mobile topologies.
- Creates an obligatory `www/` source root.
- Moves an existing application's payload below `www/` through a guarded dry-run and apply workflow.
- Bootstraps requested frameworks into `www/` when starting from an empty folder.
- Generates only the runtime-specific packages and Dockerfiles required by each service.
- Includes Supervisor and cron in every generated container.
- Uses PHP 8.4 or newer for PHP projects.
- Creates separate local development and production-mode build scripts.
- Creates `.env.dev` and `.env.prod` orchestration profiles while preserving application-level environment resolution for blank values.
- Generates health checks and restores the previous container when a replacement fails to start correctly.

## Supported layouts

### Single service

```text
www/
docker/
etc/
.env.dev
.env.prod
```

### Backend and web frontend

```text
www/
├── backend/
└── frontend/
docker/
etc/
```

### Backend and mobile application

```text
www/
├── backend/
└── mobile/
docker/
etc/
```

Native mobile production artifacts remain outside Docker. Production mode starts only deployable backend or web services.

## Installation

Clone the repository into the Codex skills directory:

```bash
gh repo clone <owner>/docker-project ~/.codex/skills/docker-project
```

Restart Codex after installation if the skill is not discovered immediately.

## Usage

Invoke the skill from the project directory:

```text
$docker-project kullanarak bu projeye Docker yapısı oluştur.
```

For an existing project, the skill inspects manifests, entrypoints, framework files, current Docker files, and Git state before proposing changes. For an empty directory, it asks for the project name, technology or framework, topology, and any commands or ports that cannot use safe defaults.

In every case it stops and asks for the Docker image namespace or owner before rendering files.

Generated projects are started with:

```bash
./docker/build.dev.sh
./docker/build.prod.sh
```

`build.dev.sh` runs local development configuration. `build.prod.sh` runs production configuration on the current machine; it does not deploy, connect through SSH, push images, or operate on a remote Docker context.

## Safety model

- Review the normalization and render dry-runs before applying them.
- Commit or back up an existing project before relocating source into `www/`.
- Existing Docker structures and orchestration env files are not overwritten without explicit approval.
- Nested Git repositories, submodules, symlinked targets, collisions, and populated destination paths stop the generic move workflow.
- Actual env files and secrets are excluded from Git and Docker build contexts; tracked `.example` files document available values.
- Framework bootstrap commands use reviewed argument arrays and stage output before moving it into the project.
- Images are built before running containers are replaced.
- Startup and health failures trigger rollback to the previous container.
- Stateful services such as databases and Redis remain external unless project-owned containers are explicitly requested.

## Development and validation

Validate the skill metadata:

```bash
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py ~/.codex/skills/docker-project
```

The bundled project validator checks generated layouts, shell syntax, required env fields, minimum PHP version, Supervisor and cron configuration, health checks, namespace handling, and unresolved placeholders:

```bash
python3 scripts/validate_project.py --project-root <generated-project>
```
