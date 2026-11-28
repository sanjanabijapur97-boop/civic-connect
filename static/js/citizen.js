const ALLOWED_EXTENSIONS = ["png", "jpg", "jpeg", "webp"];
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;

function escapeHtml(value) {
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function statusSlug(status) {
    return String(status || "").toLowerCase().replace(/\s+/g, "-");
}

function showComplaintAlert(messageHtml, type) {
    const alertEl = document.getElementById("complaint-alert");
    if (!alertEl) return;
    alertEl.innerHTML = messageHtml;
    alertEl.className = `alert ${type}`;
}

function updateSummaryCards(summary) {
    if (!summary) return;
    const totalEl = document.getElementById("stat-total");
    const pendingEl = document.getElementById("stat-pending");
    const progressEl = document.getElementById("stat-in-progress");
    const resolvedEl = document.getElementById("stat-resolved");

    if (totalEl) totalEl.textContent = summary.total;
    if (pendingEl) pendingEl.textContent = summary.pending;
    if (progressEl) progressEl.textContent = summary.in_progress;
    if (resolvedEl) resolvedEl.textContent = summary.resolved;
}

function prependRecentComplaint(complaint) {
    const listEl = document.getElementById("recent-complaints-list");
    if (!listEl) return;

    const emptyEl = document.getElementById("empty-recent-state");
    if (emptyEl) emptyEl.remove();

    const article = document.createElement("article");
    article.className = "complaint-row";
    article.innerHTML = `
        <div class="complaint-row-main">
            <div class="complaint-top-meta">
                <span class="complaint-code">${escapeHtml(complaint.complaint_code)}</span>
                <span class="category-chip">${escapeHtml(complaint.category)}</span>
                <span class="status-badge status-${statusSlug(complaint.status)}">${escapeHtml(complaint.status)}</span>
            </div>
            <h3>${escapeHtml(complaint.title)}</h3>
            <p class="complaint-location">${escapeHtml(complaint.location_text)}</p>
        </div>
        <div class="complaint-row-date">${escapeHtml((complaint.created_at || "").slice(0, 16))}</div>
    `;
    listEl.prepend(article);

    while (listEl.children.length > 5) {
        listEl.lastElementChild.remove();
    }
}

function validateImageFile(file) {
    if (!file) return null;
    const parts = file.name.split(".");
    const ext = parts.length > 1 ? parts.pop().toLowerCase() : "";
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
        return "Invalid image type. Please select a PNG, JPG, JPEG, or WEBP file.";
    }
    if (file.size > MAX_IMAGE_BYTES) {
        return "Image file exceeds the 5 MB size limit.";
    }
    return null;
}

function renderComplaintsGrid(complaints) {
    const container = document.getElementById("my-complaints-container");
    const countEl = document.getElementById("visible-count");
    if (!container) return;

    if (countEl) countEl.textContent = String(complaints.length);

    if (!complaints.length) {
        container.innerHTML = `
            <div class="card empty-state">
                <h2>No matching complaints found</h2>
                <p class="subtitle">Try clearing filters or submit a new complaint from the dashboard.</p>
                <a href="/citizen#create" class="btn btn-primary">Create Complaint</a>
            </div>
        `;
        return;
    }

    container.innerHTML = complaints
        .map((item) => {
            const thumbHtml = item.photo_url
                ? `<div class="complaint-thumb"><img src="${escapeHtml(item.photo_url)}" alt="Complaint evidence for ${escapeHtml(item.complaint_code)}"></div>`
                : "";
            const deptHtml = item.department_name
                ? `<span>Department: <strong>${escapeHtml(item.department_name)}</strong></span>`
                : "";
            const resolutionHtml = item.resolution_note
                ? `<div class="resolution-box"><strong>Resolution Note:</strong> ${escapeHtml(item.resolution_note)}</div>`
                : "";

            return `
                <article class="card complaint-card">
                    <div class="complaint-top-meta">
                        <span class="complaint-code">${escapeHtml(item.complaint_code)}</span>
                        <span class="status-badge status-${statusSlug(item.status)}">${escapeHtml(item.status)}</span>
                    </div>
                    <h2>${escapeHtml(item.title)}</h2>
                    <div class="complaint-meta-line">
                        <span class="category-chip">${escapeHtml(item.category)}</span>
                        <span>${escapeHtml(item.location_text)}</span>
                    </div>
                    <p class="complaint-desc">${escapeHtml(item.description)}</p>
                    ${thumbHtml}
                    <div class="complaint-footer">
                        <span>Submitted: ${escapeHtml((item.created_at || "").slice(0, 16))}</span>
                        ${deptHtml}
                    </div>
                    ${resolutionHtml}
                </article>
            `;
        })
        .join("");
}

document.addEventListener("DOMContentLoaded", () => {
    const createBtn = document.getElementById("create-complaint-btn");
    const closeBtn = document.getElementById("close-complaint-form-btn");
    const formSection = document.getElementById("complaint-form-section");
    const complaintForm = document.getElementById("complaint-form");
    const imageInput = document.getElementById("complaint-image");
    const previewWrapper = document.getElementById("image-preview-wrapper");
    const previewImg = document.getElementById("image-preview");
    const clearImgBtn = document.getElementById("clear-image-btn");

    function openFormSection() {
        if (!formSection) return;
        formSection.classList.remove("hidden");
        formSection.scrollIntoView({ behavior: "smooth", block: "start" });
        const titleInput = document.getElementById("complaint-title");
        if (titleInput) titleInput.focus();
    }

    if (window.location.hash === "#create") {
        openFormSection();
    }

    if (createBtn && formSection) {
        createBtn.addEventListener("click", openFormSection);
    }

    if (closeBtn && formSection) {
        closeBtn.addEventListener("click", () => {
            formSection.classList.add("hidden");
        });
    }

    function clearSelectedImage() {
        if (imageInput) imageInput.value = "";
        if (previewImg) previewImg.removeAttribute("src");
        if (previewWrapper) previewWrapper.classList.add("hidden");
    }

    if (clearImgBtn) {
        clearImgBtn.addEventListener("click", clearSelectedImage);
    }

    if (imageInput) {
        imageInput.addEventListener("change", () => {
            const file = imageInput.files[0];
            if (!file) {
                clearSelectedImage();
                return;
            }
            const err = validateImageFile(file);
            if (err) {
                showComplaintAlert(escapeHtml(err), "error");
                clearSelectedImage();
                return;
            }
            const reader = new FileReader();
            reader.onload = (e) => {
                if (previewImg) previewImg.src = e.target.result;
                if (previewWrapper) previewWrapper.classList.remove("hidden");
            };
            reader.readAsDataURL(file);
        });
    }

    if (complaintForm) {
        complaintForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            const submitBtn = document.getElementById("submit-complaint-btn");
            const file = imageInput && imageInput.files[0];
            const imageError = validateImageFile(file);
            if (imageError) {
                showComplaintAlert(escapeHtml(imageError), "error");
                return;
            }

            const formData = new FormData(complaintForm);
            if (submitBtn) submitBtn.disabled = true;

            try {
                const response = await fetch(complaintForm.dataset.endpoint, {
                    method: "POST",
                    body: formData,
                });
                const data = await response.json();

                if (!response.ok) {
                    showComplaintAlert(escapeHtml(data.error || "Could not submit complaint."), "error");
                    return;
                }

                const complaint = data.complaint;
                showComplaintAlert(
                    `Complaint submitted successfully! Your unique Complaint ID is <strong>${escapeHtml(complaint.complaint_code)}</strong> (Status: <strong>${escapeHtml(complaint.status)}</strong>). <a href="/citizen/complaints">View in My Complaints</a>`,
                    "success"
                );
                updateSummaryCards(data.summary);
                prependRecentComplaint(complaint);
                complaintForm.reset();
                clearSelectedImage();
            } catch (_err) {
                showComplaintAlert("Network error while submitting complaint. Please try again.", "error");
            } finally {
                if (submitBtn) submitBtn.disabled = false;
            }
        });
    }

    const filterControls = document.querySelector(".filter-controls");
    const statusFilter = document.getElementById("filter-status");
    const categoryFilter = document.getElementById("filter-category");

    async function applyFilters() {
        if (!filterControls) return;
        const params = new URLSearchParams();
        if (statusFilter && statusFilter.value) params.set("status", statusFilter.value);
        if (categoryFilter && categoryFilter.value) params.set("category", categoryFilter.value);

        const url = `${filterControls.dataset.apiUrl}?${params.toString()}`;
        const response = await fetch(url);
        if (!response.ok) return;
        const data = await response.json();
        renderComplaintsGrid(data.complaints || []);
    }

    if (statusFilter) statusFilter.addEventListener("change", applyFilters);
    if (categoryFilter) categoryFilter.addEventListener("change", applyFilters);
});
