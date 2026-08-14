// Access-card picker: a type-to-search combobox backed by the plant's
// currently available cards, plus a webcam QR/barcode scan button that
// fills the same field when a card's code is scanned.

(function () {
    const dataEl = document.getElementById("available-cards-data");
    const CARDS = dataEl ? JSON.parse(dataEl.textContent || "[]") : [];

    const searchInput = document.getElementById("card_search");
    const optionsList = document.getElementById("card-options");
    const cardIdInput = document.getElementById("card_id_input");
    const cardError = document.getElementById("card-error");
    const checkinForm = document.getElementById("checkin-form");

    if (!searchInput || !cardIdInput) return;

    function clearSelection() {
        cardIdInput.value = "";
    }

    function selectCard(card) {
        cardIdInput.value = card.id;
        searchInput.value = card.card_number;
        if (cardError) cardError.textContent = "";
        hideOptions();
    }

    function renderOptions(filterText) {
        const text = (filterText || "").trim().toLowerCase();
        const matches = CARDS.filter(function (c) {
            return c.card_number.toLowerCase().includes(text);
        });

        optionsList.innerHTML = "";

        if (matches.length === 0) {
            const empty = document.createElement("div");
            empty.className = "card-option card-option-empty";
            empty.textContent = "No matching cards";
            optionsList.appendChild(empty);
        } else {
            matches.forEach(function (c) {
                const item = document.createElement("div");
                item.className = "card-option";
                item.textContent = c.card_number;
                item.addEventListener("mousedown", function (e) {
                    // mousedown fires before the input's blur, so the click
                    // still registers even though we hide the list on blur.
                    e.preventDefault();
                    selectCard(c);
                });
                optionsList.appendChild(item);
            });
        }

        optionsList.style.display = "block";
    }

    function hideOptions() {
        optionsList.style.display = "none";
    }

    searchInput.addEventListener("focus", function () {
        renderOptions(searchInput.value);
    });

    searchInput.addEventListener("input", function () {
        // Typing invalidates any previously selected card until they pick
        // an exact match again from the list or a scan fills it in.
        clearSelection();
        if (cardError) cardError.textContent = "";
        renderOptions(searchInput.value);
    });

    searchInput.addEventListener("blur", function () {
        // Slight delay so a mousedown on an option can still fire first.
        setTimeout(function () {
            hideOptions();
            if (searchInput.value.trim() && !cardIdInput.value) {
                if (cardError) {
                    cardError.textContent = "Invalid card number. Please select a card from the dropdown list.";
                }
            }
        }, 100);
    });

    document.addEventListener("click", function (e) {
        if (!e.target.closest(".card-picker")) {
            hideOptions();
        }
    });

    // ---- form submit validation ----
    if (checkinForm) {
        checkinForm.addEventListener("submit", function (e) {
            if (!cardIdInput.value) {
                e.preventDefault();
                if (cardError) {
                    cardError.textContent = "Invalid card number. Please select a card from the dropdown list.";
                }
                searchInput.focus();
            }
        });
    }

    // ---- QR / barcode scanning ----
    const scanBtn = document.getElementById("scan-card-btn");
    const scannerPanel = document.getElementById("scanner-panel");
    const stopScanBtn = document.getElementById("stop-scan-btn");
    const scanError = document.getElementById("scan-error");
    const readerId = "qr-reader";

    let html5QrCode = null;
    let scanning = false;

    function findCardByCode(decodedText) {
        const text = (decodedText || "").trim();
        let match = CARDS.find(function (c) { return c.card_number === text; });
        if (!match) {
            // Fall back to a loose match in case the code has extra
            // characters (e.g. a prefix) around the printed card number.
            match = CARDS.find(function (c) {
                return text.includes(c.card_number) || c.card_number.includes(text);
            });
        }
        return match;
    }

    function stopScanner() {
        if (html5QrCode && scanning) {
            html5QrCode.stop().then(function () {
                html5QrCode.clear();
            }).catch(function () {
                // ignore stop errors (e.g. already stopped)
            });
        }
        scanning = false;
        if (scannerPanel) scannerPanel.style.display = "none";
    }

    function onScanSuccess(decodedText) {
        const match = findCardByCode(decodedText);
        if (match) {
            selectCard(match);
            if (scanError) scanError.textContent = "";
            stopScanner();
        } else if (scanError) {
            scanError.textContent = `Scanned code "${decodedText}" doesn't match any available card here.`;
        }
    }

    function onScanFailure() {
        // Called continuously while no code is detected in frame -- expected, ignore.
    }

    if (scanBtn) {
        scanBtn.addEventListener("click", function () {
            if (typeof Html5Qrcode === "undefined") {
                if (scanError) {
                    scanError.textContent = "Scanner library failed to load (check network access to unpkg.com).";
                }
                if (scannerPanel) scannerPanel.style.display = "block";
                return;
            }

            if (scannerPanel) scannerPanel.style.display = "block";
            if (scanError) scanError.textContent = "";

            html5QrCode = new Html5Qrcode(readerId);
            const config = {
                fps: 10,
                qrbox: 250,
                formatsToSupport: [
                    Html5QrcodeSupportedFormats.QR_CODE,
                    Html5QrcodeSupportedFormats.CODE_128,
                    Html5QrcodeSupportedFormats.CODE_39,
                    Html5QrcodeSupportedFormats.CODE_93,
                    Html5QrcodeSupportedFormats.EAN_13,
                    Html5QrcodeSupportedFormats.EAN_8,
                    Html5QrcodeSupportedFormats.UPC_A,
                    Html5QrcodeSupportedFormats.UPC_E,
                    Html5QrcodeSupportedFormats.ITF,
                    Html5QrcodeSupportedFormats.CODABAR,
                ],
            };

            html5QrCode
                .start({ facingMode: "environment" }, config, onScanSuccess, onScanFailure)
                .then(function () {
                    scanning = true;
                })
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
