function showAlert(el, message, type) {
    if (!el) return;
    el.textContent = message;
    el.className = `alert ${type}`;
}

function hideAlert(el) {
    if (!el) return;
    el.textContent = "";
    el.className = "alert hidden";
}

let adminStatusChart = null;

function updateAdminStatusChart(summary) {
    if (!summary) return;
    const counts = [
        summary.pending_review,
        summary.assigned,
        summary.in_progress,
        summary.resolved,
    ].map((count) => Number(count) || 0);

    ["pending", "assigned", "progress", "resolved"].forEach((key, index) => {
        const countEl = document.getElementById(`chart-${key}`);
        if (countEl) countEl.textContent = String(counts[index]);
    });

    if (adminStatusChart) {
        adminStatusChart.data.datasets[0].data = counts;
        adminStatusChart.update();
    }
}

function updateAdminSummary(summary) {
    if (!summary) return;
    const totalEl = document.getElementById("admin-stat-total");
    const pendingEl = document.getElementById("admin-stat-pending-review");
    const progressEl = document.getElementById("admin-stat-in-progress");
    const resolvedEl = document.getElementById("admin-stat-resolved");

    if (totalEl) totalEl.textContent = summary.total;
    if (pendingEl) pendingEl.textContent = summary.pending_review;
    if (progressEl) progressEl.textContent = summary.in_progress;
    if (resolvedEl) resolvedEl.textContent = summary.resolved;
    updateAdminStatusChart(summary);
}

function renderAdminTable(complaints) {
    const tbody = document.getElementById("admin-complaints-tbody");
    const countEl = document.getElementById("admin-visible-count");
    if (!tbody) return;

    if (countEl) countEl.textContent = String(complaints.length);

    if (!complaints.length) {
        tbody.innerHTML = `
            <tr>
                <td colspan="8" class="empty-cell">No complaints match your current filter criteria.</td>
            </tr>
        `;
        return;
    }

    tbody.innerHTML = complaints
        .map((item) => {
            const deptName = item.department_name || "Unassigned";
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
                    <td>${escapeHtml(deptName)}</td>
                    <td class="table-sub">${escapeHtml((item.created_at || "").slice(0, 16))}</td>
                    <td>
                        <button
                            type="button"
                            class="btn btn-primary btn-sm review-complaint-btn"
                            data-complaint-id="${item.id}"
                        >
                            Review / Assign
                        </button>
                    </td>
                </tr>
            `;
        })
        .join("");
}

document.addEventListener("DOMContentLoaded", () => {
    const chartCanvas = document.getElementById("admin-status-chart");
    if (chartCanvas && window.Chart) {
        adminStatusChart = new Chart(chartCanvas, {
            type: "bar",
            data: {
                labels: ["Pending Review", "Assigned", "In Progress", "Resolved"],
                datasets: [{
                    label: "Complaints",
                    data: [chartCanvas.dataset.pending, chartCanvas.dataset.assigned,
                        chartCanvas.dataset.progress, chartCanvas.dataset.resolved].map(Number),
                    backgroundColor: ["#FFB9A7", "#9B8CE8", "#1E5B55", "#52B788"],
                    borderRadius: 6,
                    maxBarThickness: 54,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
            },
        });
    }

    const filterContainer = document.querySelector(".admin-filter-controls");
    const searchInput = document.getElementById("admin-search");
    const categorySelect = document.getElementById("admin-filter-category");
    const statusSelect = document.getElementById("admin-filter-status");
    const tbody = document.getElementById("admin-complaints-tbody");
    const globalAlert = document.getElementById("admin-global-alert");
    const staffCreateForm = document.getElementById("staff-create-form");
    const staffAccountAlert = document.getElementById("staff-account-alert");
    const staffCreateButton = document.getElementById("staff-create-submit");
    const adminCreateForm = document.getElementById("admin-create-form");
    const adminAccountAlert = document.getElementById("admin-account-alert");
    const adminCreateButton = document.getElementById("admin-create-submit");
    const pendingUsersTbody = document.getElementById("pending-users-tbody");
    const authorizedUsersTbody = document.getElementById("authorized-users-tbody");
    const userApprovalAlert = document.getElementById("user-approval-alert");

    function renderTeamTables(pendingRequests, authorizedAccounts) {
        if (pendingUsersTbody) {
            pendingUsersTbody.innerHTML = pendingRequests.length
                ? pendingRequests
                      .map(
                          (u) => `
                        <tr data-user-id="${u.id}">
                            <td>
                                <div class="table-title">${escapeHtml(u.full_name)}</div>
                                <div class="table-sub">${escapeHtml(u.email)} &middot; ${escapeHtml(u.user_uid)}</div>
                            </td>
                            <td><span class="role-tag role-${escapeHtml(u.role)}">${escapeHtml(u.role.toUpperCase())}</span></td>
                            <td>${escapeHtml(u.department_name || "All / Admin")}</td>
                            <td>
                                <div class="table-actions">
                                    <button type="button" class="btn btn-success btn-sm approve-user-btn" data-user-id="${u.id}">Approve</button>
                                    <button type="button" class="btn btn-outline btn-sm reject-user-btn" data-user-id="${u.id}">Reject</button>
                                </div>
                            </td>
                        </tr>
                    `
                      )
                      .join("")
                : `<tr><td colspan="4" class="empty-cell">No pending administrator or staff requests.</td></tr>`;
        }

        if (authorizedUsersTbody) {
            authorizedUsersTbody.innerHTML = authorizedAccounts.length
                ? authorizedAccounts
                      .map(
                          (m) => `
                        <tr>
                            <td>
                                <div class="table-title">${escapeHtml(m.full_name)}</div>
                                <div class="table-sub">${escapeHtml(m.email)} &middot; ${escapeHtml(m.user_uid)}</div>
                            </td>
                            <td><span class="role-tag role-${escapeHtml(m.role)}">${escapeHtml(m.role.toUpperCase())}</span></td>
                            <td>${escapeHtml(m.department_name || "Platform-Wide")}</td>
                        </tr>
                    `
                      )
                      .join("")
                : `<tr><td colspan="3" class="empty-cell">No authorized team accounts found.</td></tr>`;
        }
    }

    async function refreshTeamTables() {
        const res = await fetch("/api/admin/users");
        if (!res.ok) return;
        const data = await res.json();
        renderTeamTables(data.pending_requests || [], data.authorized_accounts || []);
    }

    if (pendingUsersTbody) {
        pendingUsersTbody.addEventListener("click", async (event) => {
            const approveBtn = event.target.closest(".approve-user-btn");
            const rejectBtn = event.target.closest(".reject-user-btn");
            const btn = approveBtn || rejectBtn;
            if (!btn) return;

            const userId = btn.dataset.userId;
            const action = approveBtn ? "approve" : "reject";
            btn.disabled = true;
            try {
                const response = await fetch(`/api/admin/users/${userId}/${action}`, {
                    method: "POST",
                });
                const data = await response.json();
                if (!response.ok) {
                    showAlert(userApprovalAlert, data.error || "Action failed.", "error");
                    return;
                }
                showAlert(userApprovalAlert, data.message || "Account updated.", "success");
                renderTeamTables(data.pending_requests || [], data.authorized_accounts || []);
            } catch (_err) {
                showAlert(userApprovalAlert, "Network error while updating user.", "error");
            } finally {
                btn.disabled = false;
            }
        });
    }

    if (staffCreateForm) {
        staffCreateForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (staffCreateButton) staffCreateButton.disabled = true;
            try {
                const payload = Object.fromEntries(new FormData(staffCreateForm).entries());
                payload.department_id = Number(payload.department_id);
                const response = await fetch(staffCreateForm.dataset.endpoint, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                const data = await response.json();
                if (!response.ok) {
                    showAlert(staffAccountAlert, data.error || "Could not create staff account.", "error");
                    return;
                }
                showAlert(staffAccountAlert, `${data.message} Sign-in email: ${data.user.email}.`, "success");
                staffCreateForm.reset();
                await refreshTeamTables();
            } catch (_error) {
                showAlert(staffAccountAlert, "Network error while creating staff account.", "error");
            } finally {
                if (staffCreateButton) staffCreateButton.disabled = false;
            }
        });
    }

    if (adminCreateForm) {
        adminCreateForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (adminCreateButton) adminCreateButton.disabled = true;
            try {
                const payload = Object.fromEntries(new FormData(adminCreateForm).entries());
                const response = await fetch(adminCreateForm.dataset.endpoint, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                const data = await response.json();
                if (!response.ok) {
                    showAlert(adminAccountAlert, data.error || "Could not create administrator.", "error");
                    return;
                }
                showAlert(adminAccountAlert, data.message || "Administrator created.", "success");
                adminCreateForm.reset();
                renderTeamTables(data.pending_requests || [], data.authorized_accounts || []);
            } catch (_error) {
                showAlert(adminAccountAlert, "Network error while creating administrator.", "error");
            } finally {
                if (adminCreateButton) adminCreateButton.disabled = false;
            }
        });
    }

    const modal = document.getElementById("review-modal");
    const closeModalBtn = document.getElementById("close-modal-btn");
    const modalAlert = document.getElementById("modal-alert");
    const assignForm = document.getElementById("assign-department-form");
    const deptSelect = document.getElementById("assign-department-id");
    const notesInput = document.getElementById("assign-notes");
    const assignSubmitBtn = document.getElementById("assign-submit-btn");

    let activeComplaintId = null;
    let searchTimer = null;
    let adminDetailMap = null;
    let adminDetailMarker = null;

    function renderAdminDetailMap(lat, lng) {
        const mapBlock = document.getElementById("admin-modal-map-block");
        const mapEl = document.getElementById("admin-detail-map");
        const viewLink = document.getElementById("admin-view-on-map");
        const coordsSpan = document.getElementById("modal-coordinates");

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
        if (!adminDetailMap) {
            adminDetailMap = L.map(mapEl).setView([nLat, nLng], 15);
            L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
                maxZoom: 19,
                attribution: "&copy; OpenStreetMap contributors",
            }).addTo(adminDetailMap);
            adminDetailMarker = L.marker([nLat, nLng]).addTo(adminDetailMap);
        } else {
            adminDetailMap.setView([nLat, nLng], 15);
            adminDetailMarker.setLatLng([nLat, nLng]);
        }
        setTimeout(() => {
            if (adminDetailMap) adminDetailMap.invalidateSize();
        }, 80);
    }

    async function fetchAdminComplaints() {
        if (!filterContainer) return;
        const params = new URLSearchParams();
        if (searchInput && searchInput.value.trim()) {
            params.set("q", searchInput.value.trim());
        }
        if (categorySelect && categorySelect.value) {
            params.set("category", categorySelect.value);
        }
        if (statusSelect && statusSelect.value) {
            params.set("status", statusSelect.value);
        }

        const url = `${filterContainer.dataset.apiUrl}?${params.toString()}`;
        const response = await fetch(url);
        if (!response.ok) return;
        const data = await response.json();
        updateAdminSummary(data.summary);
        renderAdminTable(data.complaints || []);
    }

    function populateModal(complaint) {
        activeComplaintId = complaint.id;
        document.getElementById("modal-complaint-code").textContent = complaint.complaint_code;
        const badge = document.getElementById("modal-status-badge");
        badge.textContent = complaint.status;
        badge.className = `status-badge status-${statusSlug(complaint.status)}`;

        document.getElementById("modal-title").textContent = complaint.title;
        document.getElementById("modal-category").textContent = complaint.category;
        document.getElementById("modal-created-at").textContent = (complaint.created_at || "").slice(0, 16);
        document.getElementById("modal-location").textContent = complaint.location_text;
        document.getElementById("modal-citizen").textContent =
            `${complaint.citizen_name} (${complaint.citizen_uid} · ${complaint.citizen_email})`;
        document.getElementById("modal-department").textContent =
            complaint.department_name || "Unassigned";
        document.getElementById("modal-description").textContent = complaint.description;
        renderAdminDetailMap(complaint.latitude, complaint.longitude);

        const imgBlock = document.getElementById("modal-image-block");
        const imgEl = document.getElementById("modal-image");
        if (complaint.photo_url) {
            imgEl.src = complaint.photo_url;
            imgBlock.classList.remove("hidden");
        } else {
            imgEl.removeAttribute("src");
            imgBlock.classList.add("hidden");
        }

        if (deptSelect) {
            deptSelect.value = complaint.department_id ? String(complaint.department_id) : "";
        }
        if (notesInput) {
            notesInput.value = "";
        }
        if (assignSubmitBtn) {
            assignSubmitBtn.disabled = complaint.status === "Resolved";
        }

        const historyList = document.getElementById("modal-history-list");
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

    async function openComplaintModal(complaintId) {
        hideAlert(modalAlert);
        const response = await fetch(`/api/admin/complaints/${complaintId}`);
        const data = await response.json();
        if (!response.ok) {
            showAlert(globalAlert, data.error || "Unable to load complaint details.", "error");
            return;
        }
        populateModal(data.complaint);
        modal.classList.remove("hidden");
        if (adminDetailMap) {
            setTimeout(() => adminDetailMap.invalidateSize(), 100);
        }
    }

    function closeModal() {
        modal.classList.add("hidden");
        activeComplaintId = null;
        hideAlert(modalAlert);
    }

    if (tbody) {
        tbody.addEventListener("click", (event) => {
            const btn = event.target.closest(".review-complaint-btn");
            if (!btn) return;
            openComplaintModal(btn.dataset.complaintId);
        });
    }

    if (closeModalBtn) {
        closeModalBtn.addEventListener("click", closeModal);
    }

    if (modal) {
        modal.addEventListener("click", (event) => {
            if (event.target === modal) closeModal();
        });
    }

    if (assignForm) {
        assignForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (!activeComplaintId) return;

            const departmentId = deptSelect ? deptSelect.value : "";
            if (!departmentId) {
                showAlert(modalAlert, "Please select a department.", "error");
                return;
            }

            if (assignSubmitBtn) assignSubmitBtn.disabled = true;
            try {
                const response = await fetch(`/api/admin/complaints/${activeComplaintId}/assign`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        department_id: Number(departmentId),
                        notes: notesInput ? notesInput.value : "",
                    }),
                });
                const data = await response.json();

                if (!response.ok) {
                    showAlert(modalAlert, data.error || "Failed to assign complaint.", "error");
                    return;
                }

                populateModal(data.complaint);
                showAlert(modalAlert, data.message || "Department assigned.", "success");
                showAlert(globalAlert, data.message || "Department assigned.", "success");
                updateAdminSummary(data.summary);
                await fetchAdminComplaints();
            } catch (_err) {
                showAlert(modalAlert, "Network error while assigning complaint.", "error");
            } finally {
                if (assignSubmitBtn) assignSubmitBtn.disabled = false;
            }
        });
    }

    if (searchInput) {
        searchInput.addEventListener("input", () => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(fetchAdminComplaints, 220);
        });
    }
    if (categorySelect) categorySelect.addEventListener("change", fetchAdminComplaints);
    if (statusSelect) statusSelect.addEventListener("change", fetchAdminComplaints);
});
