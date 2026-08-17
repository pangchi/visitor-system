// Polls /health/db in the background and shows a persistent banner if the
// database becomes unreachable -- no page reload or manual check needed;
// the banner appears and clears itself automatically as connectivity
// changes. Included on every page (base.html, plus kiosk.html and
// select_plant.html, which don't extend base.html).

(function () {
    const CHECK_INTERVAL_MS = 15000; // 15 seconds
    // Set by each template via url_for('health_db'), so this works
    // correctly under a subfolder deployment (e.g. /visitor/health/db)
    // instead of hardcoding a root-relative path that would silently
    // request the wrong URL the same way an earlier bug did for the
    // face-detection model path -- see the comment on FACE_MODEL_BASE_URL
    // in webcam.js for the full story of why this matters.
    const HEALTH_URL = window.DB_HEALTH_URL || "/health/db";

    let banner = null;
    let consecutiveFailures = 0;
    // Require two consecutive failed checks before showing the banner, so
    // a single transient blip (a slow request, a brief network hiccup)
    // doesn't flash a scary warning at someone for no real reason. One
    // success immediately clears it, though -- no debounce needed to
    // reassure people the moment it's actually back.
    const FAILURE_THRESHOLD = 2;

    function ensureBanner() {
        if (banner) return banner;
        banner = document.createElement("div");
        banner.id = "db-health-banner";
        banner.setAttribute("role", "alert");
        banner.textContent =
            "\u26A0 Connection to the database was lost. Check-in, check-out, and other data-dependent actions may not work until it's restored. This message will clear on its own once the connection is back -- no need to reload.";
        banner.style.display = "none";
        document.body.insertBefore(banner, document.body.firstChild);
        return banner;
    }

    function showBanner() {
        ensureBanner().style.display = "block";
    }

    function hideBanner() {
        if (banner) banner.style.display = "none";
    }

    async function checkHealth() {
        try {
            const res = await fetch(HEALTH_URL, { cache: "no-store" });
            if (res.ok) {
                consecutiveFailures = 0;
                hideBanner();
            } else {
                consecutiveFailures++;
            }
        } catch (err) {
            consecutiveFailures++;
        }

        if (consecutiveFailures >= FAILURE_THRESHOLD) {
            showBanner();
        }
    }

    checkHealth();
    setInterval(checkHealth, CHECK_INTERVAL_MS);
})();
