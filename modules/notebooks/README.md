# Notebooks

Jupyter playground with LangChain and the Ollama integration.

## Overview

| | |
|---|---|
| Documentation | [LangChain](https://python.langchain.com/docs/introduction/), [Jupyter](https://jupyter-docker-stacks.readthedocs.io/) |
| Image | built from `modules/notebooks/Dockerfile` (base `quay.io/jupyter/minimal-notebook:2026-10-28`, Python 3.13.18) |
| Container(s) | `notebooks` |
| GPU | Not used |
| Make target | `make notebooks` (rebuild with `make build`) |

## What it is used for

* Experiments with LangChain and local models.
* `langchain.ipynb`: basic chain. `rag-example.ipynb`: RAG example.

## Access

| What | Host (browser, CLI) | Inside the `lang` network |
|---|---|---|
| JupyterLab | http://localhost:8888/?token=`JUPYTER_TOKEN` | http://notebooks:8888 |

The port listens on `127.0.0.1` only and asks for the token in `JUPYTER_TOKEN` (`.env`). From another machine, open an SSH tunnel: `ssh -L 8888:localhost:8888 <user>@<lab-host>`, then http://localhost:8888.

## Quick start

```sh
make notebooks
make logs-notebooks
```

Open http://localhost:8888 and run `langchain.ipynb`.

## Configuration

Edit `modules/notebooks/.env` (created by `make create-envs` from `example.env`), then `make notebooks` to apply.

| Variable | Default | Description |
|---|---|---|
| `NOTEBOOKS_PORT` | `8888` | Host port (bound to `127.0.0.1`) |
| `JUPYTER_TOKEN` | generated | Login token |

Python packages are in `modules/notebooks/requirements.txt` (`numpy`, `pandas`, `langchain`, `langchain-ollama`). Edit it and run `make build`.

In notebooks use the container name as base URL: `base_url="http://ollama:11434"`.

## Connections

| Direction | Module | How |
|---|---|---|
| Depends on | `common-services` | Only the `lang` network |
| Depends on | `ollama` | Runtime: the notebooks call `http://ollama:11434` |
| Used by | none | |

## Storage

| Data | Where | Survives `down` |
|---|---|---|
| Notebooks | bind mount `modules/notebooks/notebooks` | yes |

## Operations

```sh
make down-notebooks    # stop, keep notebooks
make build             # rebuild after changing requirements.txt
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Connection refused to Ollama | Use `http://ollama:11434`, not `localhost`, and pull the model first |
| Missing Python package | Add it to `requirements.txt`, then `make build-notebooks` |
| Port already in use | Change `NOTEBOOKS_PORT` |

## Notes

* Protected by a token and bound to localhost: a notebook runs arbitrary code, so it must not be open to the LAN.
* The base image is pinned to a dated tag, so rebuilds are reproducible. To upgrade, pick a newer dated tag on quay.io.
