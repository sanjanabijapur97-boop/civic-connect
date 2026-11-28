const ALLOWED_EXTENSIONS = ["png", "jpg", "jpeg", "webp"];
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const DEFAULT_MAP_CENTER = [20.5937, 78.9629];
const DEFAULT_MAP_ZOOM = 5;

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
    const fLat = Number(lat).toFixed(6);
    const fLng = Number(lng).toFixed(6);
    return `https://www.openstreetmap.org/?mlat=${fLat}&mlon=${fLng}#map=17/${fLat}/${fLng}`;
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

    const hasCoords = complaint.latitude !== null && complaint.latitude !== undefined &&
        complaint.longitude !== null && complaint.longitude !== undefined;
    const coordsMarkup = hasCoords
        ? ` &middot; <span class="coords-inline">${Number(complaint.latitude).toFixed(5)}, ${Number(complaint.longitude).toFixed(5)}</span> &middot; <a href="${escapeHtml(buildOsmUrl(complaint.latitude, complaint.longitude))}" target="_blank" rel="noopener noreferrer">View on Map</a>`
        : "";

    const latestUpdate = complaint.latest_update_note
        ? `<p class="latest-update-line"><strong>Latest Update:</strong> ${escapeHtml(complaint.latest_update_note)} <span>(${escapeHtml((complaint.latest_update_at || complaint.updated_at || "").slice(0, 16))})</span></p>`
        : "";

    const article = document.createElement("article");
    article.className = "complaint-row";
    article.innerHTML = `
        <div class="complaint-row-main">
            <div class="complaint-top-meta">
                <span class="complaint-code">${escapeHtml(complaint.complaint_code)}</span>
                <span class="category-chip">${escapeHtml(complaint.category)}</span>
                <span class="status-badge status-${statusSlug(complaint.status)}">${escapeHtml(complaint.status)}</span>
                <span class="dept-chip">Dept: ${escapeHtml(complaint.department_name || "Pending Assignment")}</span>
            </div>
            <h3>${escapeHtml(complaint.title)}</h3>
            <p class="complaint-location">${escapeHtml(complaint.location_text)}${coordsMarkup}</p>
            ${latestUpdate}
        </div>
        <div class="complaint-row-actions">
            <span class="complaint-row-date">Updated: ${escapeHtml((complaint.updated_at || "").slice(0, 16))}</span>
            <button type="button" class="btn btn-outline btn-sm citizen-history-btn" data-complaint-id="${complaint.id}">
                Status History
            </button>
        </div>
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
            const hasCoords = item.latitude !== null && item.latitude !== undefined &&
                item.longitude !== null && item.longitude !== undefined;
            const coordsHtml = hasCoords
                ? `
                    <div class="coords-row">
                        <span class="coords-inline">
                            Lat: ${Number(item.latitude).toFixed(5)}, Lng: ${Number(item.longitude).toFixed(5)}
                        </span>
                        <a
                            href="${escapeHtml(buildOsmUrl(item.latitude, item.longitude))}"
                            target="_blank"
                            rel="noopener noreferrer"
                            class="btn btn-outline btn-sm"
                        >
                            View on Map
                        </a>
                    </div>
                `
                : "";
            const thumbHtml = item.photo_url
                ? `<div class="complaint-thumb"><img src="${escapeHtml(item.photo_url)}" alt="Complaint evidence for ${escapeHtml(item.complaint_code)}"></div>`
                : "";
            const deptName = item.department_name || "Pending Assignment";
            const latestUpdateHtml = item.latest_update_note
                ? `<p class="latest-update-line"><strong>Latest Update:</strong> ${escapeHtml(item.latest_update_note)}</p>`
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
                    ${coordsHtml}
                    <p class="complaint-desc">${escapeHtml(item.description)}</p>
                    ${thumbHtml}
                    <div class="complaint-footer">
                        <span>Department: <strong>${escapeHtml(deptName)}</strong></span>
                        <span>Updated: ${escapeHtml((item.latest_update_at || item.updated_at || "").slice(0, 16))}</span>
                    </div>
                    ${latestUpdateHtml}
                    ${resolutionHtml}
                    <div class="card-actions">
                        <button type="button" class="btn btn-secondary btn-sm citizen-history-btn" data-complaint-id="${item.id}">
                            View Status History
                        </button>
                    </div>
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

    // Map picker elements
    const mapContainer = document.getElementById("complaint-map");
    const useLocationBtn = document.getElementById("use-current-location-btn");
    const locationStatusMsg = document.getElementById("location-status-msg");
    const coordsDisplay = document.getElementById("selected-coords-display");
    const viewOnMapLink = document.getElementById("form-view-on-map");
    const latInput = document.getElementById("complaint-latitude");
    const lngInput = document.getElementById("complaint-longitude");

    let complaintMap = null;
    let complaintMarker = null;

    function updateSelectedLocation(lat, lng, panTo = false, zoomLevel = 16) {
        const roundedLat = Number(lat).toFixed(6);
        const roundedLng = Number(lng).toFixed(6);

        if (latInput) latInput.value = roundedLat;
        if (lngInput) lngInput.value = roundedLng;
        if (coordsDisplay) {
            coordsDisplay.textContent = `Selected coordinates: Lat ${roundedLat}, Lng ${roundedLng}`;
        }
        if (viewOnMapLink) {
            viewOnMapLink.href = buildOsmUrl(roundedLat, roundedLng);
            viewOnMapLink.classList.remove("hidden");
        }

        if (!complaintMap || typeof L === "undefined") return;

        if (!complaintMarker) {
            complaintMarker = L.marker([Number(roundedLat), Number(roundedLng)], {
                draggable: true,
            }).addTo(complaintMap);
            complaintMarker.on("dragend", (event) => {
                const pos = event.target.getLatLng();
                updateSelectedLocation(pos.lat, pos.lng, false);
                if (locationStatusMsg) {
                    locationStatusMsg.textContent = "Marker moved. Coordinates updated.";
                }
            });
        } else {
            complaintMarker.setLatLng([Number(roundedLat), Number(roundedLng)]);
        }

        if (panTo) {
            complaintMap.setView([Number(roundedLat), Number(roundedLng)], zoomLevel);
        }
    }

    function clearSelectedLocation() {
        if (latInput) latInput.value = "";
        if (lngInput) lngInput.value = "";
        if (coordsDisplay) {
            coordsDisplay.textContent = "Selected coordinates: Not selected yet";
        }
        if (viewOnMapLink) {
            viewOnMapLink.href = "#";
            viewOnMapLink.classList.add("hidden");
        }
        if (complaintMarker && complaintMap) {
            complaintMap.removeLayer(complaintMarker);
            complaintMarker = null;
        }
        if (locationStatusMsg) {
            locationStatusMsg.textContent = "Click anywhere on the map or drag the marker to adjust the location.";
        }
    }

    function ensureComplaintMap() {
        if (!mapContainer || typeof L === "undefined") return;

        if (!complaintMap) {
            complaintMap = L.map(mapContainer).setView(DEFAULT_MAP_CENTER, DEFAULT_MAP_ZOOM);
            L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
                maxZoom: 19,
                attribution: "&copy; OpenStreetMap contributors",
            }).addTo(complaintMap);

            complaintMap.on("click", (event) => {
                updateSelectedLocation(event.latlng.lat, event.latlng.lng, false);
                if (locationStatusMsg) {
                    locationStatusMsg.textContent = "Location selected from map. Drag the marker to fine-tune.";
                }
            });
        }

        // Leaflet needs invalidateSize after a hidden container becomes visible
        setTimeout(() => {
            if (complaintMap) complaintMap.invalidateSize();
        }, 80);
    }

    if (useLocationBtn) {
        useLocationBtn.addEventListener("click", () => {
            ensureComplaintMap();
            if (!navigator.geolocation) {
                if (locationStatusMsg) {
                    locationStatusMsg.textContent =
                        "Geolocation is not supported by your browser. Please click on the map to select a location manually.";
                }
                return;
            }

            useLocationBtn.disabled = true;
            if (locationStatusMsg) {
                locationStatusMsg.textContent = "Fetching your current location...";
            }

            navigator.geolocation.getCurrentPosition(
                (position) => {
                    useLocationBtn.disabled = false;
                    const { latitude, longitude } = position.coords;
                    updateSelectedLocation(latitude, longitude, true, 16);
                    if (locationStatusMsg) {
                        locationStatusMsg.textContent =
                            "Current location pinned! Drag the marker or click the map to adjust if needed.";
                    }
                },
                (error) => {
                    useLocationBtn.disabled = false;
                    let reason = "Unable to retrieve your location.";
                    if (error && error.code === error.PERMISSION_DENIED) {
                        reason = "Location permission denied.";
                    } else if (error && error.code === error.TIMEOUT) {
                        reason = "Location request timed out.";
                    }
                    if (locationStatusMsg) {
                        locationStatusMsg.textContent = `${reason} Please click anywhere on the map to select the location manually.`;
                    }
                },
                {
                    enableHighAccuracy: true,
                    timeout: 10000,
                    maximumAge: 0,
                }
            );
        });
    }

    function openFormSection() {
        if (!formSection) return;
        formSection.classList.remove("hidden");
        ensureComplaintMap();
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

            if (!latInput || !lngInput || !latInput.value || !lngInput.value) {
                showComplaintAlert(
                    "Please select a location on the map (or click <strong>Use My Current Location</strong>) before submitting.",
                    "error"
                );
                if (mapContainer) mapContainer.scrollIntoView({ behavior: "smooth", block: "center" });
                return;
            }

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
                clearSelectedLocation();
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

    // Citizen Complaint Detail & Status History Modal
    const detailModal = document.getElementById("citizen-detail-modal");
    const closeDetailBtn = document.getElementById("citizen-close-modal-btn");
    let citizenDetailMap = null;
    let citizenDetailMarker = null;

    function openCitizenDetailModal(complaint) {
        if (!detailModal) return;
        document.getElementById("citizen-modal-code").textContent = complaint.complaint_code;
        const badge = document.getElementById("citizen-modal-status");
        badge.textContent = complaint.status;
        badge.className = `status-badge status-${statusSlug(complaint.status)}`;

        document.getElementById("citizen-modal-title").textContent = complaint.title;
        document.getElementById("citizen-modal-category").textContent = complaint.category;
        document.getElementById("citizen-modal-department").textContent =
            complaint.department_name || "Pending Assignment";
        document.getElementById("citizen-modal-location").textContent = complaint.location_text;
        document.getElementById("citizen-modal-created-at").textContent = (complaint.created_at || "").slice(0, 16);
        document.getElementById("citizen-modal-updated-at").textContent = (complaint.updated_at || "").slice(0, 16);
        document.getElementById("citizen-modal-description").textContent = complaint.description;

        const hasCoords =
            complaint.latitude !== null &&
            complaint.latitude !== undefined &&
            complaint.longitude !== null &&
            complaint.longitude !== undefined;
        const coordsSpan = document.getElementById("citizen-modal-coordinates");
        const mapBlock = document.getElementById("citizen-modal-map-block");
        const viewMapLink = document.getElementById("citizen-modal-view-on-map");
        const mapEl = document.getElementById("citizen-detail-map");

        if (hasCoords) {
            const nLat = Number(complaint.latitude);
            const nLng = Number(complaint.longitude);
            coordsSpan.textContent = `${nLat.toFixed(6)}, ${nLng.toFixed(6)}`;
            viewMapLink.href = buildOsmUrl(nLat, nLng);
            mapBlock.classList.remove("hidden");

            if (mapEl && typeof L !== "undefined") {
                if (!citizenDetailMap) {
                    citizenDetailMap = L.map(mapEl).setView([nLat, nLng], 15);
                    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
                        maxZoom: 19,
                        attribution: "&copy; OpenStreetMap contributors",
                    }).addTo(citizenDetailMap);
                    citizenDetailMarker = L.marker([nLat, nLng]).addTo(citizenDetailMap);
                } else {
                    citizenDetailMap.setView([nLat, nLng], 15);
                    citizenDetailMarker.setLatLng([nLat, nLng]);
                }
            }
        } else {
            coordsSpan.textContent = "Not provided";
            mapBlock.classList.add("hidden");
        }

        const imgBlock = document.getElementById("citizen-modal-image-block");
        const imgEl = document.getElementById("citizen-modal-image");
        if (complaint.photo_url) {
            imgEl.src = complaint.photo_url;
            imgBlock.classList.remove("hidden");
        } else {
            imgEl.removeAttribute("src");
            imgBlock.classList.add("hidden");
        }

        const resBox = document.getElementById("citizen-modal-resolution");
        const resText = document.getElementById("citizen-modal-resolution-text");
        if (complaint.resolution_note) {
            resText.textContent = complaint.resolution_note;
            resBox.classList.remove("hidden");
        } else {
            resText.textContent = "";
            resBox.classList.add("hidden");
        }

        const historyList = document.getElementById("citizen-modal-history");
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

        detailModal.classList.remove("hidden");
        if (hasCoords && citizenDetailMap) {
            setTimeout(() => citizenDetailMap.invalidateSize(), 100);
        }
    }

    document.addEventListener("click", async (event) => {
        const btn = event.target.closest(".citizen-history-btn");
        if (!btn) return;
        const complaintId = btn.dataset.complaintId;
        const response = await fetch(`/api/citizen/complaints/${complaintId}`);
        if (!response.ok) return;
        const data = await response.json();
        if (data.complaint) openCitizenDetailModal(data.complaint);
    });

    if (closeDetailBtn && detailModal) {
        closeDetailBtn.addEventListener("click", () => {
            detailModal.classList.add("hidden");
        });
        detailModal.addEventListener("click", (event) => {
            if (event.target === detailModal) detailModal.classList.add("hidden");
        });
    }
});
