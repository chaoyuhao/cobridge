# CoBridge Operations

## Smoke Test

1. Start a worker on the GPU node:

```bash
cd <shared-workspace>/cobridge
bash bin/cobridge worker --allow-unsigned
```

2. Submit from the small node:

```bash
bash bin/cobridge submit --name gpu-check --gpus 1 -- nvidia-smi
```

3. Inspect from the small node:

```bash
bash bin/cobridge list
bash bin/cobridge status <run_id>
bash bin/cobridge tail <run_id> --stderr
```

## Signed Mode

Create a secret once on the shared filesystem:

```bash
bash bin/cobridge init-secret bridge/co_bridge.key
```

Use the same key for worker and submit:

```bash
bash bin/cobridge worker --secret-file bridge/co_bridge.key
bash bin/cobridge submit --secret-file bridge/co_bridge.key --name gpu-check --gpus 1 -- nvidia-smi
```

Keep the key readable only by trusted users.

## Common Failure Modes

- `no status yet`: the GPU worker has not claimed the request.
- `bad request signature`: submit and worker are using different keys, or unsigned submit hit signed worker.
- `cwd ... outside allowed root`: the worker was started with a narrow `--allowed-root`.
- command tries to download dependencies: stage runtime artifacts on the shared filesystem; GPU nodes may be offline.
