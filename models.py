import uuid
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.types import TypeDecorator, Text

from crypto import encrypt_value, decrypt_value

db = SQLAlchemy()


class EncryptedString(TypeDecorator):
    """A string column that's transparently encrypted at rest (Fernet, see
    crypto.py) and decrypted on read. Backed by TEXT rather than a sized
    VARCHAR -- Fernet tokens run considerably longer than their plaintext
    (base64-encoded version byte + timestamp + IV + padded ciphertext +
    HMAC), so a fixed-size column risks truncation errors as data grows.

    Used for visitor_name, phone_number, and vehicle_number on Visit --
    see the "Data encryption" section of the README for what this does
    and doesn't protect against, the key-management requirements, and the
    important caveat that SQL-level substring search (ILIKE) no longer
    works on these columns, since Fernet ciphertext isn't substring-
    matchable; the visitor-name search on the History page filters in
    Python after decryption instead (see the admin() view in app.py)."""
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt_value(value)

    def process_result_value(self, value, dialect):
        return decrypt_value(value)


visit_areas = db.Table(
    "visit_areas",
    db.Column("visit_id", db.Integer, db.ForeignKey("visits.id"), primary_key=True),
    db.Column("area_id", db.Integer, db.ForeignKey("areas.id"), primary_key=True),
)


class Settings(db.Model):
    """Single-row table for global app settings. Use get_settings() in
    app.py rather than querying this directly, to get lazy-create-with-
    defaults behavior."""
    __tablename__ = "settings"

    id = db.Column(db.Integer, primary_key=True)
    # How many days of visitor data (including photos) to keep before
    # automatic purge. See purge_old_visitor_data() in app.py.
    data_retention_days = db.Column(db.Integer, nullable=False, default=30)


class Plant(db.Model):
    __tablename__ = "plants"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    cards = db.relationship("Card", back_populates="plant")
    visits = db.relationship("Visit", back_populates="plant")
    areas = db.relationship("Area", back_populates="plant")


class Area(db.Model):
    __tablename__ = "areas"
    __table_args__ = (
        db.UniqueConstraint("plant_id", "name", name="uq_area_plant_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    plant_id = db.Column(db.Integer, db.ForeignKey("plants.id"), nullable=False)
    plant = db.relationship("Plant", back_populates="areas")

    name = db.Column(db.String(120), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    visits = db.relationship("Visit", secondary=visit_areas, back_populates="areas")


class Card(db.Model):
    __tablename__ = "cards"
    __table_args__ = (
        db.UniqueConstraint("plant_id", "card_number", name="uq_card_plant_number"),
    )

    id = db.Column(db.Integer, primary_key=True)
    plant_id = db.Column(db.Integer, db.ForeignKey("plants.id"), nullable=False)
    plant = db.relationship("Plant", back_populates="cards")

    card_number = db.Column(db.String(50), nullable=False)
    # available | issued | retired | lost
    status = db.Column(db.String(20), nullable=False, default="available")
    notes = db.Column(db.String(255))
    # Plain text, not encrypted -- this names whoever at the plant is
    # responsible for the physical card (e.g. "Security desk", "Reception"),
    # not a visitor, so it isn't visitor PII under the same protection as
    # Visit.visitor_name/phone_number/vehicle_number.
    custodian_name = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    visits = db.relationship("Visit", back_populates="card")

    def to_dict(self):
        return {
            "id": self.id,
            "plant_id": self.plant_id,
            "card_number": self.card_number,
            "status": self.status,
            "notes": self.notes,
            "custodian_name": self.custodian_name,
        }


class Visit(db.Model):
    __tablename__ = "visits"

    id = db.Column(db.Integer, primary_key=True)
    plant_id = db.Column(db.Integer, db.ForeignKey("plants.id"), nullable=False)
    plant = db.relationship("Plant", back_populates="visits")

    visitor_name = db.Column(EncryptedString, nullable=False)
    phone_number = db.Column(EncryptedString)
    vehicle_number = db.Column(EncryptedString)
    company = db.Column(db.String(120))
    host = db.Column(db.String(120))
    purpose = db.Column(db.String(255))
    photo_filename = db.Column(db.String(255))
    # Smaller, server-generated copy of photo_filename (see
    # generate_thumbnail() in app.py) used in table listings (History,
    # Check Out, Kiosk) so those pages don't have to download and decrypt
    # a full-resolution photo per row just to show a 44x44 preview. Same
    # encrypt-at-rest treatment as the full photo. Nullable so visits from
    # before this feature was added just fall back to the full photo.
    photo_thumb_filename = db.Column(db.String(255))

    card_id = db.Column(db.Integer, db.ForeignKey("cards.id"), nullable=True)
    card = db.relationship("Card", back_populates="visits")

    areas = db.relationship("Area", secondary=visit_areas, back_populates="visits")

    check_in_time = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    check_out_time = db.Column(db.DateTime, nullable=True)

    # checked_in | checked_out
    status = db.Column(db.String(20), nullable=False, default="checked_in")

    def to_dict(self):
        return {
            "id": self.id,
            "plant": self.plant.name if self.plant else None,
            "visitor_name": self.visitor_name,
            "phone_number": self.phone_number,
            "vehicle_number": self.vehicle_number,
            "company": self.company,
            "host": self.host,
            "purpose": self.purpose,
            "photo_filename": self.photo_filename,
            "photo_thumb_filename": self.photo_thumb_filename,
            "card_number": self.card.card_number if self.card else None,
            "areas": [a.name for a in self.areas],
            "check_in_time": self.check_in_time.isoformat() if self.check_in_time else None,
            "check_out_time": self.check_out_time.isoformat() if self.check_out_time else None,
            "status": self.status,
        }


class Event(db.Model):
    """A seminar/event that visitors can pre-register for ahead of time.
    Scoped to a single plant -- pre-registration doesn't span plants, same
    as everything else in this app. `token` is the public, unguessable
    part of the self-service registration link
    (/register/<token>), generated once and never reused."""
    __tablename__ = "events"

    id = db.Column(db.Integer, primary_key=True)
    plant_id = db.Column(db.Integer, db.ForeignKey("plants.id"), nullable=False)
    plant = db.relationship("Plant")

    name = db.Column(db.String(200), nullable=False)
    event_date = db.Column(db.Date, nullable=False)
    host = db.Column(db.String(120))
    token = db.Column(db.String(64), unique=True, nullable=False, default=lambda: uuid.uuid4().hex)
    # Registration stays open until an admin closes it -- there's no
    # automatic cutoff by event_date, since walk-up pre-registration on the
    # day itself is a normal case, not an edge case.
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    registrations = db.relationship(
        "PreRegistration", back_populates="event", cascade="all, delete-orphan"
    )


class PreRegistration(db.Model):
    """One attendee's seminar pre-registration. Kept as its own table
    rather than an early Visit row, because a pre-registration isn't a
    visit yet -- no photo, no card, not on-site -- and must never show up
    in "who's currently checked in" or history until the person actually
    arrives and is checked in through the normal flow (see /checkin in
    app.py), at which point visit_id links the two rows together.

    `token` is this specific registrant's own code (distinct from the
    event's registration-link token), embedded as a QR code on their
    printable confirmation page and scanned at the check-in desk to look
    the record up and pre-fill the check-in form."""
    __tablename__ = "pre_registrations"

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False)
    event = db.relationship("Event", back_populates="registrations")

    visitor_name = db.Column(EncryptedString, nullable=False)
    company = db.Column(db.String(120))
    phone_number = db.Column(EncryptedString)

    token = db.Column(db.String(64), unique=True, nullable=False, default=lambda: uuid.uuid4().hex)

    # pending | checked_in | no_show
    status = db.Column(db.String(20), nullable=False, default="pending")
    visit_id = db.Column(db.Integer, db.ForeignKey("visits.id"), nullable=True)
    visit = db.relationship("Visit")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
