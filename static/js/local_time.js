// Server-rendered timestamps are sent as UTC (see utc_iso() in app.py) so
// every browser displays them in its own local timezone instead of the
// server's. Any element with class="local-time" and a data-utc="<ISO
// UTC string>" attribute gets its text replaced on load with the
// equivalent local date/time, in ISO 8601 format (YYYY-MM-DDTHH:MM+HH:MM)
// shifted to the viewer's timezone, with that timezone's own UTC offset
// made explicit so the result is unambiguous rather than looking like UTC.

function pad(n) {
    return String(n).padStart(2, "0");
}

function formatOffset(date) {
    // getTimezoneOffset() returns minutes *behind* UTC (positive when
    // local time is behind, e.g. +300 for UTC-5) -- ISO 8601 wants the
    // opposite sign convention, so it's negated here.
    const offsetMinutes = -date.getTimezoneOffset();
    const sign = offsetMinutes >= 0 ? "+" : "-";
    const abs = Math.abs(offsetMinutes);
    const hours = pad(Math.floor(abs / 60));
    const minutes = pad(abs % 60);
    return `${sign}${hours}:${minutes}`;
}

function formatLocal(date) {
    const year = date.getFullYear();
    const month = pad(date.getMonth() + 1);
    const day = pad(date.getDate());
    const hours = pad(date.getHours());
    const minutes = pad(date.getMinutes());
    return `${year}-${month}-${day}T${hours}:${minutes}${formatOffset(date)}`;
}

function renderLocalTimes(root) {
    (root || document).querySelectorAll(".local-time[data-utc]").forEach(function (el) {
        const iso = el.getAttribute("data-utc");
        if (!iso) return;
        const date = new Date(iso);
        if (isNaN(date.getTime())) return; // leave the server-rendered fallback text as-is
        el.textContent = formatLocal(date);
    });
}

document.addEventListener("DOMContentLoaded", function () {
    renderLocalTimes(document);
});
