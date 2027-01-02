from datetime import datetime, time
from typing import Any

from pydantic import BaseModel, Field


class ServiceIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    short_name: str = Field(min_length=1, max_length=24)
    duration_minutes: int = Field(gt=0, le=240)
    description: str = Field(default="", max_length=240)
    active: bool = True


class ServiceOut(ServiceIn):
    id: int

    model_config = {"from_attributes": True}


class WorkingHourIn(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time


class WorkingHourOut(WorkingHourIn):
    id: int

    model_config = {"from_attributes": True}


class AppointmentCreate(BaseModel):
    phone: str
    client_name: str = Field(min_length=2, max_length=120)
    service_id: int
    start_at: datetime
    notes: str = ""


class AppointmentUpdate(BaseModel):
    phone: str | None = None
    client_name: str | None = Field(default=None, min_length=2, max_length=120)
    service_id: int | None = None
    start_at: datetime | None = None
    notes: str | None = None


class AppointmentOut(BaseModel):
    id: int
    phone: str
    client_name: str
    display_code: str = ""
    lookup_id: str = ""
    google_event_id: str | None = None
    service_id: int | None = None
    service_name: str
    duration_minutes: int
    start_at: datetime
    end_at: datetime
    status: str
    notes: str
    reminder_sent_at: datetime | None = None
    reminder_trigger_at: datetime | None = None
    reminder_scheduled_at: datetime | None = None
    reminder_retry_at: datetime | None = None
    reminder_status: str = ""
    reminder_logs: list["ReminderLogOut"] = []

    model_config = {"from_attributes": True}


class ReminderLogOut(BaseModel):
    id: int
    appointment_id: int
    attempted_at: datetime
    trigger: str
    channel: str
    outcome: str
    error_detail: str = ""
    provider_message_id: str = ""
    delivery_status: str = ""
    error_code: str = ""

    model_config = {"from_attributes": True}


class ReminderSendOut(BaseModel):
    appointment: AppointmentOut
    log: ReminderLogOut
    message: str


class SlotOut(BaseModel):
    start_at: datetime
    end_at: datetime
    label: str


class OccupiedIntervalOut(BaseModel):
    start_at: datetime
    end_at: datetime
    label: str
    kind: str
    appointment_id: int | None = None


class FreeIntervalOut(BaseModel):
    start_at: datetime
    end_at: datetime
    label: str
    fits_duration: bool


class WorkingWindowOut(BaseModel):
    start: str
    end: str


class AvailabilityCheckOut(BaseModel):
    start_at: datetime
    end_at: datetime
    available: bool
    outside_hours: bool
    in_past: bool
    message: str
    warnings: list[str] = []
    conflicts: list[OccupiedIntervalOut] = []


class AvailabilityOut(BaseModel):
    day: str
    service_id: int
    duration_minutes: int
    working_hours: list[WorkingWindowOut]
    occupied: list[OccupiedIntervalOut]
    free: list[FreeIntervalOut]
    check: AvailabilityCheckOut | None = None


class ConversationOut(BaseModel):
    phone: str
    lookup_id: str = ""
    display_code: str = ""
    profile_name: str
    client_name: str
    state: str
    handover_active: bool
    updated_at: datetime
    last_message: str = ""

    model_config = {"from_attributes": True}


class MessageOut(BaseModel):
    id: int
    phone: str
    direction: str
    sender: str
    message_type: str
    body: str
    payload: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class DemoInboundIn(BaseModel):
    phone: str
    text: str | None = None
    interactive_id: str | None = None
    interactive_title: str | None = None
    profile_name: str | None = None


class OperatorMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class HandoverIn(BaseModel):
    active: bool


class SettingsOut(BaseModel):
    studio_name: str
    timezone: str
    whatsapp_mode: str
    booking_horizon_days: int
    slot_step_minutes: int
    privacy_minimal_db: bool = True
    google_calendar_enabled: bool = False
    reminders_enabled: bool = True
    reminder_hours_before: int = 20
    demo_contact_name: str = ""
    demo_contact_phone: str = ""
    insecure_defaults: bool = False


class DemoContactOut(BaseModel):
    phone: str
    name: str = ""
    label: str = ""


class DemoSessionOut(BaseModel):
    lookup_id: str
    display_code: str
    handover_active: bool
    privacy_minimal_db: bool


AppointmentOut.model_rebuild()
ReminderSendOut.model_rebuild()


class ReminderRunOut(BaseModel):
    sent: int
    skipped: int
    failed: int
    hours_before: int
    include_tomorrow: bool = False
