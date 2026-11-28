function showAuthMessage(element, message, type) {
    if (!element) return;
    element.textContent = message;
    element.className = `alert ${type}`;
}

async function submitAuthForm(form) {
    const endpoint = form.dataset.endpoint;
    const messageEl = document.getElementById("auth-message");
    const formData = new FormData(form);
    const payload = Object.fromEntries(formData.entries());

    try {
        const response = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await response.json();

        if (!response.ok) {
            showAuthMessage(messageEl, data.error || "Request failed.", "error");
            return;
        }

        showAuthMessage(messageEl, data.message || "Success!", "success");
        window.location.href = data.redirect_url || "/";
    } catch (_err) {
        showAuthMessage(messageEl, "Network error. Please try again.", "error");
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const loginForm = document.getElementById("login-form");
    if (loginForm) {
        loginForm.addEventListener("submit", (event) => {
            event.preventDefault();
            submitAuthForm(loginForm);
        });
    }

    const registerForm = document.getElementById("register-form");
    if (registerForm) {
        registerForm.addEventListener("submit", (event) => {
            event.preventDefault();
            submitAuthForm(registerForm);
        });
    }

    const logoutBtn = document.getElementById("logout-btn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", async () => {
            const logoutUrl = logoutBtn.dataset.logoutUrl;
            await fetch(logoutUrl, { method: "POST" });
            window.location.href = "/";
        });
    }
});
