"""
Script di prova con dati sintetici per verificare la privacy.
Simula una conversazione WhatsApp completa senza usare dati reali.
"""
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# Configura l'ambiente per il test
import tempfile

# Usa un file SQLite temporaneo
tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
tmp_db.close()

os.environ["WHATSAPP_MODE"] = "demo"
os.environ["PRIVACY_MINIMAL_DB"] = "true"
os.environ["PRIVACY_HASH_PEPPER"] = "test-pepper-123"
os.environ["GOOGLE_CALENDAR_ENABLED"] = "false"
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db.name}"
os.environ["REMINDERS_ENABLED"] = "false"
os.environ["MIN_NOTICE_MINUTES"] = "0"
os.environ["SLOT_STEP_MINUTES"] = "30"
os.environ["BOOKING_HORIZON_DAYS"] = "30"

sys.path.insert(0, os.path.dirname(__file__))

from app.database import Base, configure_engine, SessionLocal
from app.seed import seed_if_empty
from app.models import Appointment, Conversation, Message, Service
from app.scheduling.booking import create_appointment
from app.config import get_settings

ROME = ZoneInfo("Europe/Rome")

# Dati sintetici
TEST_PHONE = "393331110001"  # Numero fittizio
TEST_NAME = "Maria Rossi"     # Nome fittizio


def main():
    print("=" * 60)
    print("TEST PRIVACY CON DATI SINTETICI")
    print("=" * 60)
    print()

    # Configura database
    print("1. Configurazione database...")
    import app.database as database
    database.configure_engine(os.environ["DATABASE_URL"])
    Base.metadata.create_all(bind=database.engine)
    db = database.SessionLocal()
    seed_if_empty(db)
    print(f"   ✓ Database creato: {tmp_db.name}")
    print("   ✓ Dati seed inseriti")
    print()

    # Ottieni un servizio
    print("2. Preparazione servizio...")
    service = db.query(Service).filter(Service.active == True).first()
    if not service:
        print("   ✗ Nessun servizio attivo trovato")
        return
    print(f"   ✓ Servizio: {service.name} ({service.duration_minutes} min)")
    print()

    # Crea appuntamento con dati sintetici
    print("3. Creazione appuntamento...")
    start_at = datetime.now(ROME) + timedelta(days=1, hours=2)
    start_at = start_at.replace(hour=10, minute=0, second=0, microsecond=0)

    try:
        appointment = create_appointment(
            db,
            phone=TEST_PHONE,
            client_name=TEST_NAME,
            service_id=service.id,
            start_at=start_at,
            notes="Nota敏感的: allergia al lattice",
        )
        print(f"   ✓ Appuntamento creato (ID: {appointment.id})")
    except Exception as e:
        print(f"   ✗ Errore: {e}")
        return
    print()

    # Verifica cosa è salvato sul DB
    print("4. Verifica dati salvati sul DB...")
    print("   --- Contenuto Appointment ---")
    print(f"   phone: {appointment.phone}")
    print(f"   phone_hash: {appointment.phone_hash}")
    print(f"   display_code: {appointment.display_code}")
    print(f"   client_name: {appointment.client_name}")
    print(f"   notes: {appointment.notes}")
    print()

    # Controlla privacy
    print("5. Verifica privacy...")
    checks = []
    
    # Il numero non deve essere in chiaro
    if TEST_PHONE in str(appointment.phone):
        checks.append(("❌", f"Numero in chiaro nel campo phone: {appointment.phone}"))
    else:
        checks.append(("✓", "Numero telefoni hashato correttamente"))
    
    # Il nome non deve essere in chiaro
    if TEST_NAME in str(appointment.client_name):
        checks.append(("❌", f"Nome in chiaro: {appointment.client_name}"))
    else:
        checks.append(("✓", "Nome cliente nascosto (usando codice anonimo)"))
    
    # Le note non devono essere salvate
    if appointment.notes:
        checks.append(("❌", f"Note salvate: {appointment.notes}"))
    else:
        checks.append(("✓", "Note non salvate (privacy mode)"))
    
    # Display code deve essere anonimo
    if not appointment.display_code.startswith("Cliente #"):
        checks.append(("❌", f"Display code non anonimo: {appointment.display_code}"))
    else:
        checks.append(("✓", f"Display code anonimo: {appointment.display_code}"))
    
    print()
    for icon, msg in checks:
        print(f"   {icon} {msg}")
    print()

    # Mostra riepilogo
    print("=" * 60)
    print("RIEPILOGO TEST")
    print("=" * 60)
    all_passed = all(icon == "✓" for icon, _ in checks)
    if all_passed:
        print("✓ TUTTI I TEST PASSATI - Privacy funzionante correttamente")
    else:
        print("❌ ALCUNI TEST FALLITI")
    print()
    print("Dati sintetici usati:")
    print(f"  - Telefono: {TEST_PHONE} (fittizio)")
    print(f"  - Nome: {TEST_NAME} (fittizio)")
    print(f"  - Servizio: {service.name}")
    print(f"  - Data: {start_at.strftime('%d/%m/%Y %H:%M')}")
    print()
    print("Nota: Google Calendar è DISATTIVATO per questo test.")
    print("Il software è pronto per essere configurato con Google Calendar in futuro.")

    db.close()


if __name__ == "__main__":
    main()
