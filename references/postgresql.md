# PostgreSQL projects

Read this file when a service uses PostgreSQL. Many projects share one database server, so every project gets the same connection limit. A project without limits can take the server down for all of them.

## Contents

- Rules
- Connection budget
- Environment keys
- Wiring by library
- Database and role
- Checklist

## Rules

1. Give each project its own database and its own role, named `<project>_app`. The application never connects as `postgres` or another superuser: role limits do not apply to superusers.
2. Use a pool with an upper limit. Do not open a connection per request: a burst then opens one connection per request until the server refuses everyone.
3. Keep no idle connection. The pool opens one on demand, reuses it while there is traffic, and closes it after `DB_POOL_MAX_IDLE_SECONDS`.
4. Start with at most 5 connections per web process. Raise it only after a load test shows that the pool is the bottleneck.
5. Set every value explicitly. Library defaults are often 5 to 15 connections per process, some of them permanently open.
6. Count every process. Queue libraries usually open a pool of their own next to the ORM pool, plus one connection for `LISTEN`.
7. Enable the health check of the pool, so requests do not get dead connections after a database restart.
8. Do not call external services or run long work inside an open transaction. Run long queries in a worker, not in a web request.
9. Never use the production database from a local environment.

## Connection budget

Every project has the same limit: `DB_CONNECTION_BUDGET=30`. It is a ceiling, not a reservation: a small project that uses five connections does not occupy 30. The highest possible total must leave three connections for migrations and administration:

```text
WEB_CONCURRENCY x DB_POOL_MAX_SIZE + DB_WORKER_CONNECTIONS + 3 <= DB_CONNECTION_BUDGET
```

`DB_WORKER_CONNECTIONS` is the maximum of all background processes together: for each worker its ORM pool, its queue pool, and its `LISTEN` connection. A worker pool needs at most its concurrency plus one. Small projects should run one worker process. Recalculate when a process is added.

Two places hold the limit, and they have different jobs:

- `DB_CONNECTION_BUDGET` in the env file is a setting. Anyone who works on the project can change it. The application reads it at startup, adds up its processes, and refuses to start above it, so a wrong value fails the deploy instead of the shared server.
- `CONNECTION LIMIT` on the database role is the lock. Only the database administrator can change it. Never give a project the administrator password to automate this.

A project that needs more asks the administrator first; then both values are raised together.

Implement the startup check in the language of the project, before migrations run. Derive the worker numbers from the Supervisor config or the start command instead of a second constant. Skip the check in development when no pool is used. Cover it with a test: starts at the limit, stops above it.

## Environment keys

The renderer detects PostgreSQL from dependency manifests, or takes `--database postgresql`. It then writes these keys to the root env files, and the validator checks the budget:

| Key | Default | Meaning |
| --- | --- | --- |
| `DB_CONNECTION_BUDGET` | 30 | Most connections of the whole project: all web processes and workers together |
| `WEB_CONCURRENCY` | 1 | Web processes |
| `DB_POOL_MIN_SIZE` | 0 | Idle connections per web process |
| `DB_POOL_MAX_SIZE` | 5 | Upper limit per web process |
| `DB_POOL_WAIT_SECONDS` | 2 | How long a request waits for a free connection. Does not limit a running query. Keep it below the request timeout |
| `DB_POOL_MAX_IDLE_SECONDS` | 60 | Unused connections are closed after this time |
| `DB_WORKER_CONNECTIONS` | 0 | Maximum of all background processes |

The keys have no effect until the application reads them. Existing projects may keep their own prefix. Give workers their own smaller values in the worker start script.

## Wiring by library

Confirm names against the installed version.

| Library | Defaults to replace | Settings |
| --- | --- | --- |
| Django with psycopg 3 | Persistent connections or pool minimum 4 | `OPTIONS.pool` = `min_size`, `max_size`, `timeout` (wait), `max_idle`; `CONN_MAX_AGE=0`; `CONN_HEALTH_CHECKS=True` |
| psycopg_pool | `min_size=4` | `min_size`, `max_size`, `timeout`, `max_idle`, `check=ConnectionPool.check_connection` |
| SQLAlchemy | 5 kept open, 10 overflow | `pool_size=1`, `max_overflow=DB_POOL_MAX_SIZE - 1`, `pool_timeout`, `pool_pre_ping=True`. Never `pool_size=0`: it means unlimited |
| asyncpg | `min_size=10` | `min_size`, `max_size`, `max_inactive_connection_lifetime`; pass `timeout` to `acquire()` |
| node-postgres (`pg`) | `max=10`, waits forever | `min`, `max`, `connectionTimeoutMillis`, `idleTimeoutMillis` |
| postgres.js | `max=10`, never closes idle connections | `max`, `idle_timeout` |
| Prisma | Depends on version and CPU count | Set the connection limit and the pool timeout explicitly |
| Procrastinate | Own pool with four idle connections per worker | Give `PsycopgConnector` explicit `min_size` and `max_size` |

PHP-FPM has no connection pool: each busy FPM child holds one connection. Limit `pm.max_children` instead (5 in the official image) and do not enable persistent PDO connections. The renderer writes only `DB_CONNECTION_BUDGET` and `DB_WORKER_CONNECTIONS` for PHP. Count queue workers and the scheduler in `DB_WORKER_CONNECTIONS`.

## Database and role

The scripts of this skill never connect to a database. Give this SQL to the user, or run it only when the user explicitly names the server and asks for it. Generate a password of letters and digits only, because it becomes part of a URL.

```sql
CREATE ROLE <project>_app LOGIN PASSWORD '<random>' CONNECTION LIMIT <DB_CONNECTION_BUDGET>;
CREATE DATABASE <project> OWNER <project>_app;
REVOKE CONNECT ON DATABASE <project> FROM PUBLIC;
ALTER ROLE <project>_app SET idle_in_transaction_session_timeout = '5min';
```

For a running project, deploy the smaller pools first and set `CONNECTION LIMIT` afterwards. The limit rejects new connections; it does not queue them. New sessions pick up the timeout.

Container health checks that query the database keep one or two connections open. That is expected.

## Checklist

- [ ] Own database and `<project>_app` role, no superuser in any connection URL
- [ ] Pool limits read from the environment and verified at runtime
- [ ] Workers and queue library counted in `DB_WORKER_CONNECTIONS`
- [ ] The application checks `DB_CONNECTION_BUDGET` at startup, and a test covers it
- [ ] Role has `CONNECTION LIMIT` and `idle_in_transaction_session_timeout`
- [ ] The new database is part of the backup, and a restore was tested
