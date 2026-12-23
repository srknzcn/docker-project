---
name: docker-project
description: Inspect the current folder first and bootstrap a standardized Docker structure for new or existing Node.js, PHP, or Python projects. Use when creating a project's Docker setup, normalizing all application source below a root www directory, safely moving existing project payload into www, bootstrapping a requested framework such as Laravel inside www, adding build.dev.sh/build.prod.sh, deciding runtime and topology from existing code, collecting project details for an empty folder, always requesting the Docker image namespace/owner, or generating runtime-specific Dockerfiles with Supervisor, cron, nginx, environment, volume, network, and health-check behavior.
---

# Docker Project

Create a project-specific Docker structure after inspecting the current folder. Prefer repository evidence over questions. Ask for project details only when the folder is empty or material decisions remain ambiguous. Always obtain the Docker image namespace from the user.

## Client-neutral resource resolution

- Before opening a bundled reference or invoking a bundled script, resolve the absolute directory containing this `SKILL.md`; call it `<skill-root>`.
- In Claude Code, use the expanded `${CLAUDE_SKILL_DIR}` value as `<skill-root>`.
- In Codex, use the absolute docker-project skill directory supplied when the skill is loaded. Never derive it from the target project or current working directory.
- Replace every `<skill-root>` placeholder below with that absolute path. Never pass the literal placeholder to a tool or shell.
- Before the first helper invocation, verify that `<skill-root>/scripts/detect_project.py` and `<skill-root>/references/standard.md` exist. Stop and report a broken skill installation if either is missing.
- Resolve every bundled `scripts/`, `references/`, and `assets/` path against `<skill-root>`. Keep `--project-root` pointed at the user's target project.

## Non-negotiable contract

- Work only on the local machine. Never SSH, deploy, or mutate a remote host unless the user explicitly asks.
- Do not generate Docker Compose by default. Use `docker build` and `docker run` through the generated scripts.
- Require Supervisor and cron in every generated container. Run long-lived processes in the foreground under Supervisor.
- Preserve a root `docker/` directory and a root `etc/` directory.
- Require a root `www/` directory for application source. Use `www/` for `single`, `www/backend` plus `www/frontend` for `split-web`, and `www/backend` plus `www/mobile` for `mobile-backend`.
- For an existing project, move application payload below `www/` after detecting its structure. Preserve root Git metadata, repository instructions, orchestration env files, `docker/`, and `etc/`.
- For an empty project with a requested framework, bootstrap that framework into its `www` service target before rendering Docker files.
- Preserve `etc/crontab`, `etc/nginx/nginx.conf`, and `etc/nginx/sites-enabled/default.conf` for the primary service. Put secondary-service configs under `etc/<service>/`.
- Generate root `.env.dev` and `.env.prod`. Pass only non-empty values to containers; empty values must not override application-level env resolution.
- Treat `build.dev.sh` as local development and `build.prod.sh` as production mode on the current machine. Neither script may perform remote actions.
- Use PHP 8.4 or newer. Reject an older requested version.
- Require a user-provided Docker image namespace on every invocation. Never default, infer, or silently reuse it.
- Never copy or commit secrets. Ignore actual env files in Git and Docker build contexts; create tracked `.example` counterparts.
- Do not overwrite an existing Docker setup or env file without explicit approval.

## Namespace hard gate

- After inspecting the folder, explicitly ask: “Docker image namespace/owner ne olmalı? (örn. `example-org` veya `ghcr.io/example-org`)”
- If the current user request already supplies a namespace, treat that explicit value as the answer. Otherwise stop before dry-run or apply until the user answers.
- Ask even when an existing `.env.dev`, `.env.prod`, Dockerfile, Git remote, organization name, or previous project suggests a value. An existing value may be presented for confirmation, but never silently accepted.
- When other input is needed, combine it with the namespace question in one concise prompt while keeping namespace as an explicit required field.
- Pass the confirmed value through `--namespace`; write it to `DOCKER_NAMESPACE` in both environment profiles and their examples.

## Workflow

1. Read repository instructions and inspect the current folder and working tree before changing files. Check manifests, entrypoints, framework markers, directory boundaries, existing Docker files, and `git status --short` when Git is present.
2. Run the detector:

   ```bash
   python3 "<skill-root>/scripts/detect_project.py" --project-root <project-root>
   ```

3. Branch on the detector result:
   - For `folder_state=populated` with a high-confidence selection, use the detected runtime, topology, and paths without asking the user to repeat them.
   - For `folder_state=populated` with `needs_input`, inspect the existing code more deeply and infer what evidence supports. Ask only for decisions that remain unsafe to infer.
   - For `folder_state=empty`, ask for the project name, runtime/framework, topology (`single`, `split-web`, or `mobile-backend`), and application commands or ports when they cannot follow the standard defaults. Derive source paths from the mandatory `www` layout.
4. Apply the namespace hard gate. Do not render anything until the user has explicitly supplied or confirmed the namespace in the current interaction.
5. Read `<skill-root>/references/profiles.md` for the selected topology, `<skill-root>/references/standard.md` for invariants, `<skill-root>/references/bootstrap.md` when creating or relocating source, and `<skill-root>/references/postgresql.md` when a service uses PostgreSQL. Every PostgreSQL project gets the same limit of 30 connections; do not ask for a project size.
6. Preview source normalization before changing files:

   ```bash
   python3 "<skill-root>/scripts/normalize_source.py" --project-root <project-root> --runtime <auto-or-explicit> --topology <auto-or-explicit> --dry-run
   ```

7. Inspect every planned move and collision. Apply the plan, then rerun the detector. Do not bootstrap over existing code. For submodules or nested Git repositories, stop the generic move and prepare a dedicated Git path migration.

   ```bash
   python3 "<skill-root>/scripts/normalize_source.py" --project-root <project-root> --runtime <auto-or-explicit> --topology <auto-or-explicit> --apply
   python3 "<skill-root>/scripts/detect_project.py" --project-root <project-root>
   ```

8. For an initially empty folder with a requested framework, resolve the current non-interactive bootstrap command from the framework's official documentation. Preview and run it through the guarded bootstrap helper for each applicable service target. The JSON command must contain a `{target}` argument and must disable nested Git initialization.

   ```bash
   python3 "<skill-root>/scripts/bootstrap_framework.py" --project-root <project-root> --target <www-service-path> --runtime <runtime> --framework <framework> --command-json '<json-array-with-{target}>' --dry-run
   python3 "<skill-root>/scripts/bootstrap_framework.py" --project-root <project-root> --target <www-service-path> --runtime <runtime> --framework <framework> --command-json '<json-array-with-{target}>' --apply
   ```

9. Rerun detection and verify the generated or relocated application manifests, framework, commands, ports, and all source paths below `www/`. Audit preserved root CI/editor/Git ignore files for references to old source paths and update only the affected references.
10. Preview the generated Docker plan:

   ```bash
   python3 "<skill-root>/scripts/render_project.py" --project-root <project-root> --namespace <user-provided-namespace> --runtime auto --topology auto --dry-run
   ```

11. Inspect the proposed paths, namespace, runtime-specific packages, and commands. Supply explicit `--runtime`, `--topology`, `www` source paths, ports, or commands when auto-detection is unsuitable.
12. Apply only after the plan is correct:

   ```bash
   python3 "<skill-root>/scripts/render_project.py" --project-root <project-root> --namespace <user-provided-namespace> --runtime auto --topology auto --apply
   ```

13. Validate the result:

   ```bash
   python3 "<skill-root>/scripts/validate_project.py" --project-root <project-root>
   ```

14. Run `bash -n` on generated shell scripts. For relocated projects, run the existing test/build commands from their new `www` path. Build or start containers only when the user requested a working runtime, not merely file generation.
15. When starting, use `docker/build.dev.sh` for local development or `docker/build.prod.sh` for production mode. Verify Docker health plus a real HTTP endpoint.

## Runtime selection

- Select `php` from `composer.json`, `artisan`, Symfony console, or a recognized PHP application entrypoint. Treat a same-directory `package.json` as frontend tooling unless evidence says otherwise.
- Select `python` from `pyproject.toml`, `uv.lock`, `requirements*.txt`, recognized application entrypoints, Django, Flask, or FastAPI evidence.
- Select `node` from `package.json` and runtime dependencies/scripts.
- Detect React Native or Expo as mobile, not a normal web frontend.
- Detect a backend plus web frontend as `split-web`.
- Detect a backend plus React Native/Expo application as `mobile-backend`.
- Select `single` when one deployable runtime owns the project.
- In an empty folder, collect project facts instead of inventing code or topology.
- Ask when multiple backend candidates, multiple frontend candidates, or conflicting manifests prevent a safe choice after deeper inspection.

## Source normalization

- Move application payload; do not copy it and leave duplicate sources behind.
- Preserve relative relationships by moving root payload entries together into `www/`.
- Never move `.git`, `.gitmodules`, root orchestration env files, `docker/`, `etc/`, repository instructions, or repository-level documentation.
- Refuse collisions, symlinked `www`, nested Git repositories, and generic submodule moves. Do not overwrite a populated `www` target.
- Keep application env files with the application under `www`; keep only Docker orchestration `.env.dev`, `.env.prod`, and their examples at the root. Before a generated `docker/project.json` exists, treat same-named existing env files as application env files and move them without exposing their values.
- After moving, repair only proven old-path references and prove the application still builds or tests from its new location.

## Runtime package isolation

- Generate one runtime-specific Dockerfile per service. A Node-only service must not install PHP, Composer, Python, or pip; equivalent isolation applies to PHP and Python services.
- Install application dependencies from the detected service manifest: npm for Node, Composer for PHP, and uv/pip for Python.
- When a non-Node service contains a real `package.json` for frontend assets, use an isolated Node build stage, remove `node_modules`, and copy only the resulting source/assets into the final runtime image. Never install Node in the final PHP or Python image.
- Inspect manifests, lock files, framework requirements, and native-module build errors for required OS libraries. Add only evidenced packages to that service's build or final stage and rerun the build after each adaptation.
- Do not add a language, package manager, extension, or OS package merely because another profile uses it.

## Generated behavior

- Build the image before replacing a running container.
- Reject unknown CLI options and missing environment selection.
- Use a project-scoped network for multi-container topologies.
- Bind-mount source only in dev. Keep Node dependencies in a named volume and Python environments outside the source mount.
- Build production source into images. Mount recognized application env files read-only at runtime instead of baking them into images.
- Roll back to the previous container when startup or health verification fails.
- Use root env values as optional runtime overrides. Filter blank assignments out before `docker run --env-file`.
- Keep database, Redis, and other stateful services external unless the user explicitly requests project-owned containers.
- When a service uses PostgreSQL, treat the server as shared: apply `references/postgresql.md`, wire the `DB_POOL_*` values into the application, keep the total within `DB_CONNECTION_BUDGET`, and make the application check that total when it starts. Env keys that the application does not read are not a finished setup.
- For native mobile projects, containerize the backend and local Metro/Expo development service. Do not pretend a native iOS/Android production app is a long-lived Docker service; `build.prod.sh` runs only deployable backend/web services.

## Safe adaptation

- Infer application commands from manifest scripts and framework files, then expose overrides such as `APP_DEV_COMMAND` and `APP_PROD_COMMAND` in root env files.
- Add Laravel queue supervision only when `artisan` exists or the user requests it.
- Keep existing application env files and Git changes intact.
- If generated defaults do not match the framework, edit the generated start script and env examples before building.
- Never weaken health checks merely to make a failing container appear successful.

## Resources

- `scripts/detect_project.py`: read-only runtime and topology detection.
- `scripts/normalize_source.py`: guarded root-payload move and mandatory `www` layout initializer.
- `scripts/bootstrap_framework.py`: atomic framework bootstrap runner using a reviewed command array.
- `scripts/render_project.py`: guarded Docker structure renderer.
- `scripts/validate_project.py`: structural, safety, PHP-version, Supervisor, cron, env, and placeholder validation.
- [profiles.md](references/profiles.md): topology and path rules.
- [standard.md](references/standard.md): complete runtime, env, build, rollback, and security contract.
- [bootstrap.md](references/bootstrap.md): empty-project framework bootstrap and existing-project relocation rules.
- [postgresql.md](references/postgresql.md): connection limit, pool settings per library, role SQL, and checklist for PostgreSQL projects.
- `assets/templates/`: canonical shared nginx, cron, ignore, and shell fragments used by the renderer.
