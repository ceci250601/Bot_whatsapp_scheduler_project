"""Promemoria event-driven: un timer per ogni appuntamento, senza polling."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Appointment
from app.timeutils import ensure_aware, now_local

logger = logging.getLogger(__name__)

RETRY_DELAY = timedelta(minutes=3)

_lock = threading.RLock()
_jobs: dict[int, datetime] = {}
_retry_counts: dict[int, int] = {}
_wakeup = threading.Event()
_stop_event = threading.Event()
_thread: threading.Thread | None = None


def reminder_trigger_at(start_at: datetime) -> datetime:
    settings = get_settings()
    return ensure_aware(start_at) - timedelta(hours=settings.reminder_hours_before)


def scheduled_jobs() -> dict[int, datetime]:
    with _lock:
        return dict(_jobs)


def _reminders():
    from app import reminders

    return reminders


def _session():
    from app.database import SessionLocal

    return SessionLocal()


def reminder_plan(appointment: Appointment, *, now: datetime | None = None) -> tuple[datetime | None, str]:
    settings = get_settings()
    if not settings.reminders_enabled:
        return None, "disabled"
    if appointment.status != "confirmed":
        return None, "none"
    if appointment.reminder_sent_at is not None:
        return reminder_trigger_at(appointment.start_at), "sent"
    current = ensure_aware(now or now_local())
    start_at = ensure_aware(appointment.start_at)
    if start_at <= current:
        return None, "none"
    trigger = reminder_trigger_at(start_at)
    retry_at = reminder_retry_at(appointment.id)
    if retry_at is not None:
        return trigger, "failed"
    if trigger <= current:
        return trigger, "due_now"
    return trigger, "scheduled"


def reminder_retry_at(appointment_id: int) -> datetime | None:
    with _lock:
        if _retry_counts.get(appointment_id, 0) < 1:
            return None
        retry_at = _jobs.get(appointment_id)
    return ensure_aware(retry_at) if retry_at is not None else None


def reminder_api_status(
    appointment: Appointment,
    *,
    now: datetime | None = None,
) -> dict[str, datetime | str | None]:
    """Stato reale del promemoria dopo l'eventuale invio immediato."""
    settings = get_settings()
    sent_at = ensure_aware(appointment.reminder_sent_at) if appointment.reminder_sent_at else None
    scheduled_at = None
    retry_at = None
    trigger = None
    if appointment.status == "confirmed":
        trigger = reminder_trigger_at(appointment.start_at)

    if not settings.reminders_enabled:
        status = "disabled"
    elif sent_at is not None:
        status = "sent"
        scheduled_at = trigger
    elif appointment.status != "confirmed":
        status = "none"
    else:
        current = ensure_aware(now or now_local())
        start_at = ensure_aware(appointment.start_at)
        retry_at = reminder_retry_at(appointment.id)
        job_at = scheduled_jobs().get(appointment.id)
        if retry_at is not None:
            status = "failed"
            scheduled_at = trigger
        elif start_at <= current:
            status = "none"
        elif job_at is not None and trigger is not None and ensure_aware(job_at) == trigger:
            status = "scheduled"
            scheduled_at = trigger
        elif trigger is not None and trigger > current:
            status = "scheduled"
            scheduled_at = trigger
        else:
            # Invio immediato già tentato: saltato o fallito senza altro retry.
            status = "failed"
            scheduled_at = trigger
            retry_at = None
    return {
        "reminder_status": status,
        "reminder_trigger_at": trigger if status != "disabled" else None,
        "reminder_scheduled_at": scheduled_at,
        "reminder_sent_at": sent_at,
        "reminder_retry_at": retry_at,
    }


def cancel_reminder_job(appointment_id: int) -> None:
    with _lock:
        removed = _jobs.pop(appointment_id, None)
        _retry_counts.pop(appointment_id, None)
    if removed is not None:
        logger.info("Timer promemoria rimosso per appuntamento %s", appointment_id)
    _wakeup.set()


def _store_job(appointment_id: int, trigger_at: datetime) -> None:
    with _lock:
        _jobs[appointment_id] = ensure_aware(trigger_at)
    logger.info(
        "Promemoria programmato per appuntamento %s alle %s",
        appointment_id,
        ensure_aware(trigger_at).isoformat(),
    )
    _wakeup.set()


def _send_now(db: Session, appointment: Appointment, *, now: datetime, retry: bool) -> str:
    outcome = _reminders().send_one_reminder(
        db,
        appointment,
        now=now,
        trigger="retry" if retry else "automatico",
    )
    if outcome == "sent":
        cancel_reminder_job(appointment.id)
        logger.info("Promemoria inviato subito per appuntamento %s", appointment.id)
        return outcome
    if outcome == "failed" and not retry:
        retry_at = now + RETRY_DELAY
        with _lock:
            _retry_counts[appointment.id] = 1
        _store_job(appointment.id, retry_at)
        logger.warning(
            "Invio promemoria fallito per appuntamento %s: nuovo tentativo alle %s",
            appointment.id,
            retry_at.isoformat(),
        )
        return outcome
    if outcome == "failed":
        cancel_reminder_job(appointment.id)
        logger.error(
            "Invio promemoria fallito di nuovo per appuntamento %s: nessun altro tentativo automatico",
            appointment.id,
        )
        return outcome
    if outcome == "skipped":
        cancel_reminder_job(appointment.id)
        logger.warning("Promemoria saltato per appuntamento %s", appointment.id)
    return outcome


def schedule_reminder_for_appointment(
    appointment: Appointment,
    *,
    db: Session | None = None,
    now: datetime | None = None,
) -> str:
    settings = get_settings()
    if not settings.reminders_enabled:
        cancel_reminder_job(appointment.id)
        return "disabled"
    current = ensure_aware(now or now_local())
    if not _reminders().reminder_is_eligible(appointment, now=current):
        cancel_reminder_job(appointment.id)
        return "ignored"

    trigger = reminder_trigger_at(appointment.start_at)
    with _lock:
        _retry_counts.pop(appointment.id, None)
    # Non inviare mai il promemoria subito alla creazione dell'appuntamento.
    # Anche se il trigger è già passato, programma il job: il thread scheduler
    # lo eseguirà al prossimo tick (max ~1 secondo). Se l'appuntamento è già
    # passato o troppo vicino, reminder_is_eligible restituirà False al tick.
    _store_job(appointment.id, min(trigger, current))
    return "scheduled"


def rebuild_reminder_jobs(db: Session | None = None, *, now: datetime | None = None) -> int:
    settings = get_settings()
    with _lock:
        _jobs.clear()
        _retry_counts.clear()
    if not settings.reminders_enabled:
        return 0

    current = ensure_aware(now or now_local())
    owns_session = db is None
    session = db or _session()
    scheduled = 0
    sent_now = 0
    try:
        rows = (
            session.query(Appointment)
            .filter(
                Appointment.status == "confirmed",
                Appointment.reminder_sent_at.is_(None),
                Appointment.start_at > current,
            )
            .order_by(Appointment.start_at)
            .all()
        )
        for appointment in rows:
            outcome = schedule_reminder_for_appointment(appointment, db=session, now=current)
            if outcome == "scheduled":
                scheduled += 1
            elif outcome == "sent":
                sent_now += 1
        logger.info(
            "Promemoria ricostruiti all'avvio: %s job programmati, %s inviati subito",
            scheduled,
            sent_now,
        )
        return scheduled
    finally:
        if owns_session:
            session.close()
        _wakeup.set()


def _fire_due_jobs() -> None:
    current = now_local()
    due_ids: list[int] = []
    with _lock:
        for appointment_id, trigger_at in list(_jobs.items()):
            if ensure_aware(trigger_at) <= current:
                due_ids.append(appointment_id)
                _jobs.pop(appointment_id, None)
    for appointment_id in due_ids:
        db = _session()
        try:
            appointment = db.get(Appointment, appointment_id)
            if appointment is None:
                continue
            retry = _retry_counts.get(appointment_id, 0) >= 1
            if retry:
                _send_now(db, appointment, now=current, retry=True)
            else:
                schedule_reminder_for_appointment(appointment, db=db, now=current)
        except Exception:  # noqa: BLE001
            logger.exception("Esecuzione timer promemoria non riuscita per appuntamento %s", appointment_id)
        finally:
            db.close()


def _next_wait_seconds() -> float | None:
    current = now_local()
    with _lock:
        future = [ensure_aware(trigger) for trigger in _jobs.values() if ensure_aware(trigger) > current]
        due_now = any(ensure_aware(trigger) <= current for trigger in _jobs.values())
    if due_now:
        return 0.0
    if not future:
        return None
    delay = (min(future) - current).total_seconds()
    return max(0.05, delay)


def _loop() -> None:
    while not _stop_event.is_set():
        _fire_due_jobs()
        if _stop_event.is_set():
            break
        wait_seconds = _next_wait_seconds()
        _wakeup.clear()
        if wait_seconds is None:
            _wakeup.wait()
        else:
            _wakeup.wait(timeout=wait_seconds)


def start_reminder_scheduler() -> None:
    global _thread
    settings = get_settings()
    if not settings.reminders_enabled:
        logger.info("Promemoria automatici disattivati (REMINDERS_ENABLED=false)")
        return
    if _thread is not None and _thread.is_alive():
        return
    _stop_event.clear()
    scheduled = rebuild_reminder_jobs()
    _thread = threading.Thread(target=_loop, name="reminder-scheduler", daemon=True)
    _thread.start()
    logger.info(
        "Scheduler promemoria avviato: %s job programmati, %s ore prima, senza polling",
        scheduled,
        settings.reminder_hours_before,
    )


def stop_reminder_scheduler() -> None:
    global _thread
    _stop_event.set()
    _wakeup.set()
    thread = _thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=5)
    _thread = None
    with _lock:
        _jobs.clear()
        _retry_counts.clear()
    logger.info("Scheduler promemoria arrestato")


def reset_reminder_scheduler() -> None:
    """Pulisce job e thread: usato dai test."""
    stop_reminder_scheduler()
    _stop_event.clear()
