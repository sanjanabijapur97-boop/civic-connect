/* Shared presentation helpers used by the citizen, admin, and staff pages. */
function escapeHtml(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function statusSlug(status) {
    return String(status || "").toLowerCase().replace(/\s+/g, "-");
}

function buildOsmUrl(lat, lng) {
    const latitude = Number(lat).toFixed(6);
    const longitude = Number(lng).toFixed(6);
    return `https://www.openstreetmap.org/?mlat=${latitude}&mlon=${longitude}#map=17/${latitude}/${longitude}`;
}
