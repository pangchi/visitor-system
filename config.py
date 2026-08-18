import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PHOTO_DIR = os.path.join(BASE_DIR, "photos")

# App version, shown in the UI footer and returned by /health/db. Read
# from the VERSION file (a single line, e.g. "1.0.0") rather than hardcoded
# here, so bumping it for a release doesn't require touching any .py file --
# just edit VERSION. Falls back to "unknown" rather than failing to start
# if the file is somehow missing (e.g. a stripped-down deployment archive).
try:
    with open(os.path.join(BASE_DIR, "VERSION")) as _f:
        APP_VERSION = _f.read().strip() or "unknown"
except OSError:
    APP_VERSION = "unknown"

# Build date, shown alongside APP_VERSION in the footer and in /health/db --
# same file-based pattern as VERSION (a single line, ISO 8601 date+time
# with a UTC offset, e.g. "2026-08-18T01:51:58+00:00" -- local server
# time, not forced to UTC, hence a real offset rather than a literal "Z"
# (which would only be correct for true UTC/Zulu time). Update both files
# together when cutting a release; this is a plain timestamp maintained by
# hand, not auto-derived from a commit or file timestamp.
try:
    with open(os.path.join(BASE_DIR, "BUILD_DATE")) as _f:
        BUILD_DATE = _f.read().strip() or "unknown"
except OSError:
    BUILD_DATE = "unknown"

# Sibling directory to the app folder by default (e.g. app in
# /opt/visitor-system -> logs in /opt/visitor-system_logs), so log files
# survive a redeploy that replaces the app directory, and don't end up in
# a tmpfs mount like /run. Override with the LOG_DIR env var if you want
# them somewhere else (e.g. a dedicated log volume).
LOG_DIR = os.path.abspath(
    os.environ.get("LOG_DIR", os.path.join(BASE_DIR, "..", "visitor-system_logs"))
)
# How many rotated daily log files to keep before the oldest is deleted.
LOG_RETENTION_DAYS = int(os.environ.get("LOG_RETENTION_DAYS", "90"))

DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = os.environ.get("DB_PORT", "5432")
# Deliberately keeps the underscore (not "visitor-system") even though
# every other path/name in this project uses hyphens -- a hyphen isn't
# valid in an unquoted Postgres identifier, so `CREATE DATABASE
# visitor-system;` is a syntax error (it would need to be quoted as
# "visitor-system" everywhere, including in this connection string).
# Using an underscore here sidesteps that entirely. Override via DB_NAME
# if your actual database is named something else regardless.
DB_NAME = os.environ.get("DB_NAME", "visitor_system")
DB_USER = os.environ.get("DB_USER", "postgres")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "postgres")

SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
)

SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")
