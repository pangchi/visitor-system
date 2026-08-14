// Requires an explicit confirmation before a check-out actually submits,
// so a stray tap/click on the wrong row doesn't check someone out by
// accident.

document.querySelectorAll(".checkout-form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
        const name = form.dataset.visitorName || "this visitor";
        const confirmed = window.confirm(`Check out ${name}? This will mark them checked out and return their access card.`);
        if (!confirmed) {
            event.preventDefault();
        }
    });
});
