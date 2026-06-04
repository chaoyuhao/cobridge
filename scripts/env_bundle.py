#!/usr/bin/env python3
"""Pack, deploy, and run simple filesystem-shipped Python environments."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLES = ROOT / "envs" / "bundles"
DEFAULT_DEPLOYED = ROOT / "envs" / "deployed"


def atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def conda_prefix(env_name: str) -> Path:
    proc = subprocess.run(
        ["conda", "env", "list", "--json"],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    data = json.loads(proc.stdout)
    for env_path in data.get("envs", []):
        path = Path(env_path)
        if path.name == env_name:
            return path
    raise SystemExit(f"conda env not found: {env_name}")


def pack(args: argparse.Namespace) -> int:
    prefix = args.prefix or conda_prefix(args.env)
    prefix = prefix.resolve()
    if not prefix.exists():
        print(f"prefix does not exist: {prefix}", file=sys.stderr)
        return 1

    output = args.output or (DEFAULT_BUNDLES / f"{args.name or prefix.name}.tar.gz")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, "w:gz", dereference=args.dereference) as tar:
        for item in sorted(prefix.iterdir()):
            tar.add(item, arcname=item.name)

    metadata = {
        "created_at": int(time.time()),
        "source_prefix": str(prefix),
        "archive": str(output),
        "format": "prefix-tar-gz",
        "relocatable": False,
        "note": "Use conda-pack for fully relocatable production bundles.",
    }
    atomic_write_json(output.with_suffix(output.suffix + ".json"), metadata)
    print(output)
    return 0


def deploy(args: argparse.Namespace) -> int:
    archive = args.archive.resolve()
    if not archive.exists():
        print(f"archive does not exist: {archive}", file=sys.stderr)
        return 1

    target = args.prefix.resolve()
    if target.exists():
        if not args.force:
            print(f"target exists: {target}; use --force to replace", file=sys.stderr)
            return 1
        shutil.rmtree(target)
    target.mkdir(parents=True)

    with tarfile.open(archive, "r:*") as tar:
        tar.extractall(target, filter="data")

    conda_unpack = target / "bin" / "conda-unpack"
    unpack_result = None
    if conda_unpack.exists():
        proc = subprocess.run([str(conda_unpack)], cwd=str(target))
        unpack_result = proc.returncode
        if proc.returncode != 0:
            return proc.returncode

    metadata = {
        "deployed_at": int(time.time()),
        "archive": str(archive),
        "prefix": str(target),
        "conda_unpack_returncode": unpack_result,
    }
    atomic_write_json(target / ".cobridge-env.json", metadata)
    print(target)
    return 0


def run(args: argparse.Namespace) -> int:
    prefix = args.prefix.resolve()
    if not prefix.exists():
        print(f"prefix does not exist: {prefix}", file=sys.stderr)
        return 1
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        print("run requires a command", file=sys.stderr)
        return 2

    env = os.environ.copy()
    env["CONDA_PREFIX"] = str(prefix)
    env["PATH"] = str(prefix / "bin") + os.pathsep + env.get("PATH", "")
    return subprocess.call(command, env=env)


def smoke_bundle(args: argparse.Namespace) -> int:
    name = args.name
    build_dir = ROOT / "envs" / "smoke-src" / name
    if build_dir.exists():
        shutil.rmtree(build_dir)
    bin_dir = build_dir / "bin"
    bin_dir.mkdir(parents=True)
    python_wrapper = bin_dir / "python"
    python_wrapper.write_text(f"#!/usr/bin/env sh\nexec {sys.executable} \"$@\"\n", encoding="utf-8")
    python_wrapper.chmod(0o755)
    (build_dir / "SMOKE.txt").write_text("cobridge env smoke\n", encoding="utf-8")
    output = args.output or (DEFAULT_BUNDLES / f"{name}.tar.gz")
    return pack(argparse.Namespace(prefix=build_dir, env=None, name=name, output=output, dereference=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CoBridge environment bundle helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    pack_cmd = sub.add_parser("pack", help="create a tar.gz from a conda prefix")
    pack_cmd.add_argument("--env", help="conda environment name")
    pack_cmd.add_argument("--prefix", type=Path, help="environment prefix to package")
    pack_cmd.add_argument("--name")
    pack_cmd.add_argument("--output", type=Path)
    pack_cmd.add_argument("--dereference", action="store_true", help="archive symlink targets")
    pack_cmd.set_defaults(func=pack)

    deploy_cmd = sub.add_parser("deploy", help="extract a bundle to a target prefix")
    deploy_cmd.add_argument("archive", type=Path)
    deploy_cmd.add_argument("--prefix", type=Path, required=True)
    deploy_cmd.add_argument("--force", action="store_true")
    deploy_cmd.set_defaults(func=deploy)

    run_cmd = sub.add_parser("run", help="run a command with an extracted prefix on PATH")
    run_cmd.add_argument("--prefix", type=Path, required=True)
    run_cmd.add_argument("command", nargs=argparse.REMAINDER)
    run_cmd.set_defaults(func=run)

    smoke_cmd = sub.add_parser("smoke-bundle", help="create a tiny bundle for bridge testing")
    smoke_cmd.add_argument("--name", default="smoke-env")
    smoke_cmd.add_argument("--output", type=Path)
    smoke_cmd.set_defaults(func=smoke_bundle)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
