from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.config import get_settings
from app.privacy import display_code_for_hash, hash_phone, looks_like_hash, privacy_enabled


def _columns(engine: Engine, table: str) -> set[str]:
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def ensure_schema(engine: Engine) -> None:
    """Aggiunge colonne privacy/calendar e allarga le chiavi telefono sui DB già creati."""
    statements: list[str] = []

    # Migration per tabella users: aggiungi nome/cognome se mancanti
    user_cols = _columns(engine, "users")
    if user_cols:
        if "nome" not in user_cols:
            statements.append("ALTER TABLE users ADD COLUMN nome VARCHAR(100) DEFAULT ''")
        if "cognome" not in user_cols:
            statements.append("ALTER TABLE users ADD COLUMN cognome VARCHAR(100) DEFAULT ''")

    appointment_cols = _columns(engine, "appointments")
    if appointment_cols:
        if "phone_hash" not in appointment_cols:
            statements.append("ALTER TABLE appointments ADD COLUMN phone_hash VARCHAR(64) DEFAULT ''")
        if "display_code" not in appointment_cols:
            statements.append("ALTER TABLE appointments ADD COLUMN display_code VARCHAR(32) DEFAULT ''")
        if "google_event_id" not in appointment_cols:
            statements.append("ALTER TABLE appointments ADD COLUMN google_event_id VARCHAR(128)")
        if "service_name" not in appointment_cols:
            statements.append("ALTER TABLE appointments ADD COLUMN service_name VARCHAR(120) DEFAULT ''")
        if "reminder_sent_at" not in appointment_cols:
            if engine.dialect.name == "postgresql":
                statements.append("ALTER TABLE appointments ADD COLUMN reminder_sent_at TIMESTAMPTZ")
            else:
                statements.append("ALTER TABLE appointments ADD COLUMN reminder_sent_at DATETIME")
    _ensure_reminder_logs_table(engine)
    _ensure_reminder_log_delivery_columns(engine)
    _ensure_user_sessions_table(engine)
    conversation_cols = _columns(engine, "conversations")
    if conversation_cols:
        if "phone_hash" not in conversation_cols:
            statements.append("ALTER TABLE conversations ADD COLUMN phone_hash VARCHAR(64) DEFAULT ''")
        if "display_code" not in conversation_cols:
            statements.append("ALTER TABLE conversations ADD COLUMN display_code VARCHAR(32) DEFAULT ''")

    if engine.dialect.name == "postgresql":
        statements.extend(
            [
                "ALTER TABLE appointments ALTER COLUMN phone TYPE VARCHAR(80)",
                "ALTER TABLE conversations ALTER COLUMN phone TYPE VARCHAR(80)",
                "ALTER TABLE messages ALTER COLUMN phone TYPE VARCHAR(80)",
            ]
        )

    if statements:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

    _relax_appointment_service_fk(engine)
    _backfill_appointment_service_names(engine)

    if privacy_enabled():
        _anonymize_existing_rows(engine)


def _ensure_user_sessions_table(engine: Engine) -> None:
    """Crea le sessioni di accesso sui database già esistenti."""
    inspector = inspect(engine)
    if "user_sessions" in inspector.get_table_names():
        return
    if engine.dialect.name == "postgresql":
        statement = """
        CREATE TABLE IF NOT EXISTS user_sessions (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    else:
        statement = """
        CREATE TABLE IF NOT EXISTS user_sessions (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            created_at DATETIME NOT NULL
        )
        """
    with engine.begin() as connection:
        connection.execute(text(statement))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_user_sessions_user_id ON user_sessions (user_id)"))


def _ensure_reminder_logs_table(engine: Engine) -> None:
    """Crea lo storico invii promemoria sui database già esistenti."""
    inspector = inspect(engine)
    if "reminder_logs" in inspector.get_table_names():
        return
    if engine.dialect.name == "postgresql":
        statement = """
        CREATE TABLE IF NOT EXISTS reminder_logs (
            id SERIAL PRIMARY KEY,
            appointment_id INTEGER NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
            attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            trigger VARCHAR(32) NOT NULL,
            channel VARCHAR(32) NOT NULL,
            outcome VARCHAR(16) NOT NULL,
            error_detail TEXT NOT NULL DEFAULT '',
            provider_message_id VARCHAR(128) NOT NULL DEFAULT ''
        )
        """
    else:
        statement = """
        CREATE TABLE IF NOT EXISTS reminder_logs (
            id INTEGER PRIMARY KEY,
            appointment_id INTEGER NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
            attempted_at DATETIME NOT NULL,
            trigger VARCHAR(32) NOT NULL,
            channel VARCHAR(32) NOT NULL,
            outcome VARCHAR(16) NOT NULL,
            error_detail TEXT NOT NULL DEFAULT '',
            provider_message_id VARCHAR(128) NOT NULL DEFAULT ''
        )
        """
    with engine.begin() as connection:
        connection.execute(text(statement))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_reminder_logs_appointment_id ON reminder_logs (appointment_id)"))


def _ensure_reminder_log_delivery_columns(engine: Engine) -> None:
    """Aggiunge l'esito di consegna Twilio sui database già creati."""
    columns = _columns(engine, "reminder_logs")
    if not columns:
        return
    statements: list[str] = []
    if "delivery_status" not in columns:
        statements.append("ALTER TABLE reminder_logs ADD COLUMN delivery_status VARCHAR(24) DEFAULT ''")
    if "error_code" not in columns:
        statements.append("ALTER TABLE reminder_logs ADD COLUMN error_code VARCHAR(16) DEFAULT ''")
    if "delivery_checked_at" not in columns:
        if engine.dialect.name == "postgresql":
            statements.append("ALTER TABLE reminder_logs ADD COLUMN delivery_checked_at TIMESTAMPTZ")
        else:
            statements.append("ALTER TABLE reminder_logs ADD COLUMN delivery_checked_at DATETIME")
    if not statements:
        return
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def _relax_appointment_service_fk(engine: Engine) -> None:
    """Rende service_id nullable e usa ON DELETE SET NULL, così un servizio eliminato non blocca lo storico."""
    appointment_cols = _columns(engine, "appointments")
    if not appointment_cols or "service_id" not in appointment_cols:
        return
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE appointments ALTER COLUMN service_id DROP NOT NULL"))
        connection.execute(text("ALTER TABLE appointments DROP CONSTRAINT IF EXISTS appointments_service_id_fkey"))
        connection.execute(
            text(
                "ALTER TABLE appointments ADD CONSTRAINT appointments_service_id_fkey "
                "FOREIGN KEY (service_id) REFERENCES services(id) ON DELETE SET NULL"
            )
        )


def _backfill_appointment_service_names(engine: Engine) -> None:
    appointment_cols = _columns(engine, "appointments")
    if "service_name" not in appointment_cols:
        return
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE appointments SET service_name = ("
                "SELECT name FROM services WHERE services.id = appointments.service_id"
                ") WHERE (service_name IS NULL OR service_name = '') AND service_id IS NOT NULL"
            )
        )


def _anonymize_existing_rows(engine: Engine) -> None:
    """Sostituisce eventuali telefoni/nomi in chiaro già presenti con hash e codice anonimo."""
    settings = get_settings()
    if not settings.privacy_hash_pepper:
        return
    with engine.begin() as connection:
        conversations = connection.execute(text("SELECT phone FROM conversations")).fetchall()
        for (phone,) in conversations:
            if not phone or looks_like_hash(phone):
                continue
            digest = hash_phone(phone)
            display = display_code_for_hash(digest)
            connection.execute(
                text(
                    "UPDATE conversations SET phone = :digest, phone_hash = :digest, "
                    "display_code = :display, client_name = :display, profile_name = '' "
                    "WHERE phone = :phone"
                ),
                {"digest": digest, "display": display, "phone": phone},
            )
            connection.execute(
                text(
                    "UPDATE messages SET phone = :digest, body = '[contenuto rimosso per privacy]' "
                    "WHERE phone = :phone"
                ),
                {"digest": digest, "phone": phone},
            )
            connection.execute(
                text(
                    "UPDATE appointments SET phone = :digest, phone_hash = :digest, "
                    "display_code = :display, client_name = :display, notes = '' "
                    "WHERE phone = :phone"
                ),
                {"digest": digest, "display": display, "phone": phone},
            )
        appointments = connection.execute(text("SELECT id, phone, client_name FROM appointments")).fetchall()
        for appointment_id, phone, client_name in appointments:
            if phone and looks_like_hash(phone) and (client_name or "").startswith("Cliente #"):
                continue
            if phone and not looks_like_hash(phone):
                digest = hash_phone(phone)
                display = display_code_for_hash(digest)
                connection.execute(
                    text(
                        "UPDATE appointments SET phone = :digest, phone_hash = :digest, "
                        "display_code = :display, client_name = :display, notes = '' WHERE id = :id"
                    ),
                    {"digest": digest, "display": display, "id": appointment_id},
                )
        if engine.dialect.name == "postgresql":
            connection.execute(text("UPDATE messages SET body = '[contenuto rimosso per privacy]', payload = '{}'::json"))
        else:
            connection.execute(text("UPDATE messages SET body = '[contenuto rimosso per privacy]', payload = '{}'"))
