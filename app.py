import base64
import io
import logging
import os
import re
import shutil
import uuid
from datetime import datetime, timedelta
from logging.handlers import TimedRotatingFileHandler

import qrcode
from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, g, Response, abort, jsonify
)
from flask_migrate import Migrate
from PIL import Image
from werkzeug.utils import safe_join

import config
from models import db, Card, Visit, Plant, Area, Settings, Event, PreRegistration
from crypto import (
    validate_encryption_key, encrypt_value, is_encrypted,
    encrypt_bytes, decrypt_bytes, is_encrypted_bytes,
)

app = Flask(__name__)
app.config.from_object(config)

db.init_app(app)
migrate = Migrate(app, db)

os.makedirs(config.PHOTO_DIR, exist_ok=True)


def configure_logging(flask_app):
    """Logs to config.LOG_DIR (default ../visitor-system_logs, a sibling
    of the app folder), rotated daily, kept for LOG_RETENTION_DAYS. Also
    logs to the console so `python app.py` still shows activity in the
    terminal, and so output reaches journald when run under systemd (the
    provided visitor-system.service already captures stdout/stderr).
    Business events (check-ins, checkouts, card/area changes) are logged
    explicitly at INFO throughout the routes below; unhandled errors are
    logged automatically by Flask's own exception handling once a handler
    is attached to app.logger, which happens here."""
    os.makedirs(config.LOG_DIR, exist_ok=True)
    log_path = os.path.join(config.LOG_DIR, "visitor-system.log")

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S"
    )

    file_handler = TimedRotatingFileHandler(
        log_path, when="midnight", backupCount=config.LOG_RETENTION_DAYS, encoding="utf-8"
    )
    file_handler.suffix = "%Y-%m-%d"
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)

    flask_app.logger.setLevel(logging.INFO)
    flask_app.logger.addHandler(file_handler)
    flask_app.logger.addHandler(console_handler)

    # Accessing app.logger above (the setLevel call) is itself what
    # triggers Flask to lazily attach its own default stderr handler if
    # none existed yet at that moment -- which is unavoidably "before" the
    # addHandler calls just above. Remove it now that ours are in place,
    # so console output isn't duplicated in Flask's own bare format
    # alongside ours.
    from flask.logging import default_handler as flask_default_handler
    if flask_default_handler in flask_app.logger.handlers:
        flask_app.logger.removeHandler(flask_default_handler)

    # Also route Werkzeug's per-request access log (host/path/status,
    # logged by the Flask dev server on every request) into the same file.
    werkzeug_logger = logging.getLogger("werkzeug")
    werkzeug_logger.addHandler(file_handler)
    werkzeug_logger.addHandler(console_handler)


configure_logging(app)


def format_elapsed(visit):
    """Human-readable elapsed time between check-in and check-out (or now,
    if the visitor hasn't checked out yet)."""
    if not visit.check_in_time:
        return "-"
    end = visit.check_out_time or datetime.utcnow()
    delta = end - visit.check_in_time
    total_minutes = int(delta.total_seconds() // 60)
    if total_minutes < 0:
        total_minutes = 0
    days, rem = divmod(total_minutes, 1440)
    hours, minutes = divmod(rem, 60)

    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    suffix = "" if visit.check_out_time else " (ongoing)"
    return " ".join(parts) + suffix


app.jinja_env.globals["format_elapsed"] = format_elapsed


def utc_iso(dt):
    """ISO 8601 string with an explicit UTC 'Z' suffix, for timestamps
    rendered client-side in the browser's own timezone (see
    static/js/local_time.js). All datetimes in this app are stored naive
    but represent UTC (via datetime.utcnow()), so the 'Z' is appended
    rather than relying on tzinfo being set."""
    if not dt:
        return ""
    return dt.isoformat() + "Z"


app.jinja_env.globals["utc_iso"] = utc_iso


# ---------- helpers ----------

# Square side length, in pixels, of a generated photo thumbnail -- large
# enough to still look sharp at up to ~2x the 44px CSS display size (see
# .thumb in style.css) on a retina screen, small enough that table pages
# load far faster than downloading/decrypting each visitor's full-res
# capture just to show a tiny preview.
THUMBNAIL_SIZE = 160


def generate_thumbnail(image_bytes, size=THUMBNAIL_SIZE):
    """Center-crop to square and resize, returning PNG bytes. Center-
    cropping (rather than squashing) keeps faces centered and undistorted
    for the passport-style captures this app takes."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def save_photo(data_url):
    """Decode a data:image/png;base64,... string from the webcam capture,
    encrypt it (see crypto.py -- same DATA_ENCRYPTION_KEY as the encrypted
    database fields), and save it to the photos folder, along with a
    smaller server-generated thumbnail (see generate_thumbnail() above),
    encrypted the same way. Both files on disk are Fernet ciphertext, not
    viewable PNGs -- they're decrypted again on the way out in the
    photos() route below. Returns (photo_filename, thumb_filename); either
    can be None (photo_filename only if decoding failed; thumb_filename
    alone if thumbnail generation failed, in which case callers/templates
    fall back to the full photo)."""
    if not data_url or "," not in data_url:
        return None, None
    header, encoded = data_url.split(",", 1)
    try:
        image_bytes = base64.b64decode(encoded)
    except Exception:
        return None, None

    filename = f"{uuid.uuid4().hex}.png"
    path = os.path.join(config.PHOTO_DIR, filename)
    with open(path, "wb") as f:
        f.write(encrypt_bytes(image_bytes))

    thumb_filename = None
    try:
        thumb_bytes = generate_thumbnail(image_bytes)
        thumb_filename = f"{uuid.uuid4().hex}_thumb.png"
        thumb_path = os.path.join(config.PHOTO_DIR, thumb_filename)
        with open(thumb_path, "wb") as f:
            f.write(encrypt_bytes(thumb_bytes))
    except Exception as e:
        app.logger.warning("Thumbnail generation failed, falling back to full photo: %s", e)
        thumb_filename = None

    return filename, thumb_filename


def sanitize_phone(raw):
    """Strip brackets, hyphens, plus signs, and spaces from a phone number
    and cap it at 15 characters. Mirrors static/js/validation.js, which
    rejects submission client-side before this ever runs as a fallback."""
    if not raw:
        return ""
    cleaned = re.sub(r"[()\-+\s]", "", raw)
    return cleaned.strip()[:15]


# Disk is checked against these thresholds (percent used) whenever a new
# photo is about to be saved. If usage is already over PURGE_THRESHOLD, the
# oldest stored visitor photos are deleted (file + DB reference) until usage
# drops to PURGE_TARGET or there are no more photos left to remove.
PURGE_THRESHOLD_PERCENT = 80.0
PURGE_TARGET_PERCENT = 70.0


def disk_usage_percent(path):
    total, used, free = shutil.disk_usage(path)
    if total == 0:
        return 0.0
    return (used / total) * 100.0


def purge_old_photos_if_disk_full():
    """If the disk holding the photo folder is over PURGE_THRESHOLD_PERCENT
    full, delete the oldest visitor photos (oldest check-in first, across
    all plants) until usage falls back to PURGE_TARGET_PERCENT or there are
    no more photos to remove. The visit record itself is kept; only the
    photo file and its filename reference are cleared."""
    try:
        usage = disk_usage_percent(config.PHOTO_DIR)
    except OSError:
        return

    if usage <= PURGE_THRESHOLD_PERCENT:
        return

    app.logger.warning(
        "Disk usage at %.1f%% (over %.0f%% threshold) -- purging oldest visitor photos "
        "until usage drops to %.0f%% or none remain.",
        usage, PURGE_THRESHOLD_PERCENT, PURGE_TARGET_PERCENT,
    )

    candidates = (
        Visit.query.filter(Visit.photo_filename.isnot(None))
        .order_by(Visit.check_in_time.asc())
        .all()
    )

    purged_count = 0
    for visit in candidates:
        for fname in (visit.photo_filename, visit.photo_thumb_filename):
            if not fname:
                continue
            file_path = os.path.join(config.PHOTO_DIR, fname)
            try:
                if os.path.exists(file_path):
                    os.remove(file_path)
            except OSError:
                pass
        visit.photo_filename = None
        visit.photo_thumb_filename = None
        db.session.commit()
        purged_count += 1

        try:
            usage = disk_usage_percent(config.PHOTO_DIR)
        except OSError:
            break
        if usage <= PURGE_TARGET_PERCENT:
            break

    app.logger.warning(
        "Disk-space photo purge finished: removed %d photo(s), usage now %.1f%%.",
        purged_count, usage,
    )


def pending_preregs_for_plant(plant_id):
    """Pending (not yet checked in) seminar pre-registrations across all
    active events at this plant, for the check-in form's pre-registration
    lookup (type-to-search + QR scan -- see static/js/prereg_select.js,
    mirroring the existing card-picker pattern). Scoped to active events
    only, same reasoning as available_cards: no point offering a match
    against a closed-out event."""
    rows = (
        PreRegistration.query.join(Event)
        .filter(
            Event.plant_id == plant_id,
            Event.active.is_(True),
            PreRegistration.status == "pending",
        )
        .order_by(PreRegistration.visitor_name)
        .all()
    )
    return [
        {
            "id": p.id,
            "token": p.token,
            "visitor_name": p.visitor_name,
            "company": p.company or "",
            "host": p.event.host or "",
            "event_name": p.event.name,
        }
        for p in rows
    ]


def get_settings():
    """Fetch the single global Settings row, creating it with defaults
    (30-day retention) on first use if it doesn't exist yet."""
    settings = Settings.query.get(1)
    if settings is None:
        settings = Settings(id=1, data_retention_days=30)
        db.session.add(settings)
        db.session.commit()
    return settings


def purge_old_visitor_data():
    """Deletes visitor data older than the configured retention period
    (Settings.data_retention_days, default 30) -- including each purged
    visit's photo file. Only applies to visits that have been checked
    out; a visit still marked checked_in is never auto-purged regardless
    of age, since deleting it out from under someone still on-site (or
    silently freeing their still-issued card) would be unsafe. A visit
    that was checked in but never checked out (a forgotten/stuck session)
    is a data-quality issue for staff to resolve manually, not something
    this purge touches.

    The whole Visit row is deleted (name, phone, company, host, purpose,
    photo, and its access-area associations) -- this is a full purge, not
    an anonymization; there is no partial/soft-delete option."""
    settings = get_settings()
    cutoff = datetime.utcnow() - timedelta(days=settings.data_retention_days)

    old_visits = Visit.query.filter(
        Visit.status == "checked_out",
        Visit.check_out_time.isnot(None),
        Visit.check_out_time < cutoff,
    ).all()

    if not old_visits:
        return

    purged_count = 0
    for visit in old_visits:
        for fname in (visit.photo_filename, visit.photo_thumb_filename):
            if not fname:
                continue
            file_path = os.path.join(config.PHOTO_DIR, fname)
            try:
                if os.path.exists(file_path):
                    os.remove(file_path)
            except OSError:
                pass
        db.session.delete(visit)
        purged_count += 1

    db.session.commit()
    app.logger.info(
        "Data retention purge: removed %d visit record(s) older than %d day(s) (cutoff %s).",
        purged_count, settings.data_retention_days, cutoff.isoformat(),
    )


@app.cli.command("purge-old-data")
def purge_old_data_command():
    """Manually trigger the data retention purge. Run with:
    flask --app app.py purge-old-data
    Intended to be run on a schedule (e.g. a daily cron job) rather than
    relying solely on it being triggered opportunistically at check-in --
    see "Data retention" in the README."""
    with app.app_context():
        purge_old_visitor_data()
    print("Data retention purge complete.")


@app.cli.command("encrypt-existing-data")
def encrypt_existing_data_command():
    """One-time migration: encrypts any visitor_name/phone_number/
    vehicle_number values in the visits table left over as plaintext from
    before field-level encryption was added (see crypto.py / "Data
    encryption" in the README). Reads and writes raw column values via
    direct SQL rather than through the ORM, specifically to avoid the
    ORM's automatic decrypt-on-read choking on old plaintext data.

    Safe to run more than once: each row is checked first, and already-
    encrypted rows are left untouched -- so it's fine to re-run after an
    interruption, or just periodically as a safety net. Run with:
        flask --app app.py encrypt-existing-data
    """
    from sqlalchemy import text

    with app.app_context():
        rows = db.session.execute(
            text("SELECT id, visitor_name, phone_number, vehicle_number FROM visits")
        ).fetchall()

        updated = 0
        skipped = 0
        for visit_id, raw_name, raw_phone, raw_vehicle in rows:
            name_needs_it = not is_encrypted(raw_name)
            phone_needs_it = not is_encrypted(raw_phone)
            vehicle_needs_it = not is_encrypted(raw_vehicle)

            if not name_needs_it and not phone_needs_it and not vehicle_needs_it:
                skipped += 1
                continue

            new_name = encrypt_value(raw_name) if name_needs_it else raw_name
            new_phone = encrypt_value(raw_phone) if phone_needs_it else raw_phone
            new_vehicle = encrypt_value(raw_vehicle) if vehicle_needs_it else raw_vehicle

            db.session.execute(
                text(
                    "UPDATE visits SET visitor_name = :name, phone_number = :phone, "
                    "vehicle_number = :vehicle WHERE id = :id"
                ),
                {"name": new_name, "phone": new_phone, "vehicle": new_vehicle, "id": visit_id},
            )
            updated += 1

        db.session.commit()

    print(f"Encrypted {updated} row(s); {skipped} row(s) were already encrypted (skipped).")


@app.cli.command("encrypt-existing-photos")
def encrypt_existing_photos_command():
    """One-time migration: encrypts any photo files on disk left over as
    plaintext PNGs from before photo encryption was added (see crypto.py /
    "Data encryption" in the README). Overwrites each file in place with
    its encrypted bytes.

    Safe to run more than once: each file is checked first, and already-
    encrypted files are left untouched -- so it's fine to re-run after an
    interruption, or just periodically as a safety net. Run with:
        flask --app app.py encrypt-existing-photos
    """
    with app.app_context():
        visits_with_photos = Visit.query.filter(Visit.photo_filename.isnot(None)).all()

        updated = 0
        skipped = 0
        missing = 0
        for visit in visits_with_photos:
            path = os.path.join(config.PHOTO_DIR, visit.photo_filename)
            if not os.path.exists(path):
                missing += 1
                continue

            with open(path, "rb") as f:
                raw = f.read()

            if is_encrypted_bytes(raw):
                skipped += 1
                continue

            with open(path, "wb") as f:
                f.write(encrypt_bytes(raw))
            updated += 1

    print(
        f"Encrypted {updated} photo file(s); {skipped} already encrypted (skipped); "
        f"{missing} referenced file(s) missing on disk."
    )


@app.before_request
def load_current_plant():
    """Make the currently-selected plant available on `g` for every view,
    and send the user to the plant picker if none is selected yet (or the
    one they had picked no longer exists)."""
    g.current_plant = None
    g.all_plants = []

    # These must work independently of database connectivity: /health/db
    # is literally what detects a DB outage, and static/photo files don't
    # need plant context at all. Skipping the plant lookup for them means
    # a DB outage doesn't ALSO take down CSS/JS/photo serving -- which
    # matters because if it did, the health-check banner script itself
    # (static/js/db_health.js) couldn't load on a fresh page visit during
    # an outage, and someone reloading mid-outage would see a bare 500
    # error instead of a working page shell with the warning banner.
    no_plant_lookup = {"health_db", "static", "photos"}
    if request.endpoint in no_plant_lookup:
        return

    g.all_plants = Plant.query.order_by(Plant.name).all()

    plant_id = session.get("plant_id")
    if plant_id:
        g.current_plant = Plant.query.get(plant_id)

    # Endpoints that must stay reachable without a plant selected. The
    # register/confirmation pair is public-facing (an attendee's own
    # phone or laptop, with no session plant at all) and gets its plant
    # from the event the token belongs to, not from `session`.
    exempt = {"select_plant", "set_plant", "register", "registration_confirmation"}
    if request.endpoint in exempt:
        return

    if g.current_plant is None:
        return redirect(url_for("select_plant"))


@app.context_processor
def inject_plant_context():
    return {
        "current_plant": g.get("current_plant"),
        "all_plants": g.get("all_plants", []),
        "app_version": config.APP_VERSION,
        "build_date": config.BUILD_DATE,
    }


@app.route("/health/db")
def health_db():
    """Lightweight liveness check for the database connection, polled
    client-side (see static/js/db_health.js) so a lost DB connection shows
    a banner automatically without anyone needing to reload the page or
    run a query themselves. Deliberately does the simplest possible query
    (SELECT 1) rather than touching any real table, so this stays fast and
    doesn't depend on any particular table/migration state -- it's purely
    "can we talk to Postgres at all" and correctly returns 503 the moment
    Postgres is unreachable."""
    from sqlalchemy import text

    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "version": config.APP_VERSION, "build_date": config.BUILD_DATE}), 200
    except Exception as e:
        app.logger.error("DB health check failed: %s", e)
        try:
            db.session.rollback()
        except Exception:
            pass
        return jsonify({
            "status": "error", "version": config.APP_VERSION, "build_date": config.BUILD_DATE,
            "message": "Database unavailable",
        }), 503


# ---------- plant selection ----------

@app.route("/select-plant", methods=["GET", "POST"])
def select_plant():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name:
            existing = Plant.query.filter_by(name=name).first()
            if existing:
                flash(f"Plant '{name}' already exists.", "error")
            else:
                db.session.add(Plant(name=name))
                db.session.commit()
                app.logger.info("Plant created: '%s'", name)
                flash(f"Plant '{name}' added.", "success")
        return redirect(url_for("select_plant"))

    plants = Plant.query.order_by(Plant.name).all()
    return render_template("select_plant.html", plants=plants)


@app.route("/set-plant/<int:plant_id>")
def set_plant(plant_id):
    plant = Plant.query.get_or_404(plant_id)
    session["plant_id"] = plant.id
    flash(f"Switched to {plant.name}.", "success")
    return redirect(url_for("checkin"))


# ---------- routes ----------

@app.route("/")
def index():
    return redirect(url_for("checkin"))


@app.route("/checkin", methods=["GET", "POST"])
def checkin():
    plant = g.current_plant
    redirect_to = request.values.get("redirect_to", "checkin")
    redirect_endpoint = "kiosk" if redirect_to == "kiosk" else "checkin"

    if request.method == "POST":
        visitor_name = request.form.get("visitor_name", "").strip()
        company = request.form.get("company", "").strip()
        phone_number = sanitize_phone(request.form.get("phone_number", ""))
        vehicle_number = request.form.get("vehicle_number", "").strip()
        host = request.form.get("host", "").strip()
        purpose = request.form.get("purpose", "").strip()
        photo_data = request.form.get("photo_data", "")
        card_id = request.form.get("card_id", "").strip()
        area_ids = request.form.getlist("area_ids")
        prereg_id = request.form.get("prereg_id", "").strip()

        if not visitor_name:
            flash("Visitor name is required.", "error")
            return redirect(url_for(redirect_endpoint))

        if not card_id:
            app.logger.warning("Check-in rejected at %s: no card selected", plant.name)
            flash("Please select the card number being issued.", "error")
            return redirect(url_for(redirect_endpoint))

        card = Card.query.filter_by(id=card_id, plant_id=plant.id).first()
        if card is None or card.status != "available":
            app.logger.warning(
                "Check-in rejected at %s: card_id=%s not available (visitor '%s')",
                plant.name, card_id, visitor_name,
            )
            flash("That card is no longer available. Please pick another.", "error")
            return redirect(url_for(redirect_endpoint))

        selected_areas = []
        if area_ids:
            selected_areas = Area.query.filter(
                Area.id.in_(area_ids), Area.plant_id == plant.id
            ).all()

        # A pre-registration is an optional accelerator, not a requirement
        # -- if the id is missing, stale, or from another plant's event, we
        # just proceed as an ordinary walk-in rather than blocking check-in
        # over it.
        prereg = None
        if prereg_id:
            prereg = (
                PreRegistration.query.join(Event)
                .filter(PreRegistration.id == prereg_id, Event.plant_id == plant.id,
                        PreRegistration.status == "pending")
                .first()
            )
            if prereg is None:
                app.logger.warning(
                    "Check-in at %s: pre-registration id=%s not found/pending; "
                    "continuing as a regular check-in (visitor '%s')",
                    plant.name, prereg_id, visitor_name,
                )

        purge_old_photos_if_disk_full()
        purge_old_visitor_data()

        photo_filename, photo_thumb_filename = save_photo(photo_data)
        if photo_filename is None:
            app.logger.warning(
                "Check-in rejected at %s: photo capture failed (visitor '%s')",
                plant.name, visitor_name,
            )
            flash("Could not capture a photo. Please try again.", "error")
            return redirect(url_for(redirect_endpoint))

        visit = Visit(
            plant_id=plant.id,
            visitor_name=visitor_name,
            phone_number=phone_number,
            vehicle_number=vehicle_number,
            company=company,
            host=host,
            purpose=purpose,
            photo_filename=photo_filename,
            photo_thumb_filename=photo_thumb_filename,
            card_id=card.id,
            areas=selected_areas,
            check_in_time=datetime.utcnow(),
            status="checked_in",
        )
        card.status = "issued"
        db.session.add(visit)
        db.session.flush()  # assigns visit.id, needed below before commit

        if prereg is not None:
            prereg.status = "checked_in"
            prereg.visit_id = visit.id

        db.session.commit()

        area_names = ", ".join(a.name for a in selected_areas) or "-"
        app.logger.info(
            "Checked in '%s' at %s: card=%s, host=%s, company=%s, areas=[%s]%s",
            visitor_name, plant.name, card.card_number, host or "-", company or "-", area_names,
            f", pre-registration #{prereg.id} matched" if prereg is not None else "",
        )
        flash(f"Checked in. Card {card.card_number} issued to {visitor_name}.", "success")
        return redirect(url_for(redirect_endpoint))

    available_cards = (
        Card.query.filter_by(plant_id=plant.id, status="available")
        .order_by(Card.card_number)
        .all()
    )
    available_cards_json = [
        {"id": c.id, "card_number": c.card_number} for c in available_cards
    ]
    available_areas = (
        Area.query.filter_by(plant_id=plant.id, active=True)
        .order_by(Area.name)
        .all()
    )
    settings = get_settings()
    return render_template(
        "checkin.html",
        available_cards=available_cards,
        available_cards_json=available_cards_json,
        available_areas=available_areas,
        available_preregs_json=pending_preregs_for_plant(plant.id),
        data_retention_days=settings.data_retention_days,
        redirect_to="checkin",
    )


@app.route("/checkout")
def checkout():
    active_visits = (
        Visit.query.filter_by(plant_id=g.current_plant.id, status="checked_in")
        .order_by(Visit.check_in_time.desc())
        .all()
    )
    return render_template("checkout.html", visits=active_visits, redirect_to="checkout")


@app.route("/checkout/<int:visit_id>", methods=["POST"])
def do_checkout(visit_id):
    redirect_to = request.values.get("redirect_to", "checkout")
    redirect_endpoint = "kiosk" if redirect_to == "kiosk" else "checkout"

    visit = Visit.query.filter_by(id=visit_id, plant_id=g.current_plant.id).first_or_404()
    if visit.status == "checked_in":
        visit.status = "checked_out"
        visit.check_out_time = datetime.utcnow()
        if visit.card:
            visit.card.status = "available"
        db.session.commit()
        app.logger.info(
            "Checked out '%s' at %s: card=%s returned",
            visit.visitor_name, g.current_plant.name, visit.card.card_number if visit.card else "-",
        )
        flash(f"{visit.visitor_name} checked out. Card {visit.card.card_number if visit.card else ''} returned.", "success")
    return redirect(url_for(redirect_endpoint))


@app.route("/photos/<path:filename>")
def photos(filename):
    """Serves a visitor photo, decrypting it first -- the file on disk is
    Fernet ciphertext (see save_photo()), not a directly-servable image,
    so this can't just be send_from_directory() the way it used to be.
    decrypt_bytes() falls back to returning the raw file unchanged if it
    isn't a valid Fernet token, so a legacy plaintext photo (saved before
    photo encryption was added, not yet migrated via
    `flask encrypt-existing-photos`) still displays correctly instead of
    erroring."""
    path = safe_join(config.PHOTO_DIR, filename)
    if path is None or not os.path.isfile(path):
        abort(404)

    try:
        with open(path, "rb") as f:
            raw = f.read()
    except PermissionError:
        # Almost always means photos/ (or this specific file) got its
        # ownership reset to root by a redeploy step that extracted/copied
        # files as root without re-chowning afterward -- see "Photo
        # encryption" / deployment troubleshooting in the README. Logged
        # explicitly here (rather than letting a bare PermissionError
        # traceback speak for itself) since this exact failure mode has
        # come up more than once during this app's own deployment.
        app.logger.error(
            "Permission denied reading photo '%s' -- check ownership of %s "
            "(likely needs: sudo chown -R visitorapp:visitorapp %s)",
            filename, config.PHOTO_DIR, config.PHOTO_DIR,
        )
        abort(500)
    except OSError as e:
        app.logger.error("Could not read photo '%s': %s", filename, e)
        abort(500)

    image_bytes = decrypt_bytes(raw)
    return Response(
        image_bytes,
        mimetype="image/png",
        headers={"Cache-Control": "private, no-store"},
    )


@app.route("/admin")
def admin():
    q_name = request.args.get("name", "").strip()
    q_company = request.args.get("company", "").strip()
    q_host = request.args.get("host", "").strip()
    q_status = request.args.get("status", "").strip()
    q_from = request.args.get("date_from", "").strip()
    q_to = request.args.get("date_to", "").strip()

    query = Visit.query.filter_by(plant_id=g.current_plant.id)

    # visitor_name is encrypted at rest (see crypto.py / EncryptedString in
    # models.py), so it can't be matched with SQL ILIKE the way the other
    # text filters below are -- Fernet ciphertext isn't substring-matchable
    # in the database at all. Instead, when a name filter is given, the
    # other filters are still applied at the SQL level (cheap), but the
    # actual name match happens in Python after decrypting each candidate
    # row. DISPLAY_LIMIT rows are shown either way; OVERFETCH_LIMIT is how
    # many candidate rows get pulled from the DB before Python-side
    # filtering when a name search is active, so a name match that isn't
    # among the most recent DISPLAY_LIMIT rows overall can still be found.
    # This is fine at this app's scale (an internal kiosk tool, not
    # high-volume) but doesn't scale to a very large history table the way
    # a SQL-level ILIKE would -- if that becomes a problem, the options are
    # a searchable-but-not-reversible index (e.g. an HMAC of the lowercased
    # name for exact-match lookups only, losing partial-match search) or
    # moving to a DB extension like pgcrypto with server-side decryption.
    DISPLAY_LIMIT = 500
    OVERFETCH_LIMIT = 5000

    if q_company:
        query = query.filter(Visit.company.ilike(f"%{q_company}%"))
    if q_host:
        query = query.filter(Visit.host.ilike(f"%{q_host}%"))
    if q_status:
        query = query.filter(Visit.status == q_status)
    if q_from:
        try:
            d = datetime.strptime(q_from, "%Y-%m-%d")
            query = query.filter(Visit.check_in_time >= d)
        except ValueError:
            pass
    if q_to:
        try:
            d = datetime.strptime(q_to, "%Y-%m-%d")
            d = d.replace(hour=23, minute=59, second=59)
            query = query.filter(Visit.check_in_time <= d)
        except ValueError:
            pass

    query = query.order_by(Visit.check_in_time.desc())

    if q_name:
        candidates = query.limit(OVERFETCH_LIMIT).all()
        needle = q_name.lower()
        visits = [v for v in candidates if needle in (v.visitor_name or "").lower()][:DISPLAY_LIMIT]
    else:
        visits = query.limit(DISPLAY_LIMIT).all()

    return render_template(
        "admin.html",
        visits=visits,
        filters={
            "name": q_name, "company": q_company, "host": q_host,
            "status": q_status, "date_from": q_from, "date_to": q_to,
        },
    )


@app.route("/cards", methods=["GET", "POST"])
def cards():
    plant = g.current_plant

    if request.method == "POST":
        action = request.form.get("action")

        if action == "add":
            card_number = request.form.get("card_number", "").strip()
            custodian_name = request.form.get("custodian_name", "").strip()
            if card_number:
                existing = Card.query.filter_by(plant_id=plant.id, card_number=card_number).first()
                if existing:
                    flash(f"Card {card_number} already exists at {plant.name}.", "error")
                else:
                    db.session.add(Card(
                        plant_id=plant.id, card_number=card_number, status="available",
                        custodian_name=custodian_name or None,
                    ))
                    db.session.commit()
                    app.logger.info("Card added at %s: %s", plant.name, card_number)
                    flash(f"Card {card_number} added.", "success")

        elif action == "set_custodian":
            card_id = request.form.get("card_id")
            custodian_name = request.form.get("custodian_name", "").strip()
            card = Card.query.filter_by(id=card_id, plant_id=plant.id).first()
            if card:
                card.custodian_name = custodian_name or None
                db.session.commit()
                app.logger.info(
                    "Custodian set at %s for card %s: '%s'",
                    plant.name, card.card_number, custodian_name or "-",
                )
                flash(f"Custodian updated for card {card.card_number}.", "success")

        elif action == "retire":
            card_id = request.form.get("card_id")
            card = Card.query.filter_by(id=card_id, plant_id=plant.id).first()
            if card and card.status != "issued":
                card.status = "retired"
                db.session.commit()
                app.logger.info("Card retired at %s: %s", plant.name, card.card_number)
                flash(f"Card {card.card_number} retired.", "success")
            elif card:
                flash(f"Card {card.card_number} is currently issued; check it in first.", "error")

        elif action == "reactivate":
            card_id = request.form.get("card_id")
            card = Card.query.filter_by(id=card_id, plant_id=plant.id).first()
            if card and card.status == "retired":
                card.status = "available"
                db.session.commit()
                app.logger.info("Card reactivated at %s: %s", plant.name, card.card_number)
                flash(f"Card {card.card_number} reactivated.", "success")

        elif action == "lost":
            card_id = request.form.get("card_id")
            card = Card.query.filter_by(id=card_id, plant_id=plant.id).first()
            if card:
                card.status = "lost"
                db.session.commit()
                app.logger.warning("Card marked lost at %s: %s", plant.name, card.card_number)
                flash(f"Card {card.card_number} marked lost.", "success")

        return redirect(url_for("cards"))

    all_cards = Card.query.filter_by(plant_id=plant.id).order_by(Card.card_number).all()
    return render_template("cards.html", cards=all_cards)


@app.route("/areas", methods=["GET", "POST"])
def areas():
    plant = g.current_plant

    if request.method == "POST":
        action = request.form.get("action")

        if action == "add":
            name = request.form.get("name", "").strip()
            if name:
                existing = Area.query.filter_by(plant_id=plant.id, name=name).first()
                if existing:
                    flash(f"Area '{name}' already exists at {plant.name}.", "error")
                else:
                    db.session.add(Area(plant_id=plant.id, name=name, active=True))
                    db.session.commit()
                    app.logger.info("Area added at %s: '%s'", plant.name, name)
                    flash(f"Area '{name}' added.", "success")

        elif action == "deactivate":
            area_id = request.form.get("area_id")
            area = Area.query.filter_by(id=area_id, plant_id=plant.id).first()
            if area:
                area.active = False
                db.session.commit()
                app.logger.info("Area deactivated at %s: '%s'", plant.name, area.name)
                flash(f"Area '{area.name}' deactivated.", "success")

        elif action == "activate":
            area_id = request.form.get("area_id")
            area = Area.query.filter_by(id=area_id, plant_id=plant.id).first()
            if area:
                area.active = True
                db.session.commit()
                app.logger.info("Area reactivated at %s: '%s'", plant.name, area.name)
                flash(f"Area '{area.name}' reactivated.", "success")

        return redirect(url_for("areas"))

    all_areas = Area.query.filter_by(plant_id=plant.id).order_by(Area.name).all()
    return render_template("areas.html", areas=all_areas)


# ---------- seminar pre-registration ----------

def qr_data_uri(data):
    """A QR code encoding `data`, as a data: URI PNG -- embedded directly
    in the confirmation page's <img src>, no separate file or route
    needed. The registrant's token is encoded as plain text (not a URL):
    it's scanned back in by staff at the check-in desk using the same
    client-side matching approach as the existing card-number QR scan
    (see static/js/card_select.js / prereg_select.js), not by a phone
    camera following a link."""
    img = qrcode.make(data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


@app.route("/events", methods=["GET", "POST"])
def events():
    """Admin page (plant-scoped, same as Cards/Areas) to create seminar
    events and get each one's self-service pre-registration link, and to
    see each event's registrations with counts. Closing an event
    (action=close) stops it appearing in the check-in pre-registration
    lookup and on the public /register/<token> page, but doesn't delete
    its data -- registrations already made are kept."""
    plant = g.current_plant

    if request.method == "POST":
        action = request.form.get("action")

        if action == "create":
            name = request.form.get("name", "").strip()
            host = request.form.get("host", "").strip()
            raw_date = request.form.get("event_date", "").strip()
            event_date = None
            if raw_date:
                try:
                    event_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
                except ValueError:
                    event_date = None
            if not name or event_date is None:
                flash("Event name and a valid date are required.", "error")
            else:
                db.session.add(Event(plant_id=plant.id, name=name, event_date=event_date, host=host))
                db.session.commit()
                app.logger.info("Event created at %s: '%s' (%s)", plant.name, name, event_date)
                flash(f"Event '{name}' created. Share its registration link below.", "success")

        elif action == "close":
            event = Event.query.filter_by(id=request.form.get("event_id"), plant_id=plant.id).first()
            if event:
                event.active = False
                db.session.commit()
                flash(f"Registration closed for '{event.name}'.", "success")

        elif action == "reopen":
            event = Event.query.filter_by(id=request.form.get("event_id"), plant_id=plant.id).first()
            if event:
                event.active = True
                db.session.commit()
                flash(f"Registration reopened for '{event.name}'.", "success")

        elif action == "mark_no_show":
            prereg = (
                PreRegistration.query.join(Event)
                .filter(PreRegistration.id == request.form.get("prereg_id"), Event.plant_id == plant.id)
                .first()
            )
            if prereg and prereg.status == "pending":
                prereg.status = "no_show"
                db.session.commit()
                flash(f"{prereg.visitor_name} marked as a no-show.", "success")

        return redirect(url_for("events"))

    all_events = (
        Event.query.filter_by(plant_id=plant.id).order_by(Event.event_date.desc()).all()
    )
    return render_template("events.html", events=all_events)


@app.route("/register/<token>", methods=["GET", "POST"])
def register(token):
    """Public, unauthenticated self-service seminar pre-registration page.
    No plant has to be selected to reach this -- see the `exempt` set in
    load_current_plant() above -- the plant comes from the event the
    token belongs to, not from the visiting browser's session."""
    event = Event.query.filter_by(token=token, active=True).first_or_404()

    if request.method == "POST":
        visitor_name = request.form.get("visitor_name", "").strip()
        company = request.form.get("company", "").strip()
        phone_number = sanitize_phone(request.form.get("phone_number", ""))

        if not visitor_name:
            flash("Name is required.", "error")
            return render_template("register.html", event=event)

        prereg = PreRegistration(
            event_id=event.id, visitor_name=visitor_name, company=company, phone_number=phone_number,
        )
        db.session.add(prereg)
        db.session.commit()
        app.logger.info(
            "Pre-registered '%s' for event '%s' at %s", visitor_name, event.name, event.plant.name,
        )
        return redirect(url_for("registration_confirmation", token=prereg.token))

    return render_template("register.html", event=event)


@app.route("/register/confirmation/<token>")
def registration_confirmation(token):
    """Printable confirmation for a completed pre-registration, with a QR
    code the attendee brings (printed or on their phone) to the security
    post, so staff can scan it at /checkin instead of typing their details
    in by hand. Standalone page, same reasoning as templates/kiosk.html --
    no admin nav, nothing else reachable from it."""
    prereg = PreRegistration.query.filter_by(token=token).first_or_404()
    qr_uri = qr_data_uri(prereg.token)
    return render_template("register_confirmation.html", prereg=prereg, qr_uri=qr_uri)


@app.route("/kiosk")
def kiosk():
    """A locked-down, self-contained check-in/check-out page for the
    reception kiosk itself, deliberately separate from /checkin and
    /checkout. Unlike those, it does NOT extend the normal site layout
    (see templates/kiosk.html, which is standalone) -- there is no nav
    bar, and therefore no link anywhere on this page to History, Cards,
    Areas, or Switch Plant. Anyone using the physical kiosk can check
    visitors in and out, but has no way to browse other visitors' photos,
    phone numbers, or past visit history, and no way to reach card/area
    management, from this page.

    This is a UI-level restriction, not an authentication boundary --
    like the rest of this app, there's no login system, so a person who
    directly types /admin, /cards, etc. into the address bar can still
    reach them. It stops accidental/casual browsing from the kiosk
    itself, not a determined attempt to type in a different URL. If you
    need a harder boundary, that's a bigger change (e.g. real
    authentication, or serving the kiosk from a locked-down browser
    profile with the address bar disabled) -- ask if you want help with
    either.
    """
    plant = g.current_plant

    available_cards = (
        Card.query.filter_by(plant_id=plant.id, status="available")
        .order_by(Card.card_number)
        .all()
    )
    available_cards_json = [
        {"id": c.id, "card_number": c.card_number} for c in available_cards
    ]
    available_areas = (
        Area.query.filter_by(plant_id=plant.id, active=True)
        .order_by(Area.name)
        .all()
    )
    active_visits = (
        Visit.query.filter_by(plant_id=plant.id, status="checked_in")
        .order_by(Visit.check_in_time.desc())
        .all()
    )
    settings = get_settings()

    return render_template(
        "kiosk.html",
        available_cards=available_cards,
        available_cards_json=available_cards_json,
        available_areas=available_areas,
        available_preregs_json=pending_preregs_for_plant(plant.id),
        visits=active_visits,
        data_retention_days=settings.data_retention_days,
        redirect_to="kiosk",
    )


@app.route("/settings", methods=["GET", "POST"])
def settings_page():
    settings = get_settings()

    if request.method == "POST":
        raw_days = request.form.get("data_retention_days", "").strip()
        try:
            days = int(raw_days)
        except ValueError:
            days = None

        if days is None or days < 1:
            flash("Please enter a whole number of days, 1 or greater.", "error")
        else:
            old_value = settings.data_retention_days
            settings.data_retention_days = days
            db.session.commit()
            app.logger.info(
                "Data retention period changed: %d -> %d day(s)", old_value, days
            )
            flash(f"Data retention period updated to {days} day(s).", "success")
        return redirect(url_for("settings_page"))

    return render_template("settings.html", settings=settings)


# Table creation/updates are handled by Flask-Migrate now (see the
# "Database migrations" section of the README) -- run
# `flask --app app.py db upgrade` before starting the app, rather than
# relying on db.create_all() here. This keeps schema changes tracked and
# reversible instead of silently drifting between deployments.


if __name__ == "__main__":
    # Fails fast with a clear message if DATA_ENCRYPTION_KEY is missing or
    # invalid, rather than the first time a visitor checks in. Not done at
    # module import time so that CLI commands unrelated to encrypted data
    # (e.g. `flask db upgrade`) don't unnecessarily require the key to
    # already be set up.
    validate_encryption_key()
    app.run(host="0.0.0.0", port=5000, debug=True)
