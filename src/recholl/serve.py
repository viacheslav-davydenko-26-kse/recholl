"""`recholl serve`: the API, the bot and the reminder in one process, on one asyncio loop."""

import asyncio
import logging
import signal
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime

import uvicorn
from aiogram import Bot

from recholl.ai.adapter import Adapter, AiError
from recholl.ai.config import AiConfig
from recholl.ai.factory import build_adapter
from recholl.ai.guard import GuardedAdapter
from recholl.ai.pricing import price_for
from recholl.ai.redact import install_logging_redaction
from recholl.api.app import create_app
from recholl.bot.app import build_dispatcher
from recholl.bot.config import DEFAULT_WEB_BASE_URL, BotConfig, BotConfigError, web_base_url
from recholl.bot.reminder import Reminder, build_scheduler
from recholl.check.config import check_note_errors
from recholl.check.server import check_changed_notes, write_server_report
from recholl.generate.config import generation_mode, generation_timing
from recholl.generate.server import generate_missing
from recholl.lock import Busy, data_lock
from recholl.store.protocol import Store
from recholl.store.sqlite import SqliteStore, data_dir
from recholl.sync import git
from recholl.sync.run import SyncConfig, fetch, sync

log = logging.getLogger("recholl.serve")


def sync_job(store: Store) -> Callable[[], None] | None:
    """Pull and import the notes, or None when no notes repo is set."""
    cfg = SyncConfig.from_env()
    check_errors = check_note_errors()
    if not cfg.repo_url:
        return None

    def run() -> None:
        fetch(cfg)
        report = sync(store, cfg.notes_dir, check_errors)
        for problem in report.problems:
            log.warning("sync: %s", problem)
        log.info("sync: %s", report.summary())
        write_server_report(store, only_update=True)

    return run


def check_job(
    store: Store, adapter: Adapter | None, stopping: threading.Event
) -> Callable[[], object] | None:
    """Look for errors in the synced notes, or None: switched off, no AI key or no notes repo."""
    cfg = SyncConfig.from_env()
    if not check_note_errors() or not cfg.repo_url:
        return None
    if adapter is None:
        log.info("no AI key: notes are not checked here, only your agent's report is imported")
        return None
    return lambda: check_changed_notes(store, cfg.notes_dir, adapter, stopping.is_set)


def generate_job(
    store: Store, adapter: GuardedAdapter | None, stopping: threading.Event
) -> Callable[[], object] | None:
    """Write the missing questions with the AI, or None: your own agent writes them."""
    if generation_mode() != "server_api" or adapter is None:  # no key: `main` refuses to start
        return None
    if not store.setting("notify_time"):
        log.warning("no reminder time is set: questions are written only after a daily reminder")
    waits = check_job(store, adapter, stopping) is not None
    timing = generation_timing()
    return lambda: generate_missing(store, adapter, timing, waits, stopping.is_set)


def build_server(
    store: Store,
    host: str,
    port: int,
    adapter: Adapter | None = None,
    base_url: str = DEFAULT_WEB_BASE_URL,
) -> uvicorn.Server:
    # No access log: its formatter needs the record arguments the secret filter clears, and
    # request lines will carry web tokens (M6). log_config=None: uvicorn logs like the rest.
    config = uvicorn.Config(
        create_app(store, adapter=adapter, web_base_url=base_url),
        host=host,
        port=port,
        access_log=False,
        log_config=None,
    )
    return uvicorn.Server(config)


async def run(
    server: uvicorn.Server,
    store: Store,
    bot: Bot | None,
    owner_chat_id: int = 0,
    sync_notes: Callable[[], None] | None = None,
    adapter: GuardedAdapter | None = None,
    base_url: str = DEFAULT_WEB_BASE_URL,
    stopping: threading.Event | None = None,
) -> int:
    """Run until SIGINT/SIGTERM (0), or until the API or the bot fails (1).
    `stopping` is set on the way out: the job in the background then makes no more calls."""
    stopping = stopping or threading.Event()
    check_errors = check_note_errors()

    def stop(*_: object) -> None:
        server.should_exit = True

    # uvicorn handles these while serving and raises them again when done: without our own
    # handler underneath, that would kill the process before the bot and scheduler stop.
    previous = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM)}
    api = asyncio.create_task(server.serve())
    tasks = [api]
    reminder = scheduler = polling = None
    try:
        if bot is not None:
            clock = lambda: datetime.now(UTC)  # noqa: E731
            dp = build_dispatcher(store, owner_chat_id, clock, adapter, base_url, check_errors)
            check = check_job(store, adapter, stopping)
            if not store.setting("notify_time"):
                log.warning("no reminder time is set (/start in the bot): no daily messages")
            reminder = Reminder(
                store, bot, owner_chat_id, clock, sync_notes, check, tell_issues=check_errors,
                generate=generate_job(store, adapter, stopping),
                tell_supply=generation_mode() == "local_agent",
            )  # fmt: skip
            scheduler = build_scheduler(reminder)
            scheduler.start()
            polling = asyncio.create_task(
                dp.start_polling(bot, handle_signals=False, close_bot_session=False)
            )
            tasks.append(polling)
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        failed = api not in done
        if failed:
            log.error("the bot stopped", exc_info=polling.exception())
        return int(failed or not server.started)
    finally:
        server.should_exit = True
        stopping.set()
        git.stop_all()  # a slow pull must not hold up the shutdown
        if scheduler is not None:
            scheduler.pause()
            if reminder.working():
                log.info("waiting for the current AI call, so its cost is recorded")
            try:  # let a send in progress finish and be recorded
                await asyncio.wait_for(reminder.busy.acquire(), timeout=8)
            except TimeoutError:
                log.warning("stopping while the reminder is still being sent")
            scheduler.shutdown(wait=False)
        if polling is not None and not polling.done():
            try:
                await asyncio.wait_for(dp.stop_polling(), timeout=5)
            except (RuntimeError, TimeoutError):  # not started yet, or stuck
                polling.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if bot is not None:
            await bot.session.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main(host: str, port: int) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("apscheduler").setLevel(logging.WARNING)  # else two lines every minute
    install_logging_redaction()
    try:
        config = BotConfig.from_env()
        base_url = web_base_url()
        ai = AiConfig.from_env()
        check_note_errors()  # a bad value stops the start, not the first sync
        generation_timing()
        if generation_mode() == "server_api" and not ai.enabled:
            raise ValueError("GENERATION_MODE=server_api needs AI_API_KEY (or a local AI_BASE_URL)")
    except (BotConfigError, AiError, ValueError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    try:
        with data_lock(data_dir()):
            return _serve(host, port, config, base_url, ai)
    except Busy as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2


def _serve(host: str, port: int, config: BotConfig | None, base_url: str, ai: AiConfig) -> int:
    store = SqliteStore.open_default()
    try:
        if config is None:
            log.warning("TELEGRAM_BOT_TOKEN is not set: serving the API only, no bot or reminder")
            if generation_mode() == "server_api":
                log.warning("without the daily reminder the server writes no questions")
        adapter = build_adapter(ai, store) if ai.enabled else None
        if adapter is not None:
            try:  # without a price the guard refuses every call: say so now, not in each quiz
                price_for(adapter.model, adapter.prices)
            except AiError as exc:
                print(f"recholl: {exc}", file=sys.stderr)
                return 2
        else:
            log.info("no AI key: open answers show the reference answer and stay ungraded")
        return asyncio.run(
            run(
                build_server(store, host, port, adapter, base_url),
                store,
                Bot(config.token) if config else None,
                config.owner_chat_id if config else 0,
                sync_job(store),
                adapter,
                base_url=base_url,
            )
        )
    finally:
        store.close()
