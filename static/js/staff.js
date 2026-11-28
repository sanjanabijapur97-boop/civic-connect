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

function showStaffAlert(el, message, type) {
    if (!el) return;
    el.textContent = message;
    el.className = `alert ${type}`;
}

function hideStaffAlert(el) {
    if (!el) return;
    el.textContent = "";
    el.className = "alert hidden";
}

function updateStaffSummary(summary) {
    if (!summary) return;
    const totalEl = document.getElementById("staff-stat-total");
    const pendingEl = document.getElementById("staff-stat-pending");
    const progressEl = document.getElementById("staff-stat-in-progress");
    const resolvedEl = document.getElementById("staff-stat-resolved");

    if (totalEl) totalEl.textContent = summary.total_assigned;
    if (pendingEl) pendingEl.textContent = summary.pending;
    if (progressEl) progressEl.textContent = summary.in_progress;
    if (resolvedEl) resolvedEl.textContent = summary.resolved;
}

function renderStaffTable(complaints) {
    const tbody = document.getElementById("staff-complaints-tbody");
    const countEl = document.getElementById("staff-visible-count");
    if (!tbody) return;

    if (countEl) countEl.textContent = String(complaints.length);

    if (!complaints.length) {
        tbody.innerHTML = `
            <tr>
                <td colspan="7" class="empty-cell">No assigned complaints match your current filter.</td>
            </tr>
        `;
        return;
    }

    tbody.innerHTML = complaints
        .map((item) => {
            const startBtn =
                item.status === "Assigned"
                    ? `<button type="button" class="btn btn-secondary btn-sm staff-quick-start-btn" data-complaint-id="${item.id}">Start Work</button>`
                    : "";
            return `
                <tr data-complaint-id="${item.id}">
                    <td><span class="complaint-code">${escapeHtml(item.complaint_code)}</span></td>
                    <td>
                        <div class="table-title">${escapeHtml(item.title)}</div>
                        <div class="table-sub">${escapeHtml(item.location_text)}</div>
                    </td>
                    <td><span class="category-chip">${escapeHtml(item.category)}</span></td>
                    <td>
                        <div>${escapeHtml(item.citizen_name)}</div>
                        <div class="table-sub">${escapeHtml(item.citizen_uid)}</div>
                    </td>
                    <td>
                        <span class="status-badge status-${statusSlug(item.status)}">
                            ${escapeHtml(item.status)}
                        </span>
                    </td>
                    <td class="table-sub">${escapeHtml((item.updated_at || "").slice(0, 16))}</td>
                    <td>
                        <div class="table-actions">
                            <button type="button" class="btn btn-primary btn-sm staff-detail-btn" data-complaint-id="${item.id}">View Details</button>
                            ${startBtn}
                        </div>
                    </td>
                </tr>
            `;
        })
        .join("");
}

document.addEventListener("DOMContentLoaded", () => {
    const filterContainer = document.querySelector(".staff-filter-controls");
    const searchInput = document.getElementById("staff-search");
    const statusSelect = document.getElementById("staff-filter-status");
    const tbody = document.getElementById("staff-complaints-tbody");
    const globalAlert = document.getElementById("staff-global-alert");

    const modal = document.getElementById("staff-detail-modal");
    const closeModalBtn = document.getElementById("staff-close-modal-btn");
    const modalAlert = document.getElementById("staff-modal-alert");
    const startRow = document.getElementById("staff-start-work-row");
    const startBtn = document.getElementById("staff-start-work-btn");
    const resolveForm = document.getElementById("staff-resolve-form");
    const resolutionInput = document.getElementById("staff-resolution-note");
    const resolveBtn = document.getElementById("staff-resolve-btn");
    const actionsBox = document.getElementById("staff-actions-box");

    let activeComplaintId = null;
    let searchTimer = null;
    let staffDetailMap = null;
    let staffDetailMarker = null;

    function buildOsmUrl(lat, lng) {
        const fLat = Number(lat).toFixed(6);
        const fLng = Number(lng).toFixed(6);
        return `https://www.openstreetmap.org/?mlat=${fLat}&mlon=${fLng}#map=17/${fLat}/${fLng}`;
    }

    function renderStaffDetailMap(lat, lng) {
        const mapBlock = document.getElementById("staff-modal-map-block");
        const mapEl = document.getElementById("staff-detail-map");
        const viewLink = document.getElementById("staff-view-on-map");
        const coordsSpan = document.getElementById("staff-modal-coordinates");

        const hasCoords = lat !== null && lat !== undefined && lng !== null && lng !== undefined;
        if (!hasCoords) {
            if (coordsSpan) coordsSpan.textContent = "Not provided";
            if (mapBlock) mapBlock.classList.add("hidden");
            return;
        }

        const nLat = Number(lat);
        const nLng = Number(lng);
        if (coordsSpan) coordsSpan.textContent = `${nLat.toFixed(6)}, ${nLng.toFixed(6)}`;
        if (viewLink) viewLink.href = buildOsmUrl(nLat, nLng);
        if (mapBlock) mapBlock.classList.remove("hidden");

        if (!mapEl || typeof L === "undefined") return;
        if (!staffDetailMap) {
            staffDetailMap = L.map(mapEl).setView([nLat, nLng], 15);
            L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
                maxZoom: 19,
                attribution: "&copy; OpenStreetMap contributors",
            }).addTo(staffDetailMap);
            staffDetailMarker = L.marker([nLat, nLng]).addTo(staffDetailMap);
        } else {
            staffDetailMap.setView([nLat, nLng], 15);
            staffDetailMarker.setLatLng([nLat, nLng]);
        }
        setTimeout(() => {
            if (staffDetailMap) staffDetailMap.invalidateSize();
        }, 80);
    }

    async function fetchStaffComplaints() {
        if (!filterContainer) return;
        const params = new URLSearchParams();
        if (searchInput && searchInput.value.trim()) {
            params.set("q", searchInput.value.trim());
        }
        if (statusSelect && statusSelect.value) {
            params.set("status", statusSelect.value);
        }

        const url = `${filterContainer.dataset.apiUrl}?${params.toString()}`;
        const response = await fetch(url);
        if (!response.ok) return;
        const data = await response.json();
        updateStaffSummary(data.summary);
        renderStaffTable(data.complaints || []);
    }

    function populateStaffModal(complaint) {
        activeComplaintId = complaint.id;
        document.getElementById("staff-modal-code").textContent = complaint.complaint_code;
        const statusEl = document.getElementById("staff-modal-status");
        statusEl.textContent = complaint.status;
        statusEl.className = `status-badge status-${statusSlug(complaint.status)}`;

        document.getElementById("staff-modal-title").textContent = complaint.title;
        document.getElementById("staff-modal-category").textContent = complaint.category;
        document.getElementById("staff-modal-created-at").textContent = (complaint.created_at || "").slice(0, 16);
        document.getElementById("staff-modal-location").textContent = complaint.location_text;
        document.getElementById("staff-modal-citizen").textContent =
            `${complaint.citizen_name} (${complaint.citizen_uid})`;
        document.getElementById("staff-modal-department").textContent =
            complaint.department_name || "Unassigned";
        document.getElementById("staff-modal-description").textContent = complaint.description;
        renderStaffDetailMap(complaint.latitude, complaint.longitude);

        const imgBlock = document.getElementById("staff-modal-image-block");
        const imgEl = document.getElementById("staff-modal-image");
        if (complaint.photo_url) {
            imgEl.src = complaint.photo_url;
            imgBlock.classList.remove("hidden");
        } else {
            imgEl.removeAttribute("src");
            imgBlock.classList.add("hidden");
        }

        const resDisplay = document.getElementById("staff-resolution-display");
        const resText = document.getElementById("staff-resolution-text");
        if (complaint.resolution_note) {
            resText.textContent = complaint.resolution_note;
            resDisplay.classList.remove("hidden");
        } else {
            resText.textContent = "";
            resDisplay.classList.add("hidden");
        }

        if (complaint.status === "Resolved") {
            actionsBox.classList.add("hidden");
        } else {
            actionsBox.classList.remove("hidden");
            if (complaint.status === "Assigned") {
                startRow.classList.remove("hidden");
            } else {
                startRow.classList.add("hidden");
            }
        }

        if (resolutionInput) resolutionInput.value = "";

        const historyList = document.getElementById("staff-modal-history");
        const history = complaint.status_history || [];
        historyList.innerHTML = history.length
            ? history
                  .map(
                      (entry) => `
                    <li>
                        <strong>${escapeHtml(entry.new_status)}</strong>
                        <span>&middot; ${escapeHtml((entry.changed_at || "").slice(0, 16))}</span>
                        <span>by ${escapeHtml(entry.changed_by_name)}</span>
                        ${entry.note ? `<div class="table-sub">${escapeHtml(entry.note)}</div>` : ""}
                    </li>
                `
                  )
                  .join("")
            : "<li>No status history recorded.</li>";
    }

    async function openStaffModal(complaintId) {
        hideStaffAlert(modalAlert);
        const response = await fetch(`/api/staff/complaints/${complaintId}`);
        const data = await response.json();
        if (!response.ok) {
            showStaffAlert(globalAlert, data.error || "Unable to load complaint details.", "error");
            return;
        }
        populateStaffModal(data.complaint);
        modal.classList.remove("hidden");
        if (staffDetailMap) {
            setTimeout(() => staffDetailMap.invalidateSize(), 100);
        }
    }

    async function startWork(complaintId, fromModal = false) {
        const targetAlert = fromModal ? modalAlert : globalAlert;
        const response = await fetch(`/api/staff/complaints/${complaintId}/start`, {
            method: "POST",
        });
        const data = await response.json();

        if (!response.ok) {
            showStaffAlert(targetAlert, data.error || "Failed to start work.", "error");
            return;
        }

        if (fromModal) {
            populateStaffModal(data.complaint);
            showStaffAlert(modalAlert, data.message, "success");
        }
        showStaffAlert(globalAlert, data.message, "success");
        updateStaffSummary(data.summary);
        await fetchStaffComplaints();
    }

    if (tbody) {
        tbody.addEventListener("click", (event) => {
            const detailBtn = event.target.closest(".staff-detail-btn");
            if (detailBtn) {
                openStaffModal(detailBtn.dataset.complaintId);
                return;
            }
            const quickStartBtn = event.target.closest(".staff-quick-start-btn");
            if (quickStartBtn) {
                startWork(quickStartBtn.dataset.complaintId, false);
            }
        });
    }

    if (closeModalBtn) {
        closeModalBtn.addEventListener("click", () => {
            modal.classList.add("hidden");
            activeComplaintId = null;
        });
    }

    if (modal) {
        modal.addEventListener("click", (event) => {
            if (event.target === modal) {
                modal.classList.add("hidden");
                activeComplaintId = null;
            }
        });
    }

    if (startBtn) {
        startBtn.addEventListener("click", async () => {
            if (!activeComplaintId) return;
            startBtn.disabled = true;
            try {
                await startWork(activeComplaintId, true);
            } finally {
                startBtn.disabled = false;
            }
        });
    }

    if (resolveForm) {
        resolveForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (!activeComplaintId) return;

            const note = resolutionInput ? resolutionInput.value.trim() : "";
            if (note.length < 5) {
                showStaffAlert(modalAlert, "Resolution note must be at least 5 characters.", "error");
                return;
            }

            if (resolveBtn) resolveBtn.disabled = true;
            try {
                const response = await fetch(`/api/staff/complaints/${activeComplaintId}/resolve`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ resolution_note: note }),
                });
                const data = await response.json();

                if (!response.ok) {
                    showStaffAlert(modalAlert, data.error || "Failed to resolve complaint.", "error");
                    return;
                }

                populateStaffModal(data.complaint);
                showStaffAlert(modalAlert, data.message, "success");
                showStaffAlert(globalAlert, data.message, "success");
                updateStaffSummary(data.summary);
                await fetchStaffComplaints();
            } catch (_err) {
                showStaffAlert(modalAlert, "Network error while resolving complaint.", "error");
            } finally {
                if (resolveBtn) resolveBtn.disabled = false;
            }
        });
    }

    if (searchInput) {
        searchInput.addEventListener("input", () => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(fetchStaffComplaints, 220);
        });
    }
    if (statusSelect) statusSelect.addEventListener("change", fetchStaffComplaints);
});
