# Setting up pgaudit for this app's database

pgaudit is a PostgreSQL extension that writes detailed audit records (who
ran what kind of statement, against which objects, when) to Postgres's own
server log -- separate from this app's own logging (see "Logging" in the
README, which covers application-level events like check-ins/checkouts).
Worth having alongside the encryption work (see "Data encryption" in the
README): pgaudit gives you a record of *database-level* access to the
`visits` table (including from anyone with direct DB access, not just
through this app), while the encryption protects the actual name/phone
values even if someone reads that access.

This file is a guide + copy-pasteable SQL, not a script to just run
blindly -- steps 1-2 need root/sudo on the Postgres *server* itself (which
may not be the same machine as this app, depending on your deployment),
and step 2 requires a Postgres restart.

## 1. Install the pgaudit package (on the Postgres server)

Ubuntu/Debian -- match the package to your installed Postgres major
version (check with `psql -c "SELECT version();"` if unsure):
```bash
sudo apt-get update
sudo apt-get install postgresql-<VERSION>-pgaudit
# e.g. postgresql-16-pgaudit for Postgres 16
```

RHEL/CentOS/Fedora (from the PGDG repo):
```bash
sudo dnf install pgaudit_<VERSION>
```

**Managed Postgres (RDS, Cloud SQL, Azure Database for PostgreSQL,
etc.):** pgaudit is commonly available as a supported extension, but
enabled differently -- through your provider's parameter group /
flag list rather than an OS package + `shared_preload_libraries` edit.
Check your provider's docs for "pgaudit" specifically; skip steps 1-2
below and go straight to step 3 once it's enabled on their end.

## 2. Enable it at the server level

pgaudit must be loaded at server start via `shared_preload_libraries`,
which means editing `postgresql.conf` and restarting Postgres -- it can't
be turned on with just `CREATE EXTENSION` the way most extensions can.

Find your `postgresql.conf` (commonly `/etc/postgresql/<VERSION>/main/postgresql.conf`
on Ubuntu/Debian), and add or edit:
```
shared_preload_libraries = 'pgaudit'
```
If `shared_preload_libraries` already has something in it (e.g. from
another extension), append rather than replace:
```
shared_preload_libraries = 'pg_stat_statements,pgaudit'
```
Then restart Postgres:
```bash
sudo systemctl restart postgresql
```

## 3. Create the extension and configure logging

Connect to this app's database (adjust the database name if you renamed
it -- see the note in `config.py` about `DB_NAME`) and run:
```sql
CREATE EXTENSION IF NOT EXISTS pgaudit;
```

Then set what gets logged. This app's main audit-relevant surface is the
`visits` table (which holds encrypted name/phone plus everything else
about each visit) and the `settings`/`cards`/`areas`/`plants` tables.
A reasonable starting point, applied at the database level so it covers
every connection this app makes:
```sql
ALTER DATABASE visitor_system SET pgaudit.log = 'write, ddl, role';
```
- `write` -- logs INSERT/UPDATE/DELETE (every check-in, checkout, card/
  area change, and the data-retention purge's deletes all fall under
  this).
- `ddl` -- logs schema changes (so `flask db upgrade` migrations show up
  in the audit log too).
- `role` -- logs role/permission changes (who was granted what DB access).

**Deliberately not included by default: `read`.** Logging every SELECT
is dramatically noisier (this app does a lot of routine reads -- loading
the check-in form, the plant switcher, etc.) and, for a low-traffic
internal kiosk tool, the write-level audit trail is usually what you
actually want for accountability (who created/changed/deleted what). Add
`read` to the list above if you specifically need to know who *viewed*
data, not just who changed it -- be ready for substantially larger log
volume if you do.

**Leave `pgaudit.log_parameter` at its default (off).** This app's
queries use bind parameters (via SQLAlchemy/psycopg2), and with
`log_parameter` off, pgaudit logs the statement shape (e.g. `UPDATE
visits SET visitor_name = $1 WHERE id = $2`) without the actual bound
values. Since `visitor_name`/`phone_number` are already encrypted
ciphertext by the time they reach Postgres (see "Data encryption" in the
README), turning `log_parameter` on wouldn't leak plaintext either way --
but it would bloat the audit log with encrypted blobs for no benefit, so
there's no reason to enable it here.

Restart the app's connection (or just wait for the next new connection --
`ALTER DATABASE ... SET` takes effect for new sessions) and confirm it's
working:
```sql
-- as a superuser, after a few app requests have gone through:
SELECT * FROM pg_extension WHERE extname = 'pgaudit';
```
and check the Postgres log itself (commonly
`/var/log/postgresql/postgresql-<VERSION>-main.log` on Ubuntu/Debian) for
`AUDIT:` lines.

## 4. Log rotation / retention

pgaudit writes into Postgres's own server log, governed by Postgres's own
`log_rotation_age`/`log_rotation_size`/`log_filename` settings in
`postgresql.conf` -- entirely separate from this app's own
`LOG_DIR`/`LOG_RETENTION_DAYS` (see "Logging" in the README), which only
covers application-level events. If you want the audit trail to persist
for a specific compliance-driven retention period, that's controlled on
the Postgres side (`postgresql.conf`'s logging settings, or shipping logs
to a separate log aggregation system), not by anything in this app.

## Optional: scope auditing to just the `visits` table

The `pgaudit.log` setting above applies at the database level (every
table). pgaudit also supports narrower *object audit logging* --
auditing specific tables/roles rather than everything -- via
`pgaudit.role` and `GRANT`. That's a more involved setup (see
[pgaudit's own README](https://github.com/pgaudit/pgaudit#object-audit-logging))
and is left as an option rather than the default here, since
database-level `write`/`ddl`/`role` logging already covers this app's
main audit need (the `visits` table, plus everything else) without the
extra GRANT-based configuration.
