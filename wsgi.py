"""WSGI entrypoint for running this app under Gunicorn in production.

Local development still uses `python app.py` (the Flask dev server, always
at the domain root). This file is what Gunicorn imports instead, and is
where production-only concerns live: trusting the reverse proxy's
forwarded headers, and making the app aware it might be mounted under a
subfolder (e.g. https://host/visitor/) rather than served at the domain
root.

Usage (see README "Production deployment" for the full guide):
    gunicorn --workers 3 --bind unix:/run/visitor-system/visitor-system.sock wsgi:app
"""
import os

from werkzeug.middleware.proxy_fix import ProxyFix

from app import app as flask_app
from crypto import validate_encryption_key

# Fails fast with a clear message if DATA_ENCRYPTION_KEY is missing or
# invalid, rather than the first time a visitor checks in -- this runs once
# when Gunicorn imports this module, before any worker starts serving
# requests.
validate_encryption_key()


class PrefixMiddleware:
    """Sets SCRIPT_NAME to a known URL prefix, so url_for()-generated
    links, redirects, and static asset URLs all come out correctly
    prefixed (e.g. /visitor/checkin instead of /checkin) when the app is
    deployed under a subfolder.

    This expects Apache's ProxyPass to have already stripped the prefix
    off PATH_INFO before forwarding (see deploy/apache-visitor-system.conf,
    which proxies /visitor/ to http://localhost/ -- root, not /visitor/ --
    so a request for /visitor/checkin arrives here as plain /checkin).
    Because of that, this middleware doesn't need to detect or strip
    anything from the path itself; it just unconditionally declares
    SCRIPT_NAME from the URL_PREFIX env var, trusting Apache's own
    <Location>/ProxyPass matching to guarantee PATH_INFO is already
    app-relative. No forwarded header is read or required.

    (An earlier version of this middleware derived the prefix by matching
    it against PATH_INFO instead, paired with a non-stripping ProxyPass
    target that forwarded the full /visitor/... path -- functionally
    equivalent in theory, but that combination triggered a silent
    proxying failure on at least one real Apache/mod_proxy setup this was
    deployed against, for reasons that weren't fully diagnosed. This
    stripping-based version instead mirrors a Unix-socket + subfolder
    proxy pattern already confirmed working on that same server for a
    different app, so if you're choosing between the two approaches from
    scratch, this one has a real-world track record behind it.)

    Set via the URL_PREFIX env var (e.g. "/visitor"); leave it unset (or
    empty) for a domain-root deployment, which behaves as a no-op here.
    """

    def __init__(self, wsgi_app, prefix=""):
        self.wsgi_app = wsgi_app
        self.prefix = prefix.rstrip("/")

    def __call__(self, environ, start_response):
        if self.prefix:
            environ["SCRIPT_NAME"] = self.prefix
        return self.wsgi_app(environ, start_response)


URL_PREFIX = os.environ.get("URL_PREFIX", "")

# Trust one hop of these forwarded headers from Apache: real client IP,
# scheme (http vs https, so url_for(_external=True) and any "are we on
# https" checks are correct), and public hostname.
flask_app.wsgi_app = ProxyFix(flask_app.wsgi_app, x_for=1, x_proto=1, x_host=1)
flask_app.wsgi_app = PrefixMiddleware(flask_app.wsgi_app, prefix=URL_PREFIX)

app = flask_app
