import json
import logging
from datetime import datetime
from pathlib import Path

import httpx

from app.calendar.types import BusyInterval, CalendarError, CalendarEvent
from app.config import Settings
from app.timeutils import ensure_aware

logger = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/calendar"]
TOKEN_URI = "https://oauth2.googleapis.com/token"
API_ROOT = "https://www.googleapis.com/calendar/v3"


class GoogleCalendarClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._token: str | None = None

    def _service_account_info(self) -> dict:
        if self.settings.google_service_account_json:
            try:
                return json.loads(self.settings.google_service_account_json)
            except json.JSONDecodeError as exc:
                raise CalendarError("GOOGLE_SERVICE_ACCOUNT_JSON non è un JSON valido.") from exc
        path = self.settings.google_service_account_file
        if not path:
            raise CalendarError("Configura GOOGLE_SERVICE_ACCOUNT_FILE o GOOGLE_SERVICE_ACCOUNT_JSON.")
        file_path = Path(path)
        if not file_path.is_file():
            raise CalendarError("File del Service Account Google non trovato.")
        return json.loads(file_path.read_text(encoding="utf-8"))

    def _access_token(self) -> str:
        try:
            from google.auth.transport.requests import Request
            from google.oauth2 import service_account
        except ImportError as exc:
            raise CalendarError("Libreria google-auth non installata.") from exc
        try:
            credentials = service_account.Credentials.from_service_account_info(
                self._service_account_info(),
                scopes=SCOPES,
            )
            credentials.refresh(Request())
        except CalendarError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Autenticazione Google Calendar non riuscita")
            raise CalendarError("Autenticazione Google Calendar non riuscita.") from exc
        if not credentials.token:
            raise CalendarError("Token Google Calendar mancante.")
        return credentials.token

    def _request(self, method: str, path: str, **kwargs) -> dict:
        calendar_id = self.settings.google_calendar_id
        if not calendar_id:
            raise CalendarError("GOOGLE_CALENDAR_ID non configurato.")
        url = f"{API_ROOT}{path}".replace("{calendarId}", calendar_id)
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        try:
            with httpx.Client(timeout=20.0) as client:
                response = client.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            logger.warning("Errore di rete verso Google Calendar")
            raise CalendarError("Google Calendar non raggiungibile.") from exc
        if response.status_code >= 400:
            logger.warning("Google Calendar ha risposto con stato %s", response.status_code)
            raise CalendarError("Google Calendar ha rifiutato la richiesta.")
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def list_events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        page_token: str | None = None
        while True:
            params = {
                "timeMin": ensure_aware(start).isoformat(),
                "timeMax": ensure_aware(end).isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
                "timeZone": self.settings.timezone,
            }
            if page_token:
                params["pageToken"] = page_token
            data = self._request("GET", "/calendars/{calendarId}/events", params=params)
            for item in data.get("items") or []:
                if item.get("status") == "cancelled":
                    continue
                start_raw = (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date")
                end_raw = (item.get("end") or {}).get("dateTime") or (item.get("end") or {}).get("date")
                if not start_raw or not end_raw:
                    continue
                events.append(
                    CalendarEvent(
                        event_id=item.get("id") or "",
                        summary=str(item.get("summary") or ""),
                        description=str(item.get("description") or ""),
                        start=ensure_aware(datetime.fromisoformat(start_raw.replace("Z", "+00:00"))),
                        end=ensure_aware(datetime.fromisoformat(end_raw.replace("Z", "+00:00"))),
                        status=str(item.get("status") or "confirmed"),
                    )
                )
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return events

    def busy_intervals(self, start: datetime, end: datetime) -> list[BusyInterval]:
        return [
            BusyInterval(start=item.start, end=item.end, event_id=item.event_id)
            for item in self.list_events(start, end)
        ]

    def create_event(
        self,
        *,
        summary: str,
        description: str,
        start: datetime,
        end: datetime,
        phone: str = "",
    ) -> str:
        body: dict = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": ensure_aware(start).isoformat(), "timeZone": self.settings.timezone},
            "end": {"dateTime": ensure_aware(end).isoformat(), "timeZone": self.settings.timezone},
        }
        if phone:
            body["extendedProperties"] = {"private": {"client_phone": phone}}
        data = self._request("POST", "/calendars/{calendarId}/events", json=body)
        event_id = data.get("id")
        if not event_id:
            raise CalendarError("Google Calendar non ha restituito l'ID evento.")
        return event_id

    def get_event(self, event_id: str) -> dict:
        data = self._request("GET", f"/calendars/{{calendarId}}/events/{event_id}")
        if not data or data.get("status") == "cancelled":
            raise CalendarError("Evento Google Calendar non trovato.")
        return data

    def update_event(
        self,
        event_id: str,
        *,
        start: datetime,
        end: datetime,
        summary: str | None = None,
        description: str | None = None,
        phone: str | None = None,
    ) -> None:
        body: dict = {
            "start": {"dateTime": ensure_aware(start).isoformat(), "timeZone": self.settings.timezone},
            "end": {"dateTime": ensure_aware(end).isoformat(), "timeZone": self.settings.timezone},
        }
        if summary:
            body["summary"] = summary
        if description is not None:
            body["description"] = description
        if phone is not None:
            body["extendedProperties"] = {"private": {"client_phone": phone}}
        self._request("PATCH", f"/calendars/{{calendarId}}/events/{event_id}", json=body)

    def delete_event(self, event_id: str) -> None:
        try:
            self._request("DELETE", f"/calendars/{{calendarId}}/events/{event_id}")
        except CalendarError:
            # Se l'evento è già stato cancellato a mano, l'annullamento locale può comunque proseguire.
            logger.warning("Cancellazione evento Google Calendar non riuscita")
            raise
