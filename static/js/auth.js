function showAuthMessage(element, message, type) {
    if (!element) return;
    element.textContent = message;
    element.className = `alert ${type}`;
}

async function submitAuthForm(form) {
    const endpoint = form.dataset.endpoint;
    const messageEl = document.getElementById("auth-message");
    const submitBtn = form.querySelector('button[type="submit"]');
    const originalLabel = submitBtn ? submitBtn.textContent : "";
    const loadingText = (submitBtn && submitBtn.dataset.loadingText) || "Please wait...";

    const formData = new FormData(form);
    const payload = Object.fromEntries(formData.entries());

    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.classList.add("is-loading");
        submitBtn.textContent = loadingText;
    }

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

        if (data.pending || response.status === 202) {
            showAuthMessage(
                messageEl,
                data.message || "Registration submitted and pending administrator approval.",
                "pending"
            );
            form.reset();
            return;
        }

        showAuthMessage(messageEl, data.message || "Success!", "success");
        window.location.href = data.redirect_url || "/";
    } catch (_err) {
        showAuthMessage(messageEl, "Network error. Please try again.", "error");
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.classList.remove("is-loading");
            submitBtn.textContent = originalLabel;
        }
    }
}

document.addEventListener("DOMContentLoaded", () => {
    ["login-form", "register-form", "admin-register-form", "staff-register-form"].forEach(
        (formId) => {
            const form = document.getElementById(formId);
            if (!form) return;
            form.addEventListener("submit", (event) => {
                event.preventDefault();
                submitAuthForm(form);
            });
        }
    );

    const logoutBtn = document.getElementById("logout-btn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", async () => {
            const logoutUrl = logoutBtn.dataset.logoutUrl;
            await fetch(logoutUrl, { method: "POST" });
            window.location.href = "/";
        });
    }

    document.querySelectorAll(".portal-card").forEach((card) => {
        card.addEventListener("click", (event) => {
            if (event.target.closest("a, button")) return;
            const primaryLink = card.querySelector(".portal-card-actions a.btn-primary");
            if (primaryLink) {
                card.classList.add("is-pressed");
                setTimeout(() => {
                    window.location.href = primaryLink.href;
                }, 130);
            }
        });
    });
});
