"""A stand-in for the rclone binary: remote "fake:" is the folder $FAKE_RCLONE_ROOT.

Every call is appended to $FAKE_RCLONE_LOG. If $FAKE_RCLONE_CORRUPT is set, uploads whose
name contains that text are stored with a wrong byte.
"""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(os.environ["FAKE_RCLONE_ROOT"])
WITH_VALUE = {
    "--config",
    "--size",
    "--transfers",
    "--files-from-raw",
    "--max-depth",
    "--offset",
    "--count",
}


def local(name: str) -> Path:
    return ROOT / name.removeprefix("fake:") if name.startswith("fake:") else Path(name)


def not_found() -> None:
    print("ERROR : directory not found", file=sys.stderr)
    sys.exit(3)


def store(data: bytes, target: Path) -> None:
    corrupt = os.environ.get("FAKE_RCLONE_CORRUPT")
    if corrupt and corrupt in target.name:
        data = b"X" + data[1:]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def main() -> None:
    argv = sys.argv[1:]
    with Path(os.environ["FAKE_RCLONE_LOG"]).open("a") as log:
        log.write(json.dumps(argv) + "\n")
    options, args = {}, []
    while argv:
        arg = argv.pop(0)
        if arg in WITH_VALUE:
            options[arg] = argv.pop(0)
        elif arg.startswith("-"):
            options[arg] = True
        else:
            args.append(arg)
    command, *args = args
    chosen = None
    if "--files-from-raw" in options:
        chosen = Path(options["--files-from-raw"]).read_text("utf-8").splitlines()

    if command == "copyto":
        source = local(args[0])
        if not source.is_file():
            not_found()
        store(source.read_bytes(), local(args[1]))
    elif command == "copy":
        for rel in chosen:
            store((local(args[0]) / rel).read_bytes(), local(args[1]) / rel)
    elif command == "rcat":
        data = sys.stdin.buffer.read()
        if "--size" not in options or len(data) != int(options["--size"]):
            print("ERROR : bad --size", file=sys.stderr)
            sys.exit(1)
        store(data, local(args[0]))
    elif command == "cat":
        if not local(args[0]).is_file():
            not_found()
        with local(args[0]).open("rb") as fh:
            fh.seek(int(options.get("--offset", 0)))
            if "--count" in options:
                sys.stdout.buffer.write(fh.read(int(options["--count"])))
            else:
                shutil.copyfileobj(fh, sys.stdout.buffer)
    elif command == "hashsum":
        assert args[0] == "sha256" and "--download" in options
        for rel in chosen:
            if (local(args[1]) / rel).is_file():
                digest = hashlib.sha256((local(args[1]) / rel).read_bytes()).hexdigest()
                print(f"{digest}  {rel}")
    elif command == "lsjson" and "--stat" in options:
        target = local(args[0])
        if not target.exists():
            not_found()
        size = -1 if target.is_dir() else target.stat().st_size
        print(json.dumps({"Path": target.name, "Size": size, "IsDir": target.is_dir()}))
    elif command == "lsjson":
        base = local(args[0])
        if not base.is_dir():
            not_found()
        files = (p for p in base.rglob("*") if p.is_file())
        print(
            json.dumps(
                [{"Path": p.relative_to(base).as_posix(), "Size": p.stat().st_size} for p in files]
            )
        )
    elif command == "deletefile":
        local(args[0]).unlink()
    elif command == "lsf":
        pass
    else:
        sys.exit(f"fake rclone: unsupported command {command}")


main()
