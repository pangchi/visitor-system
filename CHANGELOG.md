# Changelog

All notable changes to this project are documented here. This file didn't
exist before `1.3.0` — earlier history wasn't tracked release-by-release,
only in the `VERSION`/`BUILD_DATE` files and the app's own git history.

## [1.3.2] - 2026-12-03

### Fixed
- **Rebased the custodian-name/thumbnail migrations onto production's real
  history.** The GitHub repo was missing `custodian_name` and
  `photo_thumb_filename` entirely (see 1.3.0 below), so the migrations
  generated for them collided with ones production already had applied
  under different revision IDs (`159f00186d0b`, `d0d01416b356`), producing
  two Alembic heads and an `Error: Multiple head revisions`. The duplicate
  migration files have been removed and replaced with files under
  production's actual revision IDs (identical schema changes, just the
  right IDs), with the new seminar pre-registration migration
  (`a4dd87a8e2bc`) rebased to follow `d0d01416b356`. `flask db upgrade` from
  production's real current revision now applies exactly the one new
  migration. If you already hit the multiple-heads error, pull this version
  before running `db upgrade` again.

## [1.3.1] - 2026-12-03

### Fixed
- **Added the missing `.env.example`.** The GitHub repo never had one,
  despite `config.py` and the README's Setup steps both assuming it
  exists ("Copy `.env.example` to `.env`"). It's now present, documenting
  every environment variable the app reads: the `DB_*` connection
  settings, `SECRET_KEY`, the required `DATA_ENCRYPTION_KEY`, and the
  optional `LOG_DIR` / `LOG_RETENTION_DAYS` / `URL_PREFIX`.

## [1.3.0] - 2026-12-03

### Added
- **Seminar pre-registration.** A new **Events** page (`/events`) lets you
  create a seminar/event tied to the current plant and get a self-service
  registration link (`/register/<token>`). Attendees register themselves
  (name, company, phone) ahead of time and get a printable confirmation
  page with a QR code. At the door, staff search by name or scan the QR
  code on the check-in form to pre-fill name/company/host instead of
  typing it all in by hand; the rest of check-in (photo, card, areas)
  works exactly as it does for a walk-in. Pending registrations can be
  marked as no-shows from the Events page. See the README's "Seminar
  pre-registration" section for the full flow.
- **Server-side photo thumbnails.** Every check-in photo now gets a
  smaller, 160x160 center-cropped copy generated at capture time
  (`Visit.photo_thumb_filename`), encrypted the same way as the full
  photo. History, Check Out, and Kiosk now load this thumbnail instead of
  the full-resolution capture for their table previews — substantially
  less data to download and decrypt per row. Clicking a thumbnail on
  History or Check Out still opens the full photo. Visits from before
  this change have no thumbnail and fall back to the full photo, as
  before.
- **Card custodian name.** Each card in the Access Card Pool (`/cards`)
  now has an editable **Custodian** field recording who at the plant is
  responsible for the physical card itself (e.g. "Reception Desk"),
  independent of whichever visitor currently has it checked out.

## Earlier history (not individually tracked)

Prior to this file, the app had already accumulated, in roughly this
order: multi-plant support; webcam photo capture with client-side face
detection, front-facing validation, tilt correction, and passport-style
auto-crop (all via locally-bundled face-api.js, no CDN dependency);
QR/barcode scanning for access cards; configurable data retention with
an automatic purge; a locked-down Kiosk mode; field-level encryption
(Fernet) for visitor name/phone/vehicle number and for photo files;
disk-space-triggered photo purging; a real-time DB-outage banner; and
Flask-Migrate-managed schema migrations. See the README for how each of
these currently works.
