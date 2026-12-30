-- Schema iniziale del bot di prenotazione (PostgreSQL).
-- L'applicazione crea le tabelle all'avvio tramite SQLAlchemy;
-- questo file documenta lo schema e può essere applicato a mano se serve.

CREATE TABLE IF NOT EXISTS services (
    id SERIAL PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    short_name VARCHAR(24) NOT NULL,
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
    description VARCHAR(240) NOT NULL DEFAULT '',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS working_hours (
    id SERIAL PRIMARY KEY,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    CHECK (end_time > start_time)
);

CREATE TABLE IF NOT EXISTS appointments (
    id SERIAL PRIMARY KEY,
    phone VARCHAR(32) NOT NULL,
    client_name VARCHAR(120) NOT NULL,
    service_id INTEGER REFERENCES services(id) ON DELETE SET NULL,
    service_name VARCHAR(120) NOT NULL DEFAULT '',
    start_at TIMESTAMPTZ NOT NULL,
    end_at TIMESTAMPTZ NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'confirmed',
    notes TEXT NOT NULL DEFAULT '',
    reminder_sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (end_at > start_at),
    CHECK (status IN ('confirmed', 'cancelled'))
);

CREATE INDEX IF NOT EXISTS ix_appointments_phone ON appointments (phone);
CREATE INDEX IF NOT EXISTS ix_appointments_start_at ON appointments (start_at);
CREATE INDEX IF NOT EXISTS ix_appointments_status ON appointments (status);

CREATE TABLE IF NOT EXISTS reminder_logs (
    id SERIAL PRIMARY KEY,
    appointment_id INTEGER NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    trigger VARCHAR(32) NOT NULL,
    channel VARCHAR(32) NOT NULL,
    outcome VARCHAR(16) NOT NULL,
    error_detail TEXT NOT NULL DEFAULT '',
    provider_message_id VARCHAR(128) NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS ix_reminder_logs_appointment_id ON reminder_logs (appointment_id);

CREATE TABLE IF NOT EXISTS conversations (
    phone VARCHAR(32) PRIMARY KEY,
    profile_name VARCHAR(120) NOT NULL DEFAULT '',
    client_name VARCHAR(120) NOT NULL DEFAULT '',
    state VARCHAR(40) NOT NULL DEFAULT 'idle',
    state_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    handover_active BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS messages (
    id SERIAL PRIMARY KEY,
    phone VARCHAR(32) NOT NULL,
    direction VARCHAR(16) NOT NULL,
    sender VARCHAR(16) NOT NULL,
    wa_message_id VARCHAR(128),
    message_type VARCHAR(24) NOT NULL DEFAULT 'text',
    body TEXT NOT NULL DEFAULT '',
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (direction IN ('inbound', 'outbound')),
    CHECK (sender IN ('client', 'bot', 'operator'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_messages_wa_message_id
    ON messages (wa_message_id)
    WHERE wa_message_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_messages_phone_created ON messages (phone, created_at);
