// Rejects check-in submission if the phone number is longer than 15
// characters after stripping (), -, +, and spaces -- mirrors the server-side
// cleanup so staff get immediate feedback instead of a silent truncation.

const MAX_PHONE_LENGTH = 15;

function stripPhone(value) {
    return value.replace(/[()+\-\s]/g, "");
}

const checkinForm = document.getElementById("checkin-form");
const phoneInput = document.getElementById("phone_number");
const phoneError = document.getElementById("phone-error");

if (checkinForm && phoneInput) {
    checkinForm.addEventListener("submit", function (event) {
        const stripped = stripPhone(phoneInput.value);
        if (stripped.length > MAX_PHONE_LENGTH) {
            event.preventDefault();
            if (phoneError) {
                phoneError.textContent =
                    `Phone number is too long (${stripped.length} digits after removing (), -, +, and spaces -- max ${MAX_PHONE_LENGTH}).`;
            }
            phoneInput.focus();
        } else if (phoneError) {
            phoneError.textContent = "";
        }
    });

    phoneInput.addEventListener("input", function () {
        if (phoneError) phoneError.textContent = "";
    });
}
