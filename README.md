# Visitor Register & Access Card Issue System

A small Flask + PostgreSQL app for front-desk use: check visitors in with a
webcam photo, automatically issue them an access card from a managed pool,
check them out (returning the card), and browse/search visit history.

No login is required — it's meant to run on a local network / reception PC
or a small kiosk machine, same as the other no-login internal tools.

## Multi-plant support

The app supports multiple plants from one shared deployment/database:

- On first visit (or via **Switch Plant** in the top nav), staff pick which
  plant they're working from. The choice is stored in their browser session,
  so each kiosk/reception PC just picks its plant once and stays on it.
- **Card numbers are unique per plant, not globally** — Plant A and Plant B
  can each have a card "001" without conflict. Every check-in, checkout,
  card, and history view is scoped to whichever plant is currently selected.
- New plants are added from the **Switch Plant** page — there's no separate
  admin screen for it, just a small "Add a plant" form there.

## Features

- **Check-In** (`/checkin`) — kiosk-style form: name, phone number, an
  optional vehicle number, company,
  host/person/department visiting, purpose, a required webcam photo
  captured in the browser (a face must be detected in the frame and be
  roughly front-facing before the capture is accepted; a tilted head is
  automatically leveled rather than rejected, and the shot is then
  auto-cropped to a passport-photo-style framing around the detected
  face — see below), a type-to-search access card field (searches currently available cards for the selected plant as you type)
  with a **Scan QR/Barcode** button that opens the webcam and auto-fills
  the card once a matching code is scanned, and a set of checkboxes for
  which access area(s) the visitor is cleared for. On submit, the picked
  card is marked "issued". Phone numbers have brackets, hyphens, `+`, and
  spaces stripped before the 15-character limit is checked. If what's left
  is still over 15 characters, the browser blocks submission and shows an
  inline error next to the field (`static/js/validation.js`) — the server
  applies the same cleanup and truncates to 15 as a fallback in case
  JavaScript is disabled. Vehicle number has no format validation — it's
  a free-text field, since plate formats vary widely. A notice above the
  form tells the visitor how
  long their data (including the photo) will be kept, pulled live from
  the current **Settings** value — see **Data retention** below.
- **Check-Out** (`/checkout`) — lists everyone currently checked in, with
  the same elapsed-time column as History. Clicking **Check Out** asks for
  a confirmation naming the visitor (`static/js/checkout_confirm.js`)
  before it submits, so a stray click on the wrong row doesn't check
  someone out by accident; confirming returns their card to the
  "available" pool.
- **Kiosk** (`/kiosk`) — a locked-down, self-contained page combining
  check-in and check-out on one screen for the physical reception kiosk,
  with **no navigation to History, Cards, Areas, or Switch Plant anywhere
  on the page** — see **Kiosk mode** below for exactly what that does and
  doesn't restrict.
- **History** (`/admin`) — searchable/filterable log of all visits (name,
  company, host, status, date range), with photo thumbnails (a small
  server-generated preview — see **Photo thumbnails** below — click one to
  open the full-resolution photo), the access area(s) granted, and an
  elapsed-time column (time on-site, computed from check-in to check-out —
  or to "now", marked "(ongoing)", if the visitor hasn't checked out yet).
- **Cards** (`/cards`) — manage the physical card pool: add new cards
  (optionally naming a custodian at the same time), retire a card, mark one
  lost, or reactivate a retired card. Each card also has an editable
  **Custodian** field (e.g. "Reception Desk", "Security Post 2") recording
  who at the plant is responsible for the physical card itself, independent
  of whichever visitor currently has it checked out. A card that's
  currently issued can't be retired until the visitor checks out.
- **Areas** (`/areas`) — manage the list of access areas visitors can be
  granted at the selected plant (e.g. "Warehouse", "Office", "Production
  Floor"). Deactivating an area removes it from the check-in checklist
  without touching the history of past visits that used it.
- **Events** (`/events`) — create seminar/event pre-registration links and
  see each event's registrations; see **Seminar pre-registration** below.
- **Settings** (`/settings`) — currently just the data retention period
  (see **Data retention** below); global across all plants, not
  per-plant.
- **Automatic photo purge on low disk space** — before saving each new
  check-in photo, the app checks how full the disk holding the `photos/`
  folder is. If usage is already over 80%, it deletes the *oldest* stored
  visitor photos (starting with the earliest check-in, across all plants)
  until usage drops back to 70% or there are no more photos left to remove.
  Only the photo file and its reference on the visit record are cleared —
  the rest of the visit's history (name, times, card, areas, etc.) is kept.
  The thresholds are constants (`PURGE_THRESHOLD_PERCENT` /
  `PURGE_TARGET_PERCENT`) near the top of `app.py` if you want to tune them.
  This is a separate mechanism from **Data retention** below — this one is
  disk-space-triggered and only ever touches the photo file; that one is
  age-triggered and deletes the whole visit record.

## Data encryption

**Visitor name, phone number, vehicle number, and check-in photos are all
encrypted at rest**, using [Fernet](https://cryptography.io/en/latest/fernet/)
(AES-128-CBC + HMAC-SHA256, from the `cryptography` package) — a
well-vetted symmetric encryption recipe, not hand-rolled crypto. Text
fields are encrypted in the database; photos are encrypted as files on
disk under `photos/` (each file's bytes are Fernet ciphertext, not a
directly-viewable image — see **Photo encryption** below for how serving
them works). Both use the same `DATA_ENCRYPTION_KEY`. This protects
against someone with raw database access, a database dump, or direct
filesystem/backup access to the `photos/` folder reading this data
directly; it's a different, complementary protection to disk/filesystem-
level encryption (which protects against physical disk theft, but not
against someone with legitimate DB/file access or a backup dump). No
other fields (company, host, purpose, card number, etc.) are encrypted.

**Setup is required — the app won't start without it.** Generate a key
and put it in `.env`:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
```
DATA_ENCRYPTION_KEY=<paste the output here>
```
Both `python app.py` (dev) and `wsgi.py` (production, i.e. Gunicorn)
validate this at startup and fail immediately with a clear error if it's
missing or malformed, rather than failing partway through the first
check-in. Flask-Migrate commands (`flask db upgrade`, etc.) don't require
it, since they only touch schema, not data.

**Back this key up separately from your database backups, somewhere at
least as protected as the database itself.** If it's lost, every
encrypted visitor name, phone number, vehicle number, and photo becomes
permanently unrecoverable — there is no recovery path, by design; that's
what makes this real encryption rather than obfuscation. A database
backup or `photos/` backup without the matching key is useless for this
data. Treat it with the same care as `DB_PASSWORD` and `SECRET_KEY` in
`.env`.

**Migrating existing data.** The schema migration
(`migrations/versions/..._encrypt_visitor_name_and_phone_number.py`)
only changes the column type (`VARCHAR` → `TEXT`, to comfortably hold
Fernet tokens, which run considerably longer than their plaintext); it
does **not** encrypt rows that already exist. Run this once, right after
applying that migration, to bring historical data under encryption too:
```bash
flask --app app.py encrypt-existing-data
flask --app app.py encrypt-existing-photos
```
Both are safe to run more than once — each row/file is checked first,
and already-encrypted ones are left untouched, so re-running after an
interruption (or just periodically as a safety net) won't cause any harm
or double-encrypt anything.

## Photo encryption

Check-in photos are encrypted as files on disk under `photos/`, using the
same `DATA_ENCRYPTION_KEY` as the database fields above. Each file's
bytes are Fernet ciphertext, not a viewable image — opening one directly
(outside the app) just shows base64-looking garbage, not a photo.

- **Saving**: `save_photo()` in `app.py` encrypts the captured image
  before writing it to disk. Nothing about the capture pipeline itself
  changes — face detection, front-facing/tilt correction, and the
  passport-style auto-crop (see below) all still happen client-side in
  the browser before the image is ever sent to the server; encryption is
  purely a storage-at-rest step that happens after.
- **Serving**: the `/photos/<filename>` route no longer hands the raw
  file straight to the browser (it can't — the file isn't a valid image
  until decrypted). It reads the file, decrypts it in memory, and streams
  the result back with `Content-Type: image/png` and a
  `Cache-Control: private, no-store` header (so intermediate caches don't
  retain a decrypted copy). This means photo requests now go through
  Python instead of being served as a static file, which is slightly
  more overhead per request — not a concern at this app's scale.
- **Legacy (pre-encryption) photos still display correctly** without
  needing the migration run first: if a file's bytes aren't a valid
  Fernet token, `/photos/<filename>` falls back to serving them as-is
  (same graceful-fallback pattern as the encrypted text fields). Run
  `flask encrypt-existing-photos` (above) to bring them fully under
  encryption too.

**What this changes about search.** SQL can't substring-match (`ILIKE`)
or equality-match encrypted ciphertext — Fernet is intentionally
non-deterministic (the same plaintext encrypts to different ciphertext
every time), so even `WHERE phone_number = '5551234567'` wouldn't work
at the database level anymore. The History page's name search
(`/admin?name=...`) is now done by decrypting candidate rows in Python
after an initial SQL-level fetch (still ordered by date, with the other
filters like company/host/status/date-range still applied at the SQL
level) rather than filtering in the database directly — see the
`admin()` view in `app.py` for the exact mechanics and the tunable
overfetch limit. This works fine at this app's scale (an internal kiosk
tool, not a high-volume system) but doesn't scale the way a native SQL
index would to a very large history table. If that becomes a real
constraint, options include a searchable-but-not-reversible index (e.g.
an HMAC of the lowercased name, for *exact*-match lookups only — losing
today's partial/substring search) or moving to a database-side approach
like Postgres's `pgcrypto` extension with server-side decryption, both
bigger changes than what's here now.

**Key rotation isn't built in.** Changing `DATA_ENCRYPTION_KEY` after
there's existing encrypted data means that data becomes undecryptable
under the new key (decryption falls back to returning the raw ciphertext
as-is rather than crashing — see `decrypt_value()`/`decrypt_bytes()` in
`crypto.py` — so existing pages won't error, they'll just show garbled
text where names/phone/vehicle numbers used to be, and broken images
where photos used to be). Rotating the key safely means decrypting
everything (database fields and photo files) with the old key and
re-encrypting with the new one before switching over; there's no tooling
for that here yet.

**Database-level audit logging (pgaudit)** is a complementary, separate
layer — it doesn't encrypt anything, but gives you a record of who did
what against the database directly (not just through this app). See
`deploy/pgaudit-setup.md` for the full setup guide (it's server
configuration, not app code, so it's a guide + copy-pasteable SQL rather
than something bundled automatically).

## Data retention

Visitor data — the whole record: name, phone, company, host, purpose,
and photo — is automatically and permanently deleted a configurable
number of days after checkout. Default is **30 days**, editable on the
**Settings** page (`/settings`), which applies globally across all
plants (not per-plant).

- **Only checked-out visits are ever purged**, based on `check_out_time`.
  A visit still marked `checked_in` is never touched by this, regardless
  of how old its `check_in_time` is — deleting it out from under someone
  still on-site (or silently freeing their still-issued card) would be
  unsafe. A visit that was checked in but never checked out (a
  forgotten/stuck session) is a data-quality issue for staff to notice
  and resolve manually — see **History**, filter by status — not
  something this purge will clean up on its own.
- **This is a full, permanent deletion, not an anonymization or
  soft-delete.** The entire `visits` row is removed (including its
  access-area associations), and its photo file and thumbnail (if any) are
  deleted from `photos/`. There's no "trash"/undo, and no partial-purge
  option (e.g. keeping the name but dropping the photo) — see
  `purge_old_visitor_data()` in `app.py` if you want to change that
  behavior.
- **Two ways it runs:**
  1. Opportunistically, right before every check-in (same trigger point
     as the disk-space photo purge above) — so on a busy kiosk, old data
     ages out on its own without any extra setup.
  2. On demand / on a schedule via `flask --app app.py purge-old-data`.
     Because (1) only fires on check-in, a plant that goes quiet for a
     while (no new check-ins) won't have its old data purged until
     someone checks in again. If you want purging to happen reliably on
     a fixed schedule regardless of check-in activity, add a daily cron
     job for this command, e.g.:
     ```
     0 3 * * * cd /opt/visitor-system && venv/bin/flask --app app.py purge-old-data >> /dev/null 2>&1
     ```
     (Adjust the path to match your install; see **Production
     deployment** above for the venv/working-directory conventions this
     project uses.)
- The check-in page displays the current retention period to visitors
  (pulled live from **Settings**, not hardcoded) as a brief transparency
  notice above the form.

## Photo thumbnails

Every check-in photo gets a second, smaller copy generated server-side at
capture time (`generate_thumbnail()` in `app.py`, via Pillow): center-cropped
to a square and resized to 160x160, then encrypted and saved alongside the
full photo (`Visit.photo_thumb_filename`). **History**, **Check Out**, and
**Kiosk** all load this smaller file for their table previews instead of the
full-resolution capture, which is both faster (far less data to download and
decrypt per row) and lighter on the server. Clicking a thumbnail on History
or Check Out opens the full photo in a new tab.

A visit from before this feature was added simply has no
`photo_thumb_filename` — those rows fall back to displaying the full photo
directly, same as always, rather than erroring. The thumbnail is purged
alongside the full photo by both purge mechanisms above (disk-space and data
retention), so it never outlives the record it belongs to.

## Seminar pre-registration

For a one-off seminar, open house, or similar event, you can let attendees
register themselves ahead of time instead of typing everyone's details in by
hand at the door:

1. On the **Events** page (`/events`), create an event (name, date, and an
   optional host) for the currently-selected plant — pre-registration is
   plant-specific, same as cards and areas. This gives you a registration
   link (`/register/<token>`) to share with attendees however you like
   (email, chat, a poster's QR code, etc.) — there's no email-sending built
   in.
2. Each attendee opens the link and fills in their own name, company, and
   phone number — no photo, no card, nothing security-relevant; that still
   only happens at the door. On submitting, they get a printable
   confirmation page with a QR code, meant to be printed or shown from their
   phone, and the instruction to bring it to the security post.
3. On the day, at **Check-In** (or **Kiosk**), staff either type the
   attendee's name into the "Pre-registered for a seminar?" search box or
   scan their confirmation's QR code with **Scan QR**. A match pre-fills the
   name/company/host fields; the rest of check-in (photo, card, areas) works
   exactly as it would for a walk-in. Submitting marks that pre-registration
   `checked_in` and links it to the resulting visit record.
4. Any pre-registration still `pending` after the fact can be marked
   **No-show** from the Events page — there's no automatic cutoff by event
   date, since walk-up pre-registration on the day itself is normal, not an
   edge case.

Closing an event (**Close Registration** on the Events page) stops it
showing up in the check-in search and 404s the public registration link,
but keeps all its existing registration records — it doesn't delete
anything. Registrant name and phone number are encrypted at rest the same
way as a regular visit's (see **Data encryption** above); company and event
details are plain text, same rationale as a visit's company/host/purpose
fields. Pre-registrations aren't currently swept up by the **Data
retention** purge above — only checked-in visits are — so a seminar's
registration history persists until you remove the event yourself (there's
no delete-event action in the UI yet; drop the row directly if you need to).

## Kiosk mode

`/kiosk` is a separate, standalone page (`templates/kiosk.html`) — it
does **not** extend the normal site layout (`base.html`), so there is no
nav bar, and therefore no link anywhere on that page to History, Cards,
Areas, or Switch Plant. It combines the same check-in form used on
`/checkin` (identical fields, webcam/face-detection/passport-crop
behavior, and card picker — via a shared template partial,
`templates/_checkin_form.html`, so the two stay in sync automatically)
with a check-out list, on one screen.

**The check-out list on `/kiosk` deliberately shows less than the
staff-facing `/checkout` page does.** `/checkout` shows phone, vehicle
number, company, and host for each checked-in visitor (useful context for
staff handling checkout); `/kiosk` shows only photo, name, check-in time,
and elapsed
time — enough for someone to identify their own entry and check
themselves out, without displaying other currently-present visitors'
phone numbers, vehicle numbers, companies, or hosts on a shared kiosk
screen. If you'd
rather the kiosk match `/checkout` exactly, that's a small template
change in `templates/kiosk.html`.

**This is a UI-level restriction, not an authentication boundary.** Like
the rest of this app, there's no login system — someone who directly
types `/admin`, `/cards`, `/checkout`, etc. into the browser's address
bar on the kiosk machine can still reach those pages; `/kiosk` just
removes the casual, one-click path to them from the page staff/visitors
are actually meant to use. If you need a harder boundary than that —
e.g. a genuinely locked-down public terminal — options include real
authentication in front of the other routes, or running the kiosk browser
in a locked-down profile/kiosk-mode browser configuration with the
address bar disabled (outside the scope of this app itself, but ask if
you'd like help figuring out an approach).

Both `/checkin` and `/kiosk` post to the same `/checkin` backend route
and both `/checkout`'s and `/kiosk`'s checkout buttons post to the same
`/checkout/<id>` route — a hidden `redirect_to` field on each form tells
the backend which page to redirect back to afterward, so the two flows
share all their validation/business logic instead of duplicating it.

## Database connection monitoring

Every page polls `/health/db` in the background every 15 seconds
(`static/js/db_health.js`) — a lightweight endpoint that runs `SELECT 1`
and returns 200/`{"status": "ok"}` if the database answered, or
503/`{"status": "error"}` if it didn't. If two checks in a row fail (a
single blip doesn't trigger it, to avoid a false alarm from one slow
request), a red banner appears at the top of the page automatically —
**no reload and no manual check needed**; it's already running in the
background on every page the moment it loads. The banner clears itself
automatically on the next successful check, again with no action needed.

This only *reports* an outage — it doesn't work around one. Any page or
action that actually needs the database (check-in, checkout, History,
etc.) will still fail while the database is down; the banner just makes
that visible immediately, everywhere, instead of everyone independently
discovering it the hard way. Static assets (CSS/JS) and the health check
itself are specifically exempted from the app's per-request database
lookup (see `load_current_plant()` in `app.py`) so they keep working
during an outage — otherwise the health-check script couldn't even load
on a fresh page visit while the database was down, which would defeat
the point.

**I tested this against a genuinely broken database connection** (not
just by reading the code): patched the actual SQLAlchemy engine to fail
every connection attempt, then confirmed `/health/db` correctly reports
503, static assets keep loading, a DB-dependent page correctly fails,
and — the key requirement — `/health/db` reflects the database being
healthy again on the very next check once the simulated outage was
lifted, with no reload or restart involved anywhere in that recovery.

If you want a longer or shorter check interval, or a different failure
threshold before the banner appears, both are constants near the top of
`static/js/db_health.js` (`CHECK_INTERVAL_MS`, `FAILURE_THRESHOLD`).

## Version number

The current version is a single line in the `VERSION` file at the
project root (currently `1.3.0`), shown in the footer of every page
alongside the build date and included in `/health/db`'s JSON response.
Bumping it for a release is just editing that one file — nothing else
reads or needs to change. If you want it tied to git tags/commits instead
of a manually-maintained file, that's a reasonable follow-up but isn't
wired up here.

The build date works the same way, in a separate `BUILD_DATE` file — a
single line, ISO 8601 date and time with a UTC offset (e.g.
`2026-08-18T01:51:58+00:00`) — also shown in the footer and in
`/health/db`. Uses local server time with its real offset, not forced to
UTC — a literal trailing `Z` is only correct for true UTC/Zulu time, so
if the server isn't on UTC, generate it with the offset rather than `-u`:
```bash
date +"%Y-%m-%dT%H:%M:%S%:z"
```
It's maintained by hand alongside `VERSION`, not auto-derived from a
commit or file timestamp; update both files together when cutting a
release.

## Requirements

- Python 3.10+
- PostgreSQL server (local or on the network)

## Setup

1. Create a virtual environment and install dependencies:

   ```bash
   python3 -m venv venv
   source venv/bin/activate      # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Create the PostgreSQL database:

   ```sql
   CREATE DATABASE visitor_system;
   ```

   (Underscore here is intentional — hyphens aren't valid in unquoted
   Postgres identifiers, unlike every other visitor-system path/name in
   this project. See the comment in `config.py` if you want to rename
   the actual database too, just be sure to quote it consistently
   everywhere if you do.)

3. Copy `.env.example` to `.env` and fill in your database credentials, a
   random `SECRET_KEY`, and a `DATA_ENCRYPTION_KEY` (required — see **Data
   encryption** below for how to generate one; the app won't start
   without it):

   ```bash
   cp .env.example .env
   ```

4. Create the tables:

   ```bash
   flask --app app.py db upgrade
   ```

   This runs the migrations in `migrations/versions/` against your
   database, creating all the tables the app needs. See **Database
   migrations** below for how this works and what to do when the schema
   changes in the future.

5. Run the app:

   ```bash
   python app.py
   ```

   The app listens on `0.0.0.0:5000`, so it's reachable from other devices
   on the same network at `http://<this-machine-ip>:5000`.

6. Before your first check-in, add some cards on the **Cards** page
   (`/cards`) — the check-in form has no cards to assign until at least one
   exists.

## Production deployment (Gunicorn + Unix socket + Apache subfolder)

Steps 1-4 above still apply for a production box (venv, dependencies,
`.env`, `flask db upgrade`). From there, this app runs as
[Gunicorn](https://gunicorn.org/) behind Apache, communicating over a Unix
socket rather than a TCP port, reverse-proxied under a subfolder (e.g.
`https://your-host/visitor/`) rather than the domain root. Everything for
this is in `deploy/`:

- **`wsgi.py`** (project root) — the production entrypoint Gunicorn
  imports, instead of running `app.py` directly. It wraps the app in
  Werkzeug's `ProxyFix` (trusts `X-Forwarded-For`/`-Proto`/`-Host` from
  Apache, so the real client IP, scheme, and hostname are seen correctly)
  and a small custom `PrefixMiddleware` that makes every link, redirect,
  and static asset URL come out as `/visitor/...` instead of `/...` when
  deployed under a subfolder. Controlled by the `URL_PREFIX` env var;
  unset (the default) means a domain-root deployment, and `python app.py`
  for local dev is unaffected either way. This expects Apache to strip
  the subfolder prefix before forwarding (see the `.conf` file below), so
  Gunicorn always sees plain, unprefixed paths — `PrefixMiddleware` just
  declares the prefix back via `SCRIPT_NAME`, unconditionally, based on
  `URL_PREFIX`. No forwarded header is read or required.
- **`deploy/visitor-system.service`** — a systemd unit that runs Gunicorn
  as a dedicated unprivileged user, binds it to
  `/run/visitor-system/visitor-system.sock`, and sets that socket's
  permissions (via `RuntimeDirectory` + `--umask 007`) so Apache's user
  can connect to it without the socket being world-writable. Comments in
  the file explain what to edit (install path, service user, Apache's
  group name) before enabling it. `URL_PREFIX` itself is set in `.env`,
  not here — see below.
- **`deploy/apache-visitor-system.conf`** — an Apache `<Location>` block
  using `mod_proxy`'s Unix-socket syntax to forward `/visitor/` to that
  socket (stripping the prefix, forwarding to the socket's root), plus a
  `RedirectMatch` so `https://your-host/visitor` (no trailing slash)
  redirects to the slash version instead of 404ing or falling through to
  something else entirely. Comments cover the required modules and how to
  change the subfolder name or deploy at the domain root instead.

**I tested the Gunicorn + Unix-socket + subfolder-prefix chain directly**
(not the Apache config itself, since I don't have an Apache instance to
test against here): I ran the app under Gunicorn with `URL_PREFIX=/visitor`
set, bound to a real Unix socket, and hit it with `curl --unix-socket`
requesting the *stripped* path directly (e.g. `/checkin`, not
`/visitor/checkin`) — exactly what Apache's stripping `ProxyPass` sends —
and confirmed every generated link, every redirect's `Location` header,
and every static asset URL (CSS, JS, the face-detection model files)
correctly came out prefixed with `/visitor/` anyway (via `SCRIPT_NAME`),
including a full round trip through session cookies (selecting a plant,
switching to it, then loading the check-in page). I separately confirmed
a plain deployment with no `URL_PREFIX` set still renders completely
unprefixed, so root deployments are unaffected. The Apache config itself
mirrors a Unix-socket + subfolder proxy pattern already confirmed working
against a real server for a different app (see the note in `wsgi.py` for
why this version replaced an earlier one that looked equally correct on
paper but silently failed against that same real Apache setup), but I'd still
recommend testing it against a real Apache install before relying on it,
the same as you would for any new server config.

**Quick-start once you've read the comments in both files:**

```bash
# On the server, as root/sudo:
sudo useradd --system --no-create-home --home-dir /opt/visitor-system --shell /usr/sbin/nologin visitorapp
sudo cp -r /path/to/unzipped/visitor-system /opt/visitor-system
sudo chown -R visitorapp:visitorapp /opt/visitor-system
cd /opt/visitor-system

# (as visitorapp, or via sudo -u visitorapp) set up venv + .env + migrate,
# following Setup steps 1-4 above

sudo cp deploy/visitor-system.service /etc/systemd/system/
# edit paths/user/group in that file first if you haven't already;
# if deploying under a subfolder, set URL_PREFIX=/visitor in .env instead
# (must match deploy/apache-visitor-system.conf's <Location> path) --
# see .env.example
sudo systemctl daemon-reload
sudo systemctl enable --now visitor-system
sudo systemctl status visitor-system   # confirm it's running

sudo a2enmod proxy proxy_http   # Debian/Ubuntu; see the .conf file's
                                 # comments for RHEL/CentOS/Fedora
# Paste the contents of deploy/apache-visitor-system.conf into your site's
# VirtualHost block, then:
sudo apache2ctl configtest
sudo systemctl restart apache2
```

Then visit `https://your-host/visitor/` — the trailing slash version, or
the no-slash version (which redirects to it automatically now).

**Troubleshooting "Permission denied" errors mentioning a path under
`visitorapp`'s home directory** (e.g. `/home/visitorapp` or
`/opt/visitor-system/.gunicorn`): these come from things that try to
write a cache/config file under `$HOME` — the fix in both cases is
already in `deploy/visitor-system.service` (the `--home-dir` in the
`useradd` command, `Environment=HOME=`, and `--no-control-socket` on
Gunicorn's `ExecStart`, with comments on each explaining what they're
for) — but if you created the service user or wrote the unit file before
picking up the latest version of this project, re-check those three
things against the current `deploy/visitor-system.service`.

**Troubleshooting requests to `/visitor/...` landing somewhere
unrelated** (another app on the same Apache instance, a generic error
page, etc., rather than an error): this almost always means Apache never
reached the `<Location /visitor/>` block for that request — most likely
a broader `ProxyPass`, `Alias`, or `Location` elsewhere in the same
VirtualHost (or a vhost matched earlier) intercepting first, since Apache
evaluates `ProxyPass` directives in the order they appear. Check for a
catch-all rule (e.g. a bare `ProxyPass / ...` pointing at a different
backend) positioned *before* this config's `<Location /visitor/>` block,
and move this block earlier if so.

**If `/visitor/...` 404s specifically with Flask's own "The requested
URL was not found on the server" page** (not Apache's own error page —
if you see that exact wording, the request *did* reach Gunicorn) while a
direct `curl --unix-socket /run/visitor-system/visitor-system.sock
http://localhost/checkin` against the app works fine: this means Flask
is receiving a path it has no route for, most often because
`URL_PREFIX` isn't reaching Gunicorn — confirm with
`sudo systemctl show visitor-system -p Environment` and make sure
`URL_PREFIX=/visitor` is actually set in `/opt/visitor-system/.env`
(see `.env.example`), then
`sudo systemctl restart visitor-system` (no `daemon-reload` needed for an
`.env` change, only for edits to the `.service` unit file itself).

**A specific way to lose this setting**: `URL_PREFIX` lives in `.env`,
not in `deploy/visitor-system.service`, *specifically* so that
`sudo cp deploy/visitor-system.service /etc/systemd/system/` — which
you'll naturally re-run any time you pick up a project update — can never
silently overwrite a server-specific setting. If you're hitting this
symptom right after re-copying that file, `.env` is untouched by that
command, so double-check the *systemd unit* didn't just get reset in some
other way (e.g. it was manually edited before this project's `.env`-based
approach existed, and re-copying wiped a hand-added
`Environment=URL_PREFIX=...` line that used to live directly in the unit
file).

**If everything above checks out — config content confirmed correct,
`URL_PREFIX` confirmed set, direct socket test works, `apache2ctl
configtest` and a full restart don't change anything, and Apache's error
log shows *nothing* for the failing request** — this is the scenario that
led to the current stripping-based design in `wsgi.py`/`PrefixMiddleware`.
An earlier version used a non-stripping `ProxyPass` (forwarding the full
`/visitor/...` path, with the app stripping it back off) that looked
equally correct in every way — correct config, correct headers, passed
every isolated test — but silently failed against one real Apache/
mod_proxy setup with zero error-log output, for reasons that weren't
fully root-caused. If you're seeing that same silent-failure pattern,
double check your `deploy/apache-visitor-system.conf` matches the
*current* version in this repo (stripping style: `ProxyPass` target is
`http://localhost/`, not `http://localhost/visitor/`) rather than a
possibly-cached copy from an earlier version.

**If `/visitor/...` loads, but shows a *different app's* content**
(recognizable HTML from another proxied app on the same server, usually
visibly broken/unstyled since that app's static assets aren't reachable
from this path) — **if you're running more than one Unix-socket-proxied
app behind this same Apache instance**, check whether they share an
identical `ProxyPass`/`ProxyPassReverse` target hostname. Reusing the
same generic placeholder (e.g. `http://localhost/` for every app, which
is what earlier revisions of this file and common tutorials both do) is
a known `mod_proxy` pitfall — Apache partly identifies proxy "workers" by
that target URL, and two `<Location>` blocks sharing an identical one
(even with different Unix sockets behind them) can end up with requests
routed to the wrong backend, especially under connection reuse. The fix
is what this config now does: give each proxied app its own distinct
placeholder hostname in the `ProxyPass` target (this one uses
`http://visitor-system-app/`) — the hostname is never actually resolved
or connected to since real routing comes entirely from the
`unix:/path/to/socket` portion, so any unique string works; it just has
to not collide with another app's on the same server.

One nice side effect of putting Apache in front: it's the natural place
to terminate HTTPS (`mod_ssl` + a cert), which also resolves the earlier
webcam/camera-access caveat about needing `https://` — worth doing if this
wasn't already running on `localhost` per-kiosk.

## Logging

The app writes its own log file, separate from Gunicorn's HTTP
access/error logs and separate from whatever the Flask dev server prints
to your terminal:

- **Location:** `LOG_DIR/visitor-system.log`, where `LOG_DIR` defaults to
  `../visitor-system_logs` — a directory *next to* the app folder, not
  inside it — so log files survive a redeploy that replaces the app
  directory, and don't end up in a tmpfs mount like `/run`. Override with
  the `LOG_DIR` env var (see `.env.example`) if you want them somewhere
  else, e.g. a dedicated log volume.
- **Rotation:** a new file starts at midnight (server local time) each
  day; the current file is always `visitor-system.log`, and the previous
  day's becomes `visitor-system.log.YYYY-MM-DD`. `LOG_RETENTION_DAYS`
  (default 90) controls how many days back are kept before the oldest is
  deleted automatically.
- **What's logged:** every check-in (visitor, plant, card, host, company,
  areas) and check-out, at INFO; rejected check-in attempts (no card
  selected, card unavailable, photo capture failed) at WARNING; card and
  area management actions (add/retire/reactivate, add/deactivate/
  reactivate) at INFO, with a card being marked lost logged at WARNING;
  new plants created at INFO; and disk-space-triggered photo purges (see
  the auto-crop/face-detection section below) at WARNING, both when a
  purge starts and how many photos it removed. Unhandled application
  errors are captured automatically once logging is configured — no
  extra code needed for those.
- **Also written to the console:** every log line above also prints to
  stdout/stderr, so `python app.py` still shows activity in your terminal
  during local development, and under the `visitor-system.service` setup
  above, that output lands in `journalctl -u visitor-system` as well —
  meaning the same events are visible in two places (the file, and
  journald), which is intentional: journald is convenient for `-f`
  tailing during troubleshooting, while the file in `LOG_DIR` is what
  survives long-term for an audit trail independent of journald's own
  retention settings.
- **Format:** `YYYY-MM-DD HH:MM:SS LEVEL [logger-name] message`, e.g.
  `2026-08-13 08:06:05 INFO [app] Checked in 'Jane Doe' at Riverside
  Plant: card=001, host=Bob Smith, company=Acme, areas=[Warehouse]`.
- **Not timezone-converted:** unlike the browser-side check-in/check-out
  times covered in "Timestamps and timezones" above, log file timestamps
  are in the *server's* local time (whatever the host machine's clock is
  set to), since these are for server-side troubleshooting rather than
  something a visitor or receptionist looks at.
- If you're running this behind the Gunicorn/Apache setup above, make
  sure `LOG_DIR` is writable by the service user *before* first starting
  it — see the comment in `deploy/visitor-system.service` (the app tries
  to create the directory itself with `os.makedirs()`, which will fail if
  the parent directory, e.g. `/opt`, isn't writable by that user).

## Database migrations

Schema changes (new tables, new columns, etc.) are tracked with
[Flask-Migrate](https://flask-migrate.readthedocs.io/) (built on Alembic)
instead of `db.create_all()`. `db.create_all()` only ever creates tables
that don't exist yet — it silently does nothing for a table that already
exists but is missing a new column, which is exactly what caused the
`UndefinedColumn` errors when `phone_number` and later `areas`/
`visit_areas` were added to an already-running database. Migrations fix
that: each schema change is a versioned, ordered script that's applied
explicitly.

**Fresh install:** just run `flask --app app.py db upgrade` (step 4 in
Setup above) — it creates every table from scratch via
`migrations/versions/f1d2ac849688_initial_schema.py`, the one migration
currently in this project, which brings a brand-new database fully up to
date in one shot.

**Upgrading an existing database that was created before migrations
existed** (e.g. one that was set up with the old `flask --app app.py
init-db` command, or via ad hoc `ALTER TABLE` statements from earlier
troubleshooting): `flask db upgrade` will fail with "relation already
exists" errors if you run it directly, because it tries to create tables
that are already there. You have two options:

- **If it's still test data**, the simplest path is to drop everything and
  let the migration create it fresh:
  ```bash
  python -c "from app import app, db; app.app_context().push(); db.drop_all()"
  flask --app app.py db upgrade
  ```
  Then re-add your plants and cards.
- **If you need to keep existing data**, reconcile your database to match
  the current models by hand (e.g. `ALTER TABLE visits ADD COLUMN
  phone_number VARCHAR(15);` plus creating the `areas`/`visit_areas`
  tables if they're missing — compare against `models.py` or the
  migration file to see exactly what's expected), then tell Alembic your
  database is already caught up without re-running the create statements:
  ```bash
  flask --app app.py db stamp head
  ```
  `db stamp` just writes the current migration version into the database's
  `alembic_version` table — it runs no DDL itself, so nothing is created or
  altered by that command. It only makes sense once your schema *already*
  matches what the migration would have produced.

**When you (or I) change `models.py` in the future**, generate and apply a
new migration instead of hand-editing the database:

```bash
flask --app app.py db migrate -m "short description of the change"
flask --app app.py db upgrade
```

The first command diffs the live database against `models.py` and writes
a new file under `migrations/versions/`; **always open and read that file
before applying it** — autogeneration is good but not perfect (it can miss
some constraint changes, or generate a rename as a drop+add), so check it
matches what you actually intended before running `db upgrade`. Commit the
generated migration file to source control alongside the `models.py`
change it corresponds to, so anyone else's database (or a fresh
deployment) can catch up with a single `db upgrade`.

## Timestamps and timezones

All timestamps are stored in the database as UTC (`datetime.utcnow()`),
regardless of which plant or timezone a check-in happened in. On the
**Check Out** and **History** pages, though, "Checked in" / "Check in" /
"Check out" times are displayed in **whatever timezone the viewer's own
browser is set to** — not the server's timezone and not UTC. This matters
for the 3-plant setup: if plants are in different timezones, or an admin
is reviewing history from a browser in a different timezone than the
plant itself, the times they see reflect *their own* clock, not the
plant's.

How it works: the server renders each timestamp inside a
`<span class="local-time" data-utc="...">` with an explicit UTC ISO
string (see `utc_iso()` in `app.py`) and a same-value ISO 8601 UTC
fallback (`2026-08-13T05:55Z`) as the visible text. `static/js/local_time.js`,
loaded on every page from `base.html`, finds those spans on load and
replaces the text with the equivalent local date/time — still ISO 8601
(`YYYY-MM-DDTHH:MM`), but shifted to the browser's timezone with that
timezone's own UTC offset made explicit, e.g. `2026-08-13T13:55+08:00` for
a browser set to Singapore time, or `2026-08-12T22:55-07:00` for one set
to US Pacific time (note the date can shift too, as in that example) —
using the browser's own `Date` object, no server round-trip, no timezone
database needed. If JavaScript is disabled, the page still shows the
correct instant, just as UTC (`...Z`) instead of being converted.

The **Elapsed Time** column is unaffected by any of this — it's a
duration (check-out minus check-in), not a point in time, so it's the
same number regardless of viewer timezone.

## Notes on the webcam capture and card scanner

- The check-in page uses `getUserMedia` in the browser to show a live
  camera preview and capture a still frame to a PNG, sent to the server as
  base64 and saved under `photos/`.
- Browsers only allow camera access on `https://` or `http://localhost`.
  If you run this on a different machine on your LAN and access it as
  `http://<ip>:5000`, most browsers will **block the camera** (mixed
  content / insecure origin) — this applies to both the visitor-photo
  camera and the card scanner below. Options:
  - Run it directly on the kiosk/reception machine and access via
    `http://localhost:5000`.
  - Put it behind a reverse proxy (e.g. Caddy/nginx) with a self-signed or
    local CA certificate for HTTPS.
  - Some browsers (Chrome) let you add `http://<ip>:5000` to
    `chrome://flags/#unsafely-treat-insecure-origin-as-secure` on the
    kiosk machine as a workaround for internal-only deployments.
- Captured photos are stored as PNG files in `photos/` and served back
  through the app (`/photos/<filename>`) rather than through Flask's
  `static/` folder, so they're easy to back up or purge separately from
  the app's static assets.
- The **Scan QR/Barcode** button on check-in uses the
  [html5-qrcode](https://github.com/mebjas/html5-qrcode) library. Like
  face-api.js below, it's **bundled with the app** under
  `static/lib/html5-qrcode.min.js` and served from this app's own
  `/static/` folder rather than a public CDN — the check-in page has no
  external dependencies at all now. It recognizes QR codes plus common 1D
  barcode formats (Code 128/39/93, EAN-13/8, UPC-A/E, ITF, Codabar) — the
  exact set is the `formatsToSupport` array in `static/js/card_select.js`,
  so add/remove formats there if your printed card codes use something
  else.
  - A scanned code is matched against the currently *available* cards for
    the selected plant, by exact match first and then a loose
    substring match (in case the printed code has extra characters around
    the card number). If nothing matches, an inline message says so instead
    of silently accepting it.
  - If your card codes should always match exactly, tighten the matching
    logic in `findCardByCode()` in `card_select.js` to drop the substring
    fallback.
  - **This used to load from `unpkg.com` via a plain `<script>` tag.** On
    a genuinely offline machine, that tag could hang for a long OS-level
    connection timeout rather than failing fast, and since it's a
    blocking (non-`async`/`defer`) script loaded *before* the
    face-detection code on the same page, that hang delayed everything
    after it too — showing up as "checking face takes forever" even
    though the face-detection code itself was fine once it finally got to
    run. Bundling this locally removes that failure mode entirely.
- **Face-detection and front-facing check on capture** uses
  [face-api.js](https://github.com/justadudewhohacks/face-api.js) with two
  lightweight models — `tiny_face_detector` (presence + bounding box) and
  `face_landmark_68_tiny` (68-point landmarks, used to judge pose). The
  library and both model files are **bundled with the app** under
  `static/lib/face-api.min.js` and `static/models/`, and served from this
  app's own `/static/` folder rather than a public CDN — so face detection
  keeps working even if the kiosk machine has no internet access at all.
  - **Subfolder deployments**: the model files' base URL is injected into
    the page as `window.FACE_MODEL_BASE_URL` by `checkin.html` via
    `url_for()` (so it comes out as `/visitor/static/models` under a
    subfolder deployment, `/static/models` at the domain root), and
    `webcam.js` reads that global rather than hardcoding the path. This
    matters because a hardcoded `/static/models` would be *silently
    wrong* under a subfolder deployment — the browser would request a
    path Apache doesn't proxy anywhere near this app, and since browsers'
    `fetch()` has no built-in timeout, that can hang indefinitely rather
    than failing fast, which looks exactly like "Checking for a face…"
    freezing forever even on a machine with perfectly fine connectivity
    to the app itself. If you're touching this template or `webcam.js`,
    keep pulling this from `url_for()` rather than hardcoding it again.
  - As a backstop against *any* other way this could hang — not just the
    above — both model loading and each per-capture detection call are
    wrapped in a timeout (`MODEL_LOAD_TIMEOUT_MS`, default 10s, near the
    top of `webcam.js`). If it fires, the relevant check fails open with
    the same messaging as any other model-load failure (see below) rather
    than leaving the UI stuck.
  When staff click **Capture Photo**, the frame goes through three steps
  before it's accepted:
  1. **A face must be present.** If none is found, the capture is rejected
     with an inline message ("No face detected…") and the camera stays
     live for another attempt.
  2. **A tilted head (roll) is auto-corrected, not rejected.** Using the
     eye landmarks, the app measures how far off-horizontal the eye line
     is and rotates the whole captured frame to level it before doing
     anything else — so a visitor standing with their head tilted still
     ends up with an upright, level passport photo instead of being turned
     away. Very small tilts (under `ROTATE_MIN_DEGREES`, default 3°) are
     left alone as effectively already level; tilts beyond
     `ROTATE_MAX_DEGREES` (default 45°) are left uncorrected rather than
     risking a nonsensical rotation from a bad landmark read. After
     rotating, the face is re-detected on the leveled frame so the
     following steps work from accurate, level data.
  3. **The (now-leveled) face must be roughly front-facing.** Using the
     landmarks, the app compares the horizontal distance from the nose tip
     to each side of the jawline — dead-on symmetric distances score 1.0,
     and the score drops toward 0 as the head turns to either side. A
     modest natural turn is still allowed; a clear side profile is
     rejected with "Please face the camera directly (don't turn to the
     side)…". Because this runs on the already-leveled image, a tilted
     (but not turned) head doesn't get penalized here — tilt and turn are
     independent checks now, handled separately.
  All of this runs entirely in the browser — no frame data is sent
  anywhere for any of it.
  - **If you'd rather pull the library/models from a CDN instead** (e.g.
    to get upstream updates without re-bundling, and your kiosks do have
    reliable internet), that's a two-line swap: point the `face-api.min.js`
    `<script>` tag in `checkin.html` at
    `https://cdn.jsdelivr.net/npm/face-api.js@0.22.2/dist/face-api.min.js`,
    and set `FACE_MODEL_BASE_URL` in `webcam.js` back to
    `https://cdn.jsdelivr.net/gh/justadudewhohacks/face-api.js-models@master`
    (both are noted in a comment right above that constant).
  - **If the detector model can't load** (corrupted/missing local files,
    or a CDN outage if you've switched to the CDN option above), the app
    fails open for *all* of the above: a grey status message says face
    detection is unavailable, and captures are accepted uncropped and
    unrotated rather than blocking check-in entirely. If only the
    *landmark* model fails to load (detector is fine), the presence check
    and auto-crop still work normally — only the tilt correction and
    front-facing check are skipped, with their own grey status message.
    If you'd rather fail closed instead (block check-in outright when a
    check is unavailable), that's a small change to `detectFace()` in
    `webcam.js`.
  - Neither the presence nor front-facing check attempts to verify
    identity against anything — they only confirm a face is present and
    roughly facing the camera.
  - Tuning constants, all near the top of `webcam.js`:
    `FACE_DETECT_SCORE_THRESHOLD` (0.5, how confident the presence
    detection must be), `FRONT_FACING_MIN_RATIO` (0.6, how close to
    dead-on the face must be after leveling — raise it to require
    straighter-on shots, lower it if visitors with a natural slight turn
    are getting falsely rejected), and `ROTATE_MIN_DEGREES` /
    `ROTATE_MAX_DEGREES` (3° / 45°, the tilt range that gets
    auto-corrected). The front-facing check only judges left-right turn
    (yaw); the roll correction only judges ear-to-shoulder tilt (roll).
    Neither currently checks up/down tilt (pitch).
  - If the tilt-corrected frame doesn't re-detect a face on the leveled
    image (rare — e.g. rotation moved the face right to the frame edge),
    the app falls back to the original, unrotated frame rather than
    risking a crop built from stale coordinates.
- **Auto-crop to a passport-style photo** happens right after a face is
  confirmed, using the same detected face box: the capture is cropped and
  resized to a fixed head-and-shoulders framing rather than saving the raw
  camera frame. Defaults approximate a generic 35×45mm ID photo — face
  (crown to chin) filling about 55% of the frame height, centered
  horizontally, with a bit more room below the chin than above the crown.
  Output is a fixed 413×531px PNG. All of the relevant constants are near
  the top of `webcam.js` if you want to match a specific country's spec or
  a different aspect ratio:
  - `PASSPORT_ASPECT` — width:height ratio of the crop.
  - `PASSPORT_FACE_HEIGHT_RATIO` — how much of the frame height the face
    should fill.
  - `PASSPORT_TOP_MARGIN_RATIO` — headroom above the crown, as a fraction
    of the crop height.
  - `PASSPORT_OUTPUT_WIDTH` / `PASSPORT_OUTPUT_HEIGHT` — final pixel size.
  - If the ideal crop would extend past the edge of the camera frame (e.g.
    a face very close to the lens, or standing near the edge of frame),
    the crop is shrunk/shifted to stay within the captured image rather
    than reading outside it — so the photo may end up slightly looser
    than the target framing in those cases, never cut off or distorted.
  - If face detection is unavailable (see above), the photo is saved
    uncropped, at the camera's native resolution, exactly as it worked
    before this feature — the crop only ever runs on a frame that was
    already confirmed to contain a face.

## Data model

- **plants**: `name` (unique). Everything else hangs off a plant.
- **cards**: `plant_id` (FK), `card_number` (unique *within* a plant, not
  globally), `status` (`available` / `issued` / `retired` / `lost`),
  `notes`, `custodian_name` (plain text — who at the plant is responsible
  for the physical card; not visitor PII, not encrypted).
- **areas**: `plant_id` (FK), `name` (unique *within* a plant), `active`.
  Access areas visitors can be granted, e.g. "Warehouse", "Office".
- **visits**: `plant_id` (FK), visitor details (`visitor_name`,
  `phone_number`, and `vehicle_number` encrypted at rest — see **Data
  encryption** above; `phone_number` max 15 chars,
  brackets/hyphens/`+`/spaces stripped, *before* encryption;
  `vehicle_number` optional, free text, no format validation),
  `photo_filename`, `photo_thumb_filename` (see **Photo thumbnails**
  above), `card_id`
  (FK to the card issued for that visit), a many-to-many link to `areas`
  via a `visit_areas` join table, `check_in_time`, `check_out_time`,
  `status` (`checked_in` / `checked_out`). Rows in this table are what
  **Data retention** (above) automatically deletes once a checked-out
  visit ages past the configured retention period.
- **events**: `plant_id` (FK), `name`, `event_date`, `host`, `token`
  (unique — the public `/register/<token>` link), `active` (closing an
  event sets this `false`). See **Seminar pre-registration** above.
- **pre_registrations**: `event_id` (FK), `visitor_name` and
  `phone_number` encrypted at rest (same as `visits`), `company`, `token`
  (unique — the attendee's own QR code), `status` (`pending` /
  `checked_in` / `no_show`), `visit_id` (FK, set once the attendee is
  actually checked in).
- **settings**: a single row (id=1), currently just
  `data_retention_days` (default 30). Global, not per-plant. Fetched via
  `get_settings()` in `app.py`, which lazily creates the row with
  defaults on first access if it doesn't exist yet.

Schema changes to any of the above are applied via Flask-Migrate — see
**Database migrations** earlier in this file for how to bring a database
up to date or add a new migration.

A card is only ever linked to the **current** visit it's issued for via
`card_id` — history for a returned card stays on the old `visits` row, and
the card becomes assignable again once its status flips back to
`available`.

## Known limitations / things to harden before wider deployment

- No authentication — anyone with network access to the app can view
  visitor photos and history, or check visitors in/out. Fine for a
  reception desk on a trusted LAN; add a login (e.g. Flask-Login) if it
  needs to be exposed more broadly. The `/kiosk` page hides links to the
  other pages (see **Kiosk mode**), but doesn't block direct URL access —
  it's a UI convenience, not a security boundary.
- The check-in card dropdown lists all "available" cards with no
  categorization — if you need per-visitor-type card ranges (e.g.
  contractor cards vs. guest cards), add a category field to `Card` and
  filter the dropdown in the `checkin` view in `app.py`.
- `/register/<token>` is public and unauthenticated by design (that's the
  point — attendees self-register), but it's also unthrottled: nothing
  stops someone from submitting it repeatedly. Fine for an internal/trusted
  event link, but add rate-limiting (e.g. Flask-Limiter) if the link might
  end up somewhere public.
- Pre-registrations aren't swept up by the **Data retention** purge — see
  **Seminar pre-registration** above — so they persist indefinitely unless
  removed by hand.
