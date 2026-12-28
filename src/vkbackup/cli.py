"""Command line interface."""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import os
import signal
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from vkbackup import __version__, progress
from vkbackup.catalog import Catalog, describe
from vkbackup.config import DEFAULT_CONFIG_NAME, Config, config_template, load_config
from vkbackup.derive import Deriver
from vkbackup.doctor import guess_timezone, run_checks
from vkbackup.errors import ConfigError, Interrupted, VkBackupError
from vkbackup.fetcher import Fetcher
from vkbackup.indexer import index_export
from vkbackup.locking import state_lock
from vkbackup.logs import close_logging, log_event, redact, setup_logging
from vkbackup.models import CATEGORIES, AttachmentRef
from vkbackup.publish import (
    SMALLEST_CATALOG,
    damage_message,
    explain,
    is_enabled,
    publish,
    published_copy,
    restore,
)
from vkbackup.report import chat_summary, plan_text, report_text, status_text
from vkbackup.resolvers import Registry, ResolverContext
from vkbackup.session import add_cookies, check_login, load_cookies
from vkbackup.settings import read_settings, settings_text
from vkbackup.storage import (
    StorageBackend,
    create_backends,
    enriched_name,
    public_name,
    storage_name,
)
from vkbackup.throttle import Policy, PoliteClient
from vkbackup.util import StopFlag, new_run_id, now_iso, write_json_atomic
from vkbackup.verify import verify_storage

log = logging.getLogger("vkbackup.cli")

EXIT_CODES = """
exit codes:
  0  success
  1  error
  2  paused for safety or interrupted; run the same command again later to resume
  3  configuration or usage error
  4  the VK export is damaged or the wrong one
"""


# -- run bookkeeping --------------------------------------------------------------------


@contextmanager
def _catalog(cfg: Config, *, must_exist: bool = True) -> Iterator[Catalog]:
    path = cfg.state.dir / "catalog.sqlite"
    if must_exist and not path.exists():
        raise VkBackupError("no catalog yet; run `vkbackup index` first")
    cut_off = path.exists() and path.stat().st_size < SMALLEST_CATALOG
    if cut_off and published_copy(cfg):
        raise VkBackupError(damage_message(cfg))  # a new catalog would replace the good copy
    catalog = Catalog(path)
    try:
        yield catalog
    finally:
        catalog.close()


def _metrics_for(cfg: Config, target: Path, metrics: dict[str, Any]) -> dict[str, Any]:
    """The file for monitoring does not say which chats were chosen."""
    if target != cfg.logging.metrics_file:
        return metrics
    params = {key: value for key, value in metrics["params"].items() if key != "chats"}
    return {**metrics, "params": params}


def _tracked(
    cfg: Config,
    run_id: str,
    command: str,
    params: dict[str, Any],
    work: Callable[[Catalog, dict[str, Any]], int],
) -> int:
    """Run a command that changes something: lock, record the run, write metrics."""
    with (
        _stop_like_ctrl_c(),
        state_lock(cfg.state.dir),
        _catalog(cfg, must_exist=command != "index") as catalog,
    ):
        catalog.start_run(run_id, command, params)
        progress.start(cfg.state.dir, command, run_id)
        metrics: dict[str, Any] = {
            "run_id": run_id, "command": command, "params": params, "started_at": now_iso(),
        }  # fmt: skip
        started = time.monotonic()
        status, code = "failed", 1
        try:
            code = work(catalog, metrics)
            status = "done" if code == 0 else "done with errors"
        except VkBackupError as exc:
            code = exc.exit_code
            status = f"{'paused' if code == 2 else 'failed'}: {redact(str(exc))}"
            raise
        except KeyboardInterrupt:
            status, code = "interrupted", 2
            raise
        finally:
            recorded = True
            try:
                catalog.db.rollback()
                catalog.finish_run(run_id, status)
            except sqlite3.Error as exc:  # must not hide how the run ended
                log.error("%s", explain(cfg, exc))
                recorded = False
                with suppress(sqlite3.Error):
                    catalog.db.rollback()  # publishing would wait for an open transaction
            if not recorded:
                status, code = f"{status}, but not recorded in the catalog", code or 1
            metrics.update(
                finished_at=now_iso(),
                duration_s=round(time.monotonic() - started, 1),
                status=status,
                exit_code=code,
            )
            written: list[Path] = []
            for target in (cfg.state.dir / "runs" / f"{run_id}.json", cfg.logging.metrics_file):
                try:
                    if target:
                        write_json_atomic(target, _metrics_for(cfg, target, metrics))
                        written.append(target)
                except OSError as exc:  # such as a full disk
                    log.error("cannot write the metrics: %s", exc)
                    recorded, code = False, code or 1
                    metrics.update(status=f"{status}, but not all metrics", exit_code=code)
                    for earlier in written:
                        with suppress(OSError):
                            write_json_atomic(earlier, _metrics_for(cfg, earlier, metrics))
            try:
                published = _publish_after(cfg, catalog)
            finally:
                progress.finish()
        return code if published and recorded else code or 1


def _publish_after(cfg: Config, catalog: Catalog) -> bool:
    """A problem here is reported, but never hides how the run itself ended."""
    if not is_enabled(cfg):
        return True
    try:
        if catalog.totals()["conversations"]:
            publish(cfg, catalog)
    except VkBackupError as exc:
        log.error("%s", exc)
        return False
    except sqlite3.Error as exc:
        log.error("%s", explain(cfg, exc))
        return False
    return True


@contextmanager
def _stop_like_ctrl_c() -> Iterator[None]:
    """SIGTERM, for example from `docker stop`, ends a command as cleanly as Ctrl-C does."""

    def handler(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


_STOPPING = b"\nstopping after the current item; press Ctrl-C again to stop at once\n"


@contextmanager
def _graceful_stop(event: StopFlag) -> Iterator[None]:
    """First Ctrl-C or SIGTERM: finish the current item. Second: stop at once."""

    terminal: int | None = None
    with suppress(OSError, ValueError, AttributeError):  # closed, replaced or None
        if sys.stderr.isatty():
            terminal = sys.stderr.fileno()

    def handler(_signum: int, _frame: object) -> None:
        if event.is_set():
            raise KeyboardInterrupt
        event.set()
        if terminal is not None:  # not through the log, which may be in the middle of a line
            with suppress(OSError):
                os.write(terminal, _STOPPING)

    signals = (signal.SIGINT, signal.SIGTERM)
    previous = [signal.signal(s, handler) for s in signals]
    try:
        yield
    finally:
        for signum, old in zip(signals, previous, strict=True):
            signal.signal(signum, old)


def _require_known_storage(cfg: Config, catalog: Catalog, storage: StorageBackend) -> None:
    """Stop if the catalog knows stored files, but nothing about this storage.

    Usually it is the same backup under another path or remote name. Going on would treat it as
    empty and could store everything a second time.
    """
    name, known = storage_name(cfg, storage), catalog.storages()
    if any(known.values()) and name not in known:
        raise ConfigError(
            f"storage: the catalog has files in another storage, but knows nothing about"
            f" {public_name(name)!r}."
            " `vkbackup status` lists the names. If this is the same backup, set storage.id to the"
            " name in the list. If you copied the files, run `vkbackup verify` first. For a new,"
            " empty backup, use another state.dir"
        )


def _warn_unknown_enriched(cfg: Config, catalog: Catalog, enriched: StorageBackend) -> None:
    """Copies can be made again, so this does not stop a command."""
    name, known = enriched_name(cfg, enriched), catalog.enriched_storages()
    if cfg.enriched.enabled and cfg.enriched.backend and known and name not in known:
        log.warning(
            "the catalog has no enriched copies in %r, so they are made again; if they are"
            " already there, set enriched.id to the name that `vkbackup status` lists",
            public_name(name),
        )


# -- commands ---------------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    path = Path(args.config or DEFAULT_CONFIG_NAME)
    if path.exists() and not args.force:
        raise ConfigError(f"{path} already exists; use --force to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    target = path.resolve()  # a link stays a link
    part = target.with_name(f".{target.name}.part")
    try:
        part.unlink(missing_ok=True)
        part.touch(mode=0o600)  # it can hold a password
        part.write_text(config_template(args.container), "utf-8")
        part.replace(target)  # half a file would be valid, but lack settings
    finally:
        part.unlink(missing_ok=True)
    print(f"wrote {path}; edit it, then run `vkbackup doctor`")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    settings = read_settings(args.config_path)
    if args.changed:
        settings = [s for s in settings if s.source != "default"]
    encoding = sys.stdout.encoding or "utf-8"
    print(settings_text(args.config_path, settings, args.format, encoding))
    return 0


def cmd_index(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    def work(catalog: Catalog, metrics: dict[str, Any]) -> int:
        metrics["totals"] = index_export(cfg, catalog)
        return 0

    return _tracked(cfg, run_id, "index", {}, work)


def _queue(cfg: Config, catalog: Catalog, args: argparse.Namespace) -> list[AttachmentRef]:
    return catalog.queue(
        cfg.scope, session=args.session, retry_failed=args.retry_failed, kinds=args.kinds,
        chats=args.chats,
    )  # fmt: skip


def cmd_plan(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    client = PoliteClient(Policy.anonymous(cfg.fetch))
    registry = Registry(ResolverContext(cfg, client, client if args.session else None))
    pace = cfg.fetch.session if args.session else cfg.fetch
    with _catalog(cfg) as catalog:
        queue = _queue(cfg, catalog, args)
        print(plan_text(catalog, queue, registry, pace.interval_s + pace.jitter_s / 2))
    return 0


def cmd_status(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    with _catalog(cfg) as catalog:
        primary, enriched = create_backends(cfg)
        names = storage_name(cfg, primary), enriched_name(cfg, enriched)
        print(status_text(catalog, cfg.scope, *names))
    return 0


def cmd_fetch(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    stop = StopFlag()

    def sleep(seconds: float) -> None:
        if stop.wait(seconds):
            raise Interrupted("interrupted by the user")

    def work(catalog: Catalog, metrics: dict[str, Any]) -> int:
        storage, enriched = create_backends(cfg)
        _require_known_storage(cfg, catalog, storage)
        _warn_unknown_enriched(cfg, catalog, enriched)
        storage.check()
        client = PoliteClient(
            Policy.anonymous(cfg.fetch), user_agent=cfg.fetch.user_agent, sleep=sleep
        )
        clients = {"anonymous": client}
        cookies = []
        if args.session:
            cookies = load_cookies(cfg.fetch.session)
            clients["session"] = PoliteClient(
                Policy.for_session(cfg.fetch), user_agent=cfg.fetch.session.user_agent, sleep=sleep
            )
            add_cookies(clients["session"].session, cookies)
            check_login(clients["session"])
        registry = Registry(ResolverContext(cfg, client, clients.get("session"), cookies))
        fetcher = Fetcher(
            cfg, catalog, storage, Deriver(cfg, catalog, storage, enriched), registry, run_id, stop
        )
        started = time.monotonic()
        try:
            with _graceful_stop(stop):
                queue = _queue(cfg, catalog, args)
                fetcher.run(queue, limit=args.limit, max_minutes=args.max_minutes)
        finally:
            elapsed = time.monotonic() - started
            http = {name: c.metrics.as_dict() for name, c in clients.items()}
            requests = sum(h["requests"] for h in http.values())
            remaining: int | None = None
            try:
                left_over = catalog.queue(
                    cfg.scope, session=args.session, kinds=args.kinds, chats=args.chats
                )
                remaining = len(left_over)
            except sqlite3.Error as exc:  # must not hide how the run ended
                log.error("%s", explain(cfg, exc))
            metrics.update(
                fetcher.stats.as_dict(),
                http=http,
                requests_per_minute=round(requests / elapsed * 60, 1) if elapsed else 0,
                remaining=remaining,
            )
            counts = ", ".join(f"{n} {s}" for s, n in metrics["by_status"].items())
            left = "?" if remaining is None else remaining
            log_event(
                log,
                "fetch_summary",
                f"fetch: {counts or 'nothing to do'}; {left} items remaining",
                **{k: metrics[k] for k in ("by_status", "remaining", "bytes_downloaded")},
            )
        return 1 if fetcher.stats.derived["errors"] or remaining is None else 0

    params = {
        "limit": args.limit, "max_minutes": args.max_minutes, "session": args.session,
        "retry_failed": args.retry_failed, "kinds": args.kinds, "chats": args.chats,
    }  # fmt: skip
    return _tracked(cfg, run_id, "fetch", params, work)


def cmd_metadata(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    if not cfg.metadata.sidecars and not cfg.enriched.enabled:
        raise ConfigError("nothing to do: metadata.sidecars and enriched.enabled are both off")

    def work(catalog: Catalog, metrics: dict[str, Any]) -> int:
        storage, enriched = create_backends(cfg)
        _require_known_storage(cfg, catalog, storage)
        _warn_unknown_enriched(cfg, catalog, enriched)
        stats = Deriver(cfg, catalog, storage, enriched).process(force=args.force, limit=args.limit)
        metrics["derived"] = dict(stats)
        log_event(
            log,
            "metadata_done",
            f"metadata: {stats['sidecars']} sidecars and {stats['enriched']} enriched files "
            f"written, {stats['errors']} errors",
            **stats,
        )
        return 1 if stats["errors"] else 0

    return _tracked(cfg, run_id, "metadata", {"force": args.force, "limit": args.limit}, work)


def cmd_organize(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    if not cfg.enriched.enabled:
        raise ConfigError("enriched.enabled: is false, so there is nothing to organize")

    def work(catalog: Catalog, metrics: dict[str, Any]) -> int:
        storage, enriched = create_backends(cfg)
        _require_known_storage(cfg, catalog, storage)
        _warn_unknown_enriched(cfg, catalog, enriched)
        plan, errors = Deriver(cfg, catalog, storage, enriched).organize(args.dry_run)
        if args.dry_run:
            for action in plan.actions:
                print(f"{action.kind}  {action.src}  ->  {action.dst}")
        metrics.update(
            actions=len(plan.actions), missing=len(plan.missing), extra=len(plan.extra),
            conflicts=len(plan.conflicts), errors=errors,
        )  # fmt: skip
        return 1 if errors else 0

    return _tracked(cfg, run_id, "organize", {"dry_run": args.dry_run}, work)


def cmd_verify(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    def work(catalog: Catalog, metrics: dict[str, Any]) -> int:
        storage = create_backends(cfg)[0]
        if args.requeue:  # without it, `verify` only adopts what it finds
            _require_known_storage(cfg, catalog, storage)
        counts = verify_storage(cfg, catalog, storage, requeue=args.requeue)
        metrics["verify"] = dict(counts)
        print(json.dumps(counts))
        return 0 if counts.total() == counts["ok"] else 1

    return _tracked(cfg, run_id, "verify", {"requeue": args.requeue}, work)


def cmd_publish(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    if not is_enabled(cfg):
        raise ConfigError("nothing to do: set publish.path or publish.upload")
    with _stop_like_ctrl_c(), state_lock(cfg.state.dir), _catalog(cfg) as catalog:
        publish(cfg, catalog)
    return 0


def cmd_restore_catalog(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    with _stop_like_ctrl_c(), state_lock(cfg.state.dir):
        restore(cfg)
    return 0


def cmd_report(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    with _catalog(cfg) as catalog:
        text = report_text(chat_summary(catalog, cfg.scope), args.format)
    if args.output:
        Path(args.output).write_text(f"{text}\n", "utf-8")
    else:
        print(text)
    return 0


def cmd_doctor(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    if args.infer_tz:
        guess = guess_timezone(cfg)
        if guess is None:
            raise VkBackupError("the export does not contain enough information (is it a ZIP?)")
        print(guess)
        return 0
    failed = False
    for check in run_checks(cfg, offline=args.offline):
        print(f"[{check.level:<4}] {check.name}: {redact(check.message)}")
        failed |= check.level == "fail"
    return 1 if failed else 0


def cmd_serve(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    from vkbackup.viewer.server import ViewerServer

    changes = {k: v for k in ("host", "port") if (v := getattr(args, k)) is not None}
    cfg = dataclasses.replace(cfg, viewer=dataclasses.replace(cfg.viewer, **changes))

    def stop(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        with ViewerServer(cfg) as server:
            if not server.viewer.has_text:
                log.warning("the catalog has no message texts; run `vkbackup index` to add them")
            print(f"viewer: {server.url} (stop with Ctrl-C)", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 0


def cmd_worker(cfg: Config, args: argparse.Namespace, run_id: str) -> int:
    from vkbackup.worker import Worker

    stop = StopFlag()
    worker = Worker(cfg, args.config_path, stop=stop)
    signals = (signal.SIGINT, signal.SIGTERM)
    previous = [signal.signal(s, lambda *_: stop.set()) for s in signals]
    try:
        worker.run()
    finally:
        for signum, old in zip(signals, previous, strict=True):
            signal.signal(signum, old)
    return 0


# -- argument parsing -------------------------------------------------------------------


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _port(text: str) -> int:
    value = int(text)
    if not 0 <= value <= 65535:
        raise argparse.ArgumentTypeError("must be between 0 and 65535")
    return value


def _kinds(text: str) -> list[str]:
    kinds = [k.strip() for k in text.split(",") if k.strip()]
    for kind in kinds:
        if kind not in CATEGORIES:
            raise argparse.ArgumentTypeError(f"{kind!r} is not one of {', '.join(CATEGORIES)}")
    return kinds


def _chats(text: str) -> list[int]:
    try:
        chats = [int(number) for number in text.split(",") if number.strip()]
    except ValueError:
        chats = []
    if not chats:  # an empty list would mean all of them
        raise argparse.ArgumentTypeError(f"{text!r} is not a list of chat numbers")
    return chats


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Any:
        self.print_usage(sys.stderr)
        self.exit(3, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="vkbackup",
        description="Back up the media from your own VK data export.",
        epilog=EXIT_CODES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-c", "--config", help=f"config file (default: $VKBACKUP_CONFIG or {DEFAULT_CONFIG_NAME})"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log every item")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name: str, func: Callable[..., int], text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(func=func)
        return command

    def add_queue_options(command: argparse.ArgumentParser) -> None:
        command.add_argument(
            "--session",
            action="store_true",
            help="also fetch items that need your logged-in VK session",
        )
        command.add_argument(
            "--retry-failed",
            action="store_true",
            help="try everything again that is not stored yet",
        )
        command.add_argument("--kinds", type=_kinds, default=[], metavar="A,B",
                             help=f"only these types: {', '.join(CATEGORIES)}")  # fmt: skip
        command.add_argument("--chats", type=_chats, default=[], metavar="N,N",
                             help="only the chats with these numbers, see `report --format csv`;"
                             " write --chats=-5 if the first one is negative")  # fmt: skip

    init = add("init", cmd_init, "write a commented example config")
    init.add_argument("--force", action="store_true", help="replace an existing file")
    init.add_argument("--container", action="store_true", help="for the containers of compose.yaml")
    config = add("config", cmd_config, "show every setting and where its value comes from")
    config.add_argument("--changed", action="store_true", help="leave out the defaults")
    config.add_argument("--format", choices=("text", "json"), default="text")
    add("index", cmd_index, "read the export into the catalog")
    add_queue_options(add("plan", cmd_plan, "show what fetch would do, without any request"))
    add("status", cmd_status, "show progress by chat kind, type and status")
    fetch = add("fetch", cmd_fetch, "download, store and verify; safe to interrupt and repeat")
    add_queue_options(fetch)
    fetch.add_argument("--limit", type=_positive, help="at most this many downloads")
    fetch.add_argument("--max-minutes", type=float, help="stop after this time")
    metadata = add("metadata", cmd_metadata, "create or update sidecars and enriched copies")
    metadata.add_argument("--force", action="store_true", help="rewrite even if up to date")
    metadata.add_argument("--limit", type=_positive, help="at most this many files")
    organize = add("organize", cmd_organize, "move enriched copies to where the template says")
    organize.add_argument("--dry-run", action="store_true", help="only print the plan")
    verify = add("verify", cmd_verify, "read all stored originals and compare their hashes")
    verify.add_argument("--requeue", action="store_true",
                        help="fetch missing and damaged files again on the next run")  # fmt: skip
    add("publish", cmd_publish, "copy the catalog to where the web app reads it")
    add("restore-catalog", cmd_restore_catalog, "bring the catalog back from the storage")
    report = add("report", cmd_report, "per-chat summary")
    report.add_argument("--format", choices=("table", "json", "csv"), default="table")
    report.add_argument("-o", "--output", help="write to a file instead of the terminal")
    serve = add("serve", cmd_serve, "browse the backup in a web browser (read-only)")
    serve.add_argument("--host", help="address to listen on (default: viewer.host)")
    serve.add_argument("--port", type=_port, help="port, 0 for any free one (default: viewer.port)")
    add("worker", cmd_worker, "import archives from a folder as they arrive (for containers)")
    doctor = add("doctor", cmd_doctor, "check config, export, tools, storage and session")
    doctor.add_argument("--offline", action="store_true", help="skip storage and session checks")
    doctor.add_argument("--infer-tz", action="store_true",
                        help="print the timezone that the export suggests")  # fmt: skip
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg: Config | None = None
    try:
        if args.command == "init":
            return cmd_init(args)
        path = Path(args.config or os.environ.get("VKBACKUP_CONFIG") or DEFAULT_CONFIG_NAME)
        args.config_path = path.expanduser().absolute()
        if args.command == "config":  # before anything is created
            return cmd_config(args)
        cfg = load_config(args.config_path)
        serving = args.command == "serve"  # works on a read-only state folder
        if not serving:
            # Private, because the catalog lists chats and signed links.
            cfg.state.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        run_id = new_run_id()
        setup_logging(
            cfg.logging,
            run_id,
            None if serving else cfg.state.dir / "logs" / "events.jsonl",
            verbose=args.verbose,
        )
        code: int = args.func(cfg, args, run_id)
        return code
    except VkBackupError as exc:
        print(f"vkbackup: {redact(str(exc))}", file=sys.stderr)
        if exc.exit_code == 2:
            print("vkbackup: progress is saved; run the same command again later", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("vkbackup: interrupted; progress is saved", file=sys.stderr)
        return 2
    except sqlite3.Error as exc:
        problem = explain(cfg, exc) if cfg else describe(exc)
        print(f"vkbackup: {problem}", file=sys.stderr)
        return 1
    except BrokenPipeError:  # for example `vkbackup report | head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    finally:
        close_logging()


if __name__ == "__main__":
    sys.exit(main())
