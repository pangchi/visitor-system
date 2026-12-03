// Seminar pre-registration lookup on the check-in form: a type-to-search
// combobox over this plant's pending pre-registrations, plus a webcam
// QR scan button that matches the token printed on the attendee's
// confirmation page. Mirrors static/js/card_select.js's pattern, but is
// entirely optional (no pre-registrations -> this block isn't even
// rendered, see _checkin_form.html) and, on a match, pre-fills the
// visitor name/company/host fields rather than a single hidden field,
// since there's no fixed list of valid values to validate against the
// way there is for card numbers.

(function () {
    const dataEl = document.getElementById("available-preregs-data");
    const PREREGS = dataEl ? JSON.parse(dataEl.textContent || "[]") : [];
    if (PREREGS.length === 0) return;

    const searchInput = document.getElementById("prereg_search");
    const optionsList = document.getElementById("prereg-options");
    const preregIdInput = document.getElementById("prereg_id_input");
    const matchedInfo = document.getElementById("prereg-matched-info");

    const nameInput = document.getElementById("visitor_name");
    const companyInput = document.getElementById("company");
    const hostInput = document.getElementById("host");

    if (!searchInput || !preregIdInput) return;

    function applyPrereg(p) {
        preregIdInput.value = p.id;
        searchInput.value = p.visitor_name;
        if (nameInput) nameInput.value = p.visitor_name;
        if (companyInput && p.company) companyInput.value = p.company;
        if (hostInput && p.host) hostInput.value = p.host;
        if (matchedInfo) {
            matchedInfo.textContent = `Matched pre-registration for "${p.event_name}".`;
        }
        hideOptions();
    }

    function clearSelection() {
        preregIdInput.value = "";
        if (matchedInfo) matchedInfo.textContent = "";
    }

    function renderOptions(filterText) {
        const text = (filterText || "").trim().toLowerCase();
        if (!text) {
            hideOptions();
            return;
        }
        const matches = PREREGS.filter(function (p) {
            return p.visitor_name.toLowerCase().includes(text);
        });

        optionsList.innerHTML = "";

        if (matches.length === 0) {
            const empty = document.createElement("div");
            empty.className = "card-option card-option-empty";
            empty.textContent = "No matching pre-registration";
            optionsList.appendChild(empty);
        } else {
            matches.forEach(function (p) {
                const item = document.createElement("div");
                item.className = "card-option";
                item.textContent = `${p.visitor_name}${p.company ? " — " + p.company : ""} (${p.event_name})`;
                item.addEventListener("mousedown", function (e) {
                    e.preventDefault();
                    applyPrereg(p);
                });
                optionsList.appendChild(item);
            });
        }

        optionsList.style.display = "block";
    }

    function hideOptions() {
        optionsList.style.display = "none";
    }

    searchInput.addEventListener("input", function () {
        clearSelection();
        renderOptions(searchInput.value);
    });

    searchInput.addEventListener("blur", function () {
        setTimeout(hideOptions, 100);
    });

    document.addEventListener("click", function (e) {
        if (!e.target.closest(".card-picker") || !e.target.closest("#prereg_search")) {
            if (!e.target.closest("#prereg-options")) hideOptions();
        }
    });

    // ---- QR scanning ----
    const scanBtn = document.getElementById("scan-prereg-btn");
    const scannerPanel = document.getElementById("prereg-scanner-panel");
    const stopScanBtn = document.getElementById("prereg-stop-scan-btn");
    const scanError = document.getElementById("prereg-scan-error");
    const readerId = "prereg-qr-reader";

    let html5QrCode = null;
    let scanning = false;

    function findPreregByToken(decodedText) {
        const text = (decodedText || "").trim();
        return PREREGS.find(function (p) { return p.token === text; });
    }

    function stopScanner() {
        if (html5QrCode && scanning) {
            html5QrCode.stop().then(function () {
                html5QrCode.clear();
            }).catch(function () {});
        }
        scanning = false;
        if (scannerPanel) scannerPanel.style.display = "none";
    }

    function onScanSuccess(decodedText) {
        const match = findPreregByToken(decodedText);
        if (match) {
            applyPrereg(match);
            if (scanError) scanError.textContent = "";
            stopScanner();
        } else if (scanError) {
            scanError.textContent = "Scanned code doesn't match any pending pre-registration here.";
        }
    }

    function onScanFailure() {
        // Called continuously while no code is in frame -- expected, ignore.
    }

    if (scanBtn) {
        scanBtn.addEventListener("click", function () {
            if (typeof Html5Qrcode === "undefined") {
                if (scanError) {
                    scanError.textContent = "Scanner library failed to load.";
                }
                if (scannerPanel) scannerPanel.style.display = "block";
                return;
            }

            if (scannerPanel) scannerPanel.style.display = "block";
            if (scanError) scanError.textContent = "";

            html5QrCode = new Html5Qrcode(readerId);
            const config = { fps: 10, qrbox: 250 };

            html5QrCode
                .start({ facingMode: "environment" }, config, onScanSuccess, onScanFailure)
                .then(function () { scanning = true; })
                .catch(function (err) {
                    if (scanError) {
                        scanError.textContent = "Could not start the camera for scanning: " + err;
                    }
                });
        });
    }

    if (stopScanBtn) {
        stopScanBtn.addEventListener("click", stopScanner);
    }
})();
