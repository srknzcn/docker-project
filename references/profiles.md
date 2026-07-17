# Project profiles

## Contents

- Folder-state rules
- Selection rules
- `single`
- `split-web`
- `mobile-backend`
- Ambiguity rules

## Folder-state rules

Inspect before asking questions.

- `folder_state=populated`, `status=detected`: accept the detected runtime, topology, and service paths when the evidence is unambiguous.
- `folder_state=populated`, `status=needs_input`: inspect manifests, source entrypoints, scripts, and directory boundaries beyond the detector summary. Ask only for choices that still cannot be inferred safely.
- `folder_state=empty`: ask for project name, runtime/framework, topology, and any commands or ports that should differ from the standard defaults. Derive source paths from the mandatory `www` layout.

In every state, obtain the Docker image namespace/owner explicitly from the user before rendering. Never infer it from Git remotes, directory names, organizations, existing env files, or earlier projects.

## Selection rules

Inspect manifests, framework markers, directory names, and package dependencies together. Never select from a directory name alone. Prefer a single deployable backend runtime when `package.json` only supplies asset tooling for PHP or Python.

Use the detector's `status=detected` result only when it identifies one unambiguous service per required role. For populated folders, investigate `needs_input` results before asking. For empty folders, collect the missing project definition from the user.

## `single`

Use for one Node.js, PHP, or Python deployable application.

```text
www/
docker/
├── Dockerfile
├── build.sh
├── build.dev.sh
├── build.prod.sh
├── start-app.sh
├── supervisord.conf
└── project.json
etc/
├── crontab
└── nginx/
    ├── nginx.conf
    └── sites-enabled/default.conf
```

Map the host port to nginx port 80. Supervisor manages the application runtime, nginx, and cron. For Laravel, optionally manage the queue worker as a fourth program.

## `split-web`

Use for a separately deployable backend and browser frontend.

```text
www/
├── backend/
└── frontend/
docker/
├── backend/
│   ├── Dockerfile
│   ├── start-app.sh
│   └── supervisord.conf
├── frontend/
│   ├── Dockerfile
│   ├── start-app.sh
│   └── supervisord.conf
├── build.sh
├── build.dev.sh
├── build.prod.sh
└── project.json
etc/
├── crontab
├── nginx/...
└── frontend/
    ├── crontab
    └── nginx/...
```

Use the root `etc/` structure for the primary backend. Use `etc/frontend/` for the secondary service. Put both containers on `<project>-net`. Route browser `/api/` calls to the backend only when the frontend already follows that contract; otherwise keep frontend nginx as a plain proxy to its own runtime.

## `mobile-backend`

Use for a backend plus React Native or Expo application.

- Containerize the backend for dev and prod.
- Containerize Metro/Expo only for local development.
- Manage the mobile dev runtime, nginx proxy, and cron through Supervisor.
- Exclude the mobile service from `build.prod.sh`; native production artifacts are built with Xcode/Gradle/EAS, not hosted as a Docker daemon.
- Use root `etc/` for the backend and `etc/mobile/` for the mobile dev service.
- Keep backend source under `www/backend` and mobile source under `www/mobile`.

## Ambiguity rules

Ask instead of guessing when any of these occur:

- No deployable manifest exists.
- Both PHP and Python backend evidence exist in the same service.
- More than one backend, frontend, or mobile candidate has similar evidence.
- A Node monorepo contains several workspace applications without a clear primary role.
- A mobile-only repository has no backend and the user has not said whether a web/Expo export is desired.
- Production commands cannot be inferred from package scripts or framework files.

Ask one compact question, for example: “Bu repo için backend runtime’ı Node mu Python mı ve web frontend ayrı container olacak mı?”
