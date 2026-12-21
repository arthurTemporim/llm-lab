# Temporal

Durable workflow engine: workers run workflows and activities written in code, and Temporal records every step so runs survive crashes, retry and resume where they stopped.

## Overview

| | |
|---|---|
| Documentation | [Temporal](https://docs.temporal.io), [self-hosted guide](https://docs.temporal.io/self-hosted-guide), [UI server env vars](https://docs.temporal.io/references/web-ui-environment-variables) |
| Image | `temporalio/server:1.32.4`, `temporalio/admin-tools:1.32.4`, `temporalio/ui:2.60.1` |
| Container(s) | `temporal`, `temporal-ui`, one-shot `temporal-schema` and `temporal-namespace` |
| GPU | Not used |
| Make target | `make temporal` |

## What it is used for

* Workflow engine for lab projects whose processes must be durable and long-running (for example, a pipeline that waits on LLM calls, document conversion and human review).
* Web UI to see workflow histories, inputs, outputs, pending activities and failures, and to cancel, terminate or reset runs.
* Workers run anywhere (on the `lang` network or another machine on the LAN) and call the lab's services (`litellm`, `docling`, `ollama`) from their activities.

An alternative to `hatchet`: both can run side by side, each project picks one.

## Access

| What | Host (browser, CLI) | Inside the `lang` network |
|---|---|---|
| gRPC frontend (SDK clients, workers, `temporal` CLI) | `localhost:7233` | `temporal:7233` |
| Web UI | http://localhost:8233 | http://temporal-ui:8080 |

Both ports listen on all interfaces. From another machine use `LAB_PUBLIC_HOST` instead of `localhost`. There is no login (see Notes).

## Quick start

```sh
make temporal          # starts common-services first (creates the databases), then this module
make logs-temporal
```

Every start runs `temporal-schema` (creates or upgrades the schema), then the server, then `temporal-namespace` (creates the namespaces in `TEMPORAL_NAMESPACES` that are missing).

Check that it works:

```sh
docker inspect --format '{{.State.Health.Status}}' temporal temporal-ui     # healthy healthy
docker logs temporal-namespace                                              # [temporal-namespace] default: exists
docker run --rm --network lang temporalio/admin-tools:1.32.4 temporal operator cluster health --address temporal:7233   # SERVING
```

Point a client or worker at it (Python SDK shown):

```python
client = await Client.connect("temporal:7233", namespace="default")   # <LAB_PUBLIC_HOST>:7233 outside Docker
```

## Configuration

Edit `modules/temporal/.env` (created by `make create-envs` from `example.env`), then `make temporal` to apply. Most names are the ones the upstream images read.

| Variable | Default | Description |
|---|---|---|
| `TEMPORAL_PORT` | `7233` | Host port of the gRPC frontend |
| `TEMPORAL_UI_PORT` | `8233` | Host port of the UI (8080 is taken by `localai`). The UI container listens on 8080; compose overrides this name inside it |
| `DB`, `DB_PORT`, `POSTGRES_SEEDS` | `postgres12`, `5432`, `${POSTGRES_HOST}` | SQL plugin and shared Postgres host |
| `POSTGRES_USER`, `POSTGRES_PWD` | `${POSTGRES_USER}`, `${POSTGRES_PASSWORD}` (global) | Shared Postgres login |
| `DBNAME`, `VISIBILITY_DBNAME` | `temporal`, `temporal_visibility` | Databases (in `POSTGRES_DATABASES`) |
| `SQL_MAX_CONNS`, `SQL_MAX_IDLE_CONNS` | `10`, `10` | Pool of the main store. The shared Postgres allows 200 connections |
| `SQL_VIS_MAX_CONNS`, `SQL_VIS_MAX_IDLE_CONNS` | `5`, `5` | Pool of the visibility store |
| `NUM_HISTORY_SHARDS` | `4` | Fixed when the schema is created; cannot change later |
| `BIND_ON_IP` | `0.0.0.0` | Server listens on every interface |
| `TEMPORAL_NAMESPACES` | `default` | Namespaces created at start if missing, space separated |
| `TEMPORAL_NAMESPACE_RETENTION` | `30d` | Retention of closed workflows for new namespaces |
| `TEMPORAL_CORS_ORIGINS` | `http://${LAB_PUBLIC_HOST}:${TEMPORAL_UI_PORT}` | Origins allowed by the UI server, comma separated. Add the HTTPS name when a reverse proxy serves the UI |
| `TEMPORAL_CSRF_COOKIE_INSECURE` | `true` | Needed for plain HTTP |

Server settings that change at runtime (limits, feature flags) go in `dynamicconfig.yaml`, mounted read-only and reloaded without a restart. The server refuses to start without it.

Change a namespace's retention: `temporal operator namespace update --namespace <ns> --retention 7d` (admin-tools on `lang`, `--address temporal:7233`).

## Connections

| Direction | Module | How |
|---|---|---|
| Depends on | `common-services` | Postgres databases `temporal` and `temporal_visibility` (in `POSTGRES_DATABASES`) |
| Used by | Workers and clients of lab projects | gRPC `temporal:7233` on the `lang` network or `<LAB_PUBLIC_HOST>:7233` |

## Storage

| Data | Where | Survives `down` |
|---|---|---|
| Namespaces, workflow histories, task queues | Postgres database `temporal` (`common-services`) | yes |
| Search index of workflows (list, filter) | Postgres database `temporal_visibility` | yes |

No volumes: the module is stateless apart from Postgres.

## Operations

```sh
make down-temporal     # stop, keep data
```

Upgrade one minor version at a time (1.32 → 1.33): change the three admin-tools/server tags together, then `make temporal`. `temporal-schema` applies the new schema versions before the server starts. Check the [release notes](https://github.com/temporalio/temporal/releases); the UI is versioned separately.

Reset: `make down-temporal`, drop both databases (`docker exec postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE temporal" -c "DROP DATABASE temporal_visibility"'`), then `make temporal`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Server restarts with `unable to create dynamic config client` | `dynamicconfig.yaml` is missing or invalid YAML |
| UI unreachable on its host port, logs say `http server started on [::]:8233` | `TEMPORAL_UI_PORT` from `.env` reached the UI as its listen port; the compose override (`TEMPORAL_UI_PORT: 8080`) must stay |
| Worker: `Namespace <ns> is not found` | Add it to `TEMPORAL_NAMESPACES` and run `make temporal` |
| `too many clients already` in Postgres logs | Lower `SQL_*_MAX_CONNS` here or the pools of other modules |

## Notes

* **No authentication.** Anyone who reaches port 7233 can start, signal and terminate workflows, and the UI shows every payload. Keep it on a trusted LAN; never publish it to the internet.
* A single server process runs all four Temporal services (frontend, history, matching, worker): fine for a lab, not highly available.
