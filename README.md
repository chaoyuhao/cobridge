# CoBridge

CoBridge is a small filesystem command bridge for environments where a control machine can edit code and submit work, but the actual GPU machines are offline or isolated.

It is designed for shared filesystems: the control side writes signed request files, a worker on the compute side executes commands, and logs/status are written back to the same shared directory.

## Why

Many research and HPC setups have a split like this:

- a login, development, or assistant-facing node with network/chat access
- offline GPU nodes with strict network isolation
- a shared filesystem mounted on both sides

CoBridge turns that filesystem into a simple auditable job handoff path.

## Quick Start

Start a worker on the compute node:

```bash
bash bin/cobridge worker --allow-unsigned
```

Submit a command from the control node:

```bash
bash bin/cobridge submit --name gpu-check --gpus 1 -- nvidia-smi
```

Inspect the run:

```bash
bash bin/cobridge list
bash bin/cobridge status <run_id>
bash bin/cobridge tail <run_id> --stderr
```

For shared use, create a secret and use signed requests:

```bash
bash bin/cobridge init-secret bridge/cobridge.key
bash bin/cobridge worker --secret-file bridge/cobridge.key
bash bin/cobridge submit --secret-file bridge/cobridge.key --name gpu-check --gpus 1 -- nvidia-smi
```

## Environment Bundles

CoBridge includes a small helper for testing filesystem-shipped environments:

```bash
python3 scripts/env_bundle.py smoke-bundle --name smoke-env
bash bin/cobridge submit --name env-deploy --gpus 0 --shell -- \
  'python3 scripts/env_bundle.py deploy envs/bundles/smoke-env.tar.gz --prefix envs/deployed/smoke-env --force'
```

For production conda environments, prefer `conda-pack` when available. The helper's plain `pack` command is useful for controlled smoke tests and same-prefix experiments, but it is not a full replacement for conda relocation.

## Current Status

This is an early prototype. It is useful for controlled environments and smoke tests, but it is not yet a hardened multi-user security boundary.

Planned package work:

- move the CLI into a `src/cobridge/` Python package
- add tests for request signing, claiming, status updates, and failure handling
- add a real `pyproject.toml`
- support scheduler adapters such as Slurm without making them mandatory
- document threat model and safe deployment patterns
