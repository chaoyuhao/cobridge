---
name: cobridge
description: Control offline GPU machines from Codex through a shared filesystem bridge. Use when submitting GPU commands, checking nvidia-smi, launching training or eval jobs, monitoring bridge runs, reading GPU logs, starting the GPU-side worker, or diagnosing CoBridge.
---

# CoBridge

Use the `cobridge` CLI to communicate with offline GPU machines through a shared filesystem. The control node writes request files; a GPU-side worker executes them and writes logs/status back.

## Locate The Tool

Prefer `cobridge` if it is on `PATH`.

If not installed, run from the repo root:

```bash
bash bin/cobridge <command>
```

If the repo root is unknown, first inspect the current workspace and look for `bin/cobridge` or `scripts/co_bridge.py`.

## Worker Workflow

On the GPU node, start the worker from the shared checkout:

```bash
cd <shared-workspace>/cobridge
bash bin/cobridge worker --allow-unsigned
```

For shared use, prefer signed mode:

```bash
bash bin/cobridge worker --secret-file bridge/co_bridge.key
```

Only use `--allow-unsigned` for smoke tests or controlled single-user sessions.

## Submit Commands

Submit one command per run:

```bash
bash bin/cobridge submit --name gpu-check --gpus 1 -- nvidia-smi
```

For shell features such as pipes, activate shell mode:

```bash
bash bin/cobridge submit --name gpu-shell --shell -- 'nvidia-smi && hostname'
```

For signed mode:

```bash
bash bin/cobridge submit --secret-file bridge/co_bridge.key --name gpu-check --gpus 1 -- nvidia-smi
```

## Monitor Runs

Use these commands on the small node:

```bash
bash bin/cobridge list
bash bin/cobridge status <run_id>
bash bin/cobridge tail <run_id> --stderr
```

Read `bridge/runs/<run_id>/status.json`, `stdout.log`, and `stderr.log` directly when deeper inspection is needed.

## Safety Rules

- Treat the shared filesystem as group or organization storage; never run broad destructive commands through the bridge.
- Keep commands under the configured worker `--allowed-root`; default is the repo root.
- Do not assume GPU nodes have network access. Stage wheels, models, datasets, and configs before submitting jobs.
- Use 4 GPUs as the normal large-job shape. Require explicit user intent before using 8 GPUs.
- Prefer task commands over interactive shells; the bridge is designed for auditable run requests.

## More Detail

Read `docs/bridge.md` in the repo for installation, signed mode, and current limitations.
