# Docker Project

`docker-project` is an Agent Skill for creating a consistent, runtime-specific Docker structure for new and existing projects. It works with both Codex Desktop and Claude Code, inspects the current folder before acting, detects the application stack when possible, and asks for missing project details only when they cannot be inferred safely.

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

## Client compatibility

The shared `SKILL.md`, Python helpers, references, and templates are client-neutral. Bundled resources are resolved from the installed skill directory rather than the current project directory.

- Codex uses `agents/openai.yaml` for optional UI metadata.
- Claude Code ignores `agents/openai.yaml` and provides `${CLAUDE_SKILL_DIR}` for locating bundled resources.
- Both clients use the same `name` and `description` frontmatter and can load the same repository without a client-specific copy of `SKILL.md`.

## Installation

The repository is private. Authenticate with a GitHub account that has access before cloning:

```bash
gh auth login
```

### Codex Desktop

Clone the repository into the Codex skills directory:

```bash
mkdir -p ~/.codex/skills
gh repo clone srknzcn/docker-project ~/.codex/skills/docker-project
```

Restart Codex after installation if the skill is not discovered immediately.

### Claude Code

1. Confirm that GitHub CLI is authenticated with an account that can access the private repository:

   ```bash
   gh auth status
   ```

2. Clone the repository into the Claude Code personal skills directory:

   ```bash
   mkdir -p ~/.claude/skills
   gh repo clone srknzcn/docker-project ~/.claude/skills/docker-project
   ```

3. Verify that Claude Code can find the skill entrypoint:

   ```bash
   test -f ~/.claude/skills/docker-project/SKILL.md && echo "docker-project installed"
   ```

4. Start Claude Code from a project directory:

   ```bash
   claude
   ```

5. Run `/skills` to verify discovery, then invoke the skill with `/docker-project`.

If `~/.claude/skills` did not exist when Claude Code started, restart Claude Code once before step 5.

To update an existing Claude Code installation:

```bash
git -C ~/.claude/skills/docker-project pull
```

### Both clients on the same macOS or Linux machine

Keep one checkout and expose it to Claude Code with a symbolic link so both clients always use the same revision:

```bash
mkdir -p ~/.claude/skills
ln -s ~/.codex/skills/docker-project ~/.claude/skills/docker-project
```

Run this only when `~/.claude/skills/docker-project` does not already exist. Restart Claude Code once after creating the link.

## Usage

Invoke the skill from the project directory in Codex Desktop:

```text
$docker-project kullanarak bu projeye Docker yapısı oluştur.
```

Invoke it in Claude Code with:

```text
/docker-project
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

The bundled project validator checks generated layouts, shell syntax, required env fields, minimum PHP version, Supervisor and cron configuration, health checks, namespace handling, and unresolved placeholders. Replace `<skill-root>` with the installed skill directory for the active client:

```bash
python3 "<skill-root>/scripts/validate_project.py" --project-root <generated-project>
```

Update each independent checkout with `git pull`. A shared symbolic-link installation needs to be updated only from its real checkout.
