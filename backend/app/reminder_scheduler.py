"""Loop in background per i promemoria degli appuntamenti."""

from __future__ import annotations

import logging
import threading

from app.config import get_settings
from app.database import SessionLocal
from app.reminders import run_due_reminders

logger = logging.getLogger(__name__)

_stop_event = threading.Event()
_thread: threading.Thread | None = None


def _loop() -> None:
    while not _stop_event.is_set():
        try:
            db = SessionLocal()
            try:
                result = run_due_reminders(db)
                if result.sent or result.failed or result.skipped:
                    logger.info(
                        "Promemoria: inviati=%s saltati=%s falliti=%s",
                        result.sent,
                        result.skipped,
                        result.failed,
                    )
            finally:
                db.close()
        except Exception:  # noqa: BLE001
            logger.exception("Controllo automatico dei promemoria non riuscito")
        interval = max(30, int(get_settings().reminder_check_interval_seconds or 300))
        _stop_event.wait(interval)


def start_reminder_scheduler() -> None:
    global _thread
    settings = get_settings()
    if not settings.reminders_enabled:
        logger.info("Promemoria automatici disattivati (REMINDERS_ENABLED=false)")
        return
    if _thread is not None and _thread.is_alive():
        return
    _stop_event.clear()
    _thread = threading.Thread(target=_loop, name="reminder-scheduler", daemon=True)
    _thread.start()
    logger.info(
        "Scheduler promemoria avviato: %s ore prima, controllo ogni %s secondi",
        settings.reminder_hours_before,
        settings.reminder_check_interval_seconds,
    )


def stop_reminder_scheduler() -> None:
    global _thread
    _stop_event.set()
    thread = _thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=5)
    _thread = None
