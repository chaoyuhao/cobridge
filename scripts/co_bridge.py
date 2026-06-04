#!/usr/bin/env python3
"""Filesystem command bridge for isolated compute workers."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BRIDGE = ROOT / "bridge"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_text(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_secret(path: Path | None) -> bytes | None:
    if path is None:
        return None
    return path.read_bytes().strip()


def canonical_payload(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_payload(payload: dict[str, Any], secret: bytes | None) -> str | None:
    if not secret:
        return None
    return hmac.new(secret, canonical_payload(payload), hashlib.sha256).hexdigest()


def verify_request(request: dict[str, Any], secret: bytes | None, allow_unsigned: bool) -> None:
    payload = request.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("request missing payload object")

    signature = request.get("signature")
    if not secret:
        if allow_unsigned:
            return
        raise ValueError("worker requires --secret-file or --allow-unsigned")

    expected = sign_payload(payload, secret)
    if not isinstance(signature, str) or not hmac.compare_digest(signature, expected or ""):
        raise ValueError("bad request signature")


def run_id(name: str | None) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    suffix = name or uuid.uuid4().hex[:8]
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in suffix)
    return f"{stamp}-{safe}"


def bridge_paths(bridge: Path) -> tuple[Path, Path]:
    requests = bridge / "requests"
    runs = bridge / "runs"
    requests.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    return requests, runs


def cmd_submit(args: argparse.Namespace) -> int:
    bridge = args.bridge.resolve()
    requests, runs = bridge_paths(bridge)
    rid = run_id(args.name)
    cwd = Path(args.cwd).resolve()
    submitted_command = args.command[1:] if args.command[:1] == ["--"] else args.command
    command: str | list[str]

    if args.shell:
        command = " ".join(submitted_command)
        if not command:
            print("submit requires a command", file=sys.stderr)
            return 2
    else:
        command = submitted_command
        if not command:
            print("submit requires a command", file=sys.stderr)
            return 2

    env = {}
    for item in args.env:
        if "=" not in item:
            print(f"bad --env value {item!r}; expected KEY=VALUE", file=sys.stderr)
            return 2
        key, value = item.split("=", 1)
        env[key] = value

    payload = {
        "version": 1,
        "id": rid,
        "created_at": utc_now(),
        "created_by": f"{getpass.getuser()}@{socket.gethostname()}",
        "cwd": str(cwd),
        "command": command,
        "shell": bool(args.shell),
        "gpus": args.gpus,
        "timeout_sec": args.timeout_sec,
        "env": env,
    }
    secret = read_secret(args.secret_file)
    request = {
        "payload": payload,
        "signature": sign_payload(payload, secret),
        "state": "READY",
    }

    run_dir = runs / rid
    run_dir.mkdir(parents=False, exist_ok=False)
    atomic_write_json(run_dir / "request.json", request)
    atomic_write_json(requests / f"{rid}.json", request)
    print(rid)
    return 0


def claim_request(path: Path) -> bool:
    claim = path.with_suffix(path.suffix + ".claimed")
    try:
        fd = os.open(str(claim), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(f"{utc_now()} {getpass.getuser()}@{socket.gethostname()} pid={os.getpid()}\n")
    return True


def validate_cwd(cwd: Path, allowed_root: Path) -> None:
    cwd_resolved = cwd.resolve()
    root_resolved = allowed_root.resolve()
    if cwd_resolved != root_resolved and root_resolved not in cwd_resolved.parents:
        raise ValueError(f"cwd {cwd_resolved} is outside allowed root {root_resolved}")


def execute_request(path: Path, args: argparse.Namespace) -> None:
    request = load_json(path)
    verify_request(request, read_secret(args.secret_file), args.allow_unsigned)
    payload = request["payload"]
    rid = payload["id"]
    run_dir = args.bridge.resolve() / "runs" / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(run_dir / "request.json", request)

    cwd = Path(payload["cwd"])
    validate_cwd(cwd, args.allowed_root)

    status = {
        "id": rid,
        "state": "RUNNING",
        "started_at": utc_now(),
        "worker": f"{getpass.getuser()}@{socket.gethostname()}",
        "pid": os.getpid(),
        "gpus": payload.get("gpus"),
    }
    atomic_write_json(run_dir / "status.json", status)

    env = os.environ.copy()
    env.update(payload.get("env", {}))
    command = payload["command"]
    shell = bool(payload.get("shell"))
    stdout_path = run_dir / "stdout.log"
    stderr_path = run_dir / "stderr.log"

    with stdout_path.open("ab", buffering=0) as stdout, stderr_path.open("ab", buffering=0) as stderr:
        stdout.write(f"[co_bridge] started {utc_now()}\n".encode())
        proc = subprocess.Popen(command, cwd=str(cwd), env=env, shell=shell, stdout=stdout, stderr=stderr)
        try:
            returncode = proc.wait(timeout=payload.get("timeout_sec"))
        except subprocess.TimeoutExpired:
            proc.kill()
            returncode = proc.wait()
            status.update({"state": "FAILED", "error": "timeout"})
        else:
            status.update({"state": "DONE" if returncode == 0 else "FAILED"})

    status.update({"finished_at": utc_now(), "returncode": returncode})
    atomic_write_json(run_dir / "status.json", status)
    atomic_write_text(run_dir / status["state"], utc_now() + "\n")


def cmd_worker(args: argparse.Namespace) -> int:
    args.bridge = args.bridge.resolve()
    args.allowed_root = args.allowed_root.resolve()
    requests, _ = bridge_paths(args.bridge)
    print(f"co_bridge worker polling {requests}", flush=True)
    print(f"allowed root: {args.allowed_root}", flush=True)

    while True:
        did_work = False
        for request_path in sorted(requests.glob("*.json")):
            if not claim_request(request_path):
                continue
            did_work = True
            try:
                execute_request(request_path, args)
            except Exception as exc:  # noqa: BLE001
                try:
                    request = load_json(request_path)
                    rid = request.get("payload", {}).get("id", request_path.stem)
                except Exception:  # noqa: BLE001
                    rid = request_path.stem
                run_dir = args.bridge / "runs" / rid
                status = {
                    "id": rid,
                    "state": "FAILED",
                    "worker": f"{getpass.getuser()}@{socket.gethostname()}",
                    "finished_at": utc_now(),
                    "error": str(exc),
                }
                atomic_write_json(run_dir / "status.json", status)
                atomic_write_text(run_dir / "FAILED", utc_now() + "\n")
                print(f"{rid}: FAILED: {exc}", file=sys.stderr, flush=True)
            else:
                print(f"{request_path.stem}: finished", flush=True)

        if args.once:
            return 0
        if not did_work:
            time.sleep(args.poll_sec)


def cmd_status(args: argparse.Namespace) -> int:
    run_dir = args.bridge.resolve() / "runs" / args.run_id
    status_path = run_dir / "status.json"
    if not status_path.exists():
        print(f"{args.run_id}: no status yet")
        return 1
    print(status_path.read_text(encoding="utf-8"), end="")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    _, runs = bridge_paths(args.bridge.resolve())
    for run_dir in sorted(runs.iterdir()):
        if not run_dir.is_dir():
            continue
        status_path = run_dir / "status.json"
        if status_path.exists():
            status = load_json(status_path)
            state = status.get("state", "UNKNOWN")
        else:
            state = "QUEUED"
        print(f"{run_dir.name}\t{state}")
    return 0


def tail_file(path: Path, lines: int) -> str:
    if not path.exists():
        return ""
    data = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(data[-lines:]) + ("\n" if data else "")


def cmd_tail(args: argparse.Namespace) -> int:
    run_dir = args.bridge.resolve() / "runs" / args.run_id
    paths = [run_dir / "stdout.log"]
    if args.stderr:
        paths.append(run_dir / "stderr.log")
    for path in paths:
        if len(paths) > 1:
            print(f"==> {path.name} <==")
        print(tail_file(path, args.lines), end="")
    return 0


def cmd_init_secret(args: argparse.Namespace) -> int:
    path = args.path
    if path.exists() and not args.force:
        print(f"{path} already exists; use --force to replace it", file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    secret = hashlib.sha256(os.urandom(64)).hexdigest() + "\n"
    path.write_text(secret, encoding="utf-8")
    os.chmod(path, 0o600)
    print(path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CoBridge filesystem command bridge")
    parser.add_argument("--bridge", type=Path, default=DEFAULT_BRIDGE)
    sub = parser.add_subparsers(dest="cmd", required=True)

    submit = sub.add_parser("submit", help="submit a command request")
    submit.add_argument("--name")
    submit.add_argument("--cwd", default=str(ROOT))
    submit.add_argument("--gpus", type=int, default=0)
    submit.add_argument("--timeout-sec", type=int, default=None)
    submit.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    submit.add_argument("--secret-file", type=Path)
    submit.add_argument("--shell", action="store_true")
    submit.add_argument("command", nargs=argparse.REMAINDER)
    submit.set_defaults(func=cmd_submit)

    worker = sub.add_parser("worker", help="run worker on the GPU node")
    worker.add_argument("--poll-sec", type=float, default=2.0)
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--allowed-root", type=Path, default=ROOT)
    worker.add_argument("--secret-file", type=Path)
    worker.add_argument("--allow-unsigned", action="store_true")
    worker.set_defaults(func=cmd_worker)

    status = sub.add_parser("status", help="show run status")
    status.add_argument("run_id")
    status.set_defaults(func=cmd_status)

    list_cmd = sub.add_parser("list", help="list runs")
    list_cmd.set_defaults(func=cmd_list)

    tail = sub.add_parser("tail", help="show recent logs")
    tail.add_argument("run_id")
    tail.add_argument("--lines", type=int, default=80)
    tail.add_argument("--stderr", action="store_true")
    tail.set_defaults(func=cmd_tail)

    secret = sub.add_parser("init-secret", help="create a shared HMAC secret")
    secret.add_argument("path", type=Path)
    secret.add_argument("--force", action="store_true")
    secret.set_defaults(func=cmd_init_secret)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
