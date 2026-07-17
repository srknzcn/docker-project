# Source preparation and framework bootstrap

## Contents

- Target layout
- Existing projects
- Empty projects
- Bootstrap command rules
- Post-bootstrap verification

## Target layout

Use only these application targets:

- `single`: `www`
- `split-web`: `www/backend`, `www/frontend`
- `mobile-backend`: `www/backend`, `www/mobile`

Never render a service whose source is `.` or another path outside `www`.

## Existing projects

Run `normalize_source.py --dry-run` first. Review every source and destination. The normalizer preserves repository control files and moves root application payload entries together, which retains internal relative paths.

After apply:

1. Rerun `detect_project.py` and require all selected source paths below `www`.
2. Inspect preserved `.github`, `.gitignore`, editor, task-runner, and documentation files for old root-relative application paths.
3. Update only references proven stale by the move.
4. Run the project's existing install, test, lint, build, and application smoke commands from the new service directory.

Do not use the generic normalizer for submodules or nested Git repositories. Build a dedicated migration plan that updates Git path metadata and request explicit approval before applying it.

## Empty projects

Create the topology's target directories even when no framework is selected. If the user names a framework, bootstrap it into the matching target; do not create a generic placeholder application instead.

For multiple services, resolve and run one framework command per target. A mobile/backend project may require different framework commands for `www/backend` and `www/mobile`.

## Bootstrap command rules

- Consult the framework's current official documentation at invocation time. Do not rely on a remembered scaffolding command or silently choose a framework version.
- Prefer the framework's official CLI or package-manager scaffold.
- Select non-interactive flags and explicitly disable nested Git initialization.
- Keep the framework version compatible with the selected runtime; PHP must be 8.4 or newer.
- Represent the command as a JSON string array and include `{target}` where the scaffold destination belongs. Never pass a shell command string.
- Use `target-mode=creates` when the scaffold creates its directory; use `target-mode=existing` when it requires a pre-existing empty directory.
- Preview with `bootstrap_framework.py --dry-run` before apply.

The helper executes in a unique staging directory, rejects populated targets, and moves the completed scaffold into its `www` target only after the command succeeds.

## Post-bootstrap verification

Require all of the following before Docker rendering:

- a recognized runtime manifest or entrypoint inside the target;
- detected runtime matching the requested runtime;
- detected known framework matching the requested framework;
- no nested `.git` directory;
- framework dependencies recorded in `package.json`, `composer.json`, `pyproject.toml`, or `requirements*.txt`;
- inferred or explicitly confirmed dev/prod commands;
- a successful framework-native configuration or build check when available.
