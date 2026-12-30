from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    studio_name: str = "Studio di Riflessologia"
    timezone: str = "Europe/Rome"
    cors_origins: str = "http://localhost:8080,http://127.0.0.1:8080,http://localhost:5173"
    database_url: str = "sqlite:///./scheduler.db"

    whatsapp_mode: str = "demo"
    meta_verify_token: str = "riflessologia-verify-token"
    meta_access_token: str = ""
    meta_phone_number_id: str = ""
    meta_app_secret: str = ""
    graph_api_version: str = "v22.0"

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = "whatsapp:+14155238886"
    twilio_webhook_url: str = ""
    twilio_reminder_content_sid: str = ""
    twilio_reminder_content_variables: str = '{"1":"date","2":"time"}'

    slot_step_minutes: int = 10
    booking_horizon_days: int = 14
    min_notice_minutes: int = 60

    privacy_minimal_db: bool = True
    privacy_hash_pepper: str = "cambia-questo-pepper-in-produzione"

    google_calendar_enabled: bool = False
    google_calendar_id: str = ""
    google_service_account_file: str = ""
    google_service_account_json: str = ""
    google_calendar_adapter: str = "google"

    reminders_enabled: bool = True
    reminder_hours_before: int = Field(default=20, ge=1, le=23)
    # Non più usato: i promemoria partono con un timer per appuntamento. Resta accettato per compatibilità.
    reminder_check_interval_seconds: int = Field(default=300, ge=30, le=86400)
    whatsapp_reminder_template_name: str = ""
    whatsapp_reminder_template_lang: str = "it"

    calendar_link_enabled: bool = True
    public_base_url: str = ""
    studio_address: str = ""
    calendar_alert_hours_before: int = Field(default=24, ge=0, le=168)
    calendar_link_secret: str = ""

    demo_contact_name: str = ""
    demo_contact_phone: str = ""

    @field_validator(
        "whatsapp_reminder_template_name",
        "whatsapp_reminder_template_lang",
        "public_base_url",
        "studio_address",
        "calendar_link_secret",
        "twilio_reminder_content_sid",
        "twilio_reminder_content_variables",
        "demo_contact_name",
        "demo_contact_phone",
        mode="before",
    )
    @classmethod
    def _strip_optional_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def mode(self) -> str:
        return self.whatsapp_mode.strip().lower()

    @property
    def is_cloud_api(self) -> bool:
        return self.mode == "cloud_api"

    @property
    def is_twilio_sandbox(self) -> bool:
        return self.mode == "twilio_sandbox"


@lru_cache
def get_settings() -> Settings:
    return Settings()
