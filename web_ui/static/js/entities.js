window.HaEntitiesModule = (() => {
    const ROLE_KEYS = [
        "ignore",
        "outdoor_temp",
        "room_temp",
        "buffer_temp",
        "supply_temp",
        "return_temp",
        "thermostat",
        "ac_unit",
        "pump_state",
        "valve_state",
        "boiler_state",
        "pv_power",
        "grid_power",
        "battery_power",
        "house_load_power",
        "hvac_power",
        "battery_soc",
        "pv_energy",
        "grid_energy",
        "battery_energy",
        "weather_forecast",
        "pv_forecast",
    ];

    let allEntities = [];
    let dirtyMap = {};
    let initialized = false;
    let lastHasToken = false;
    let langListenerBound = false;

    function tr(key, params = null, fallback = "") {
        if (window.I18n && typeof window.I18n.t === "function") {
            return window.I18n.t(key, params, fallback);
        }
        return fallback || key;
    }

    function applyTokenPlaceholder() {
        const tokenEl = document.getElementById("ha-token");
        if (!tokenEl) return;
        tokenEl.placeholder = lastHasToken
            ? tr("entities.conn.token_saved_placeholder", null, "Token elmentve (rejtett) – csak cseréhez írj be újat")
            : tr("entities.conn.token_placeholder", null, "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...");
    }

    function bindLangListener() {
        if (langListenerBound) return;
        langListenerBound = true;
        window.addEventListener("ea-lang-changed", () => {
            const container = document.getElementById("view-entities");
            if (container && window.I18n && typeof window.I18n.apply === "function") {
                window.I18n.apply(container);
            }
            applyTokenPlaceholder();
            if (document.getElementById("ha-monitored-count")) {
                updateMonitoredBadge();
            }
            if (document.getElementById("ha-entities-tbody") && allEntities.length > 0) {
                renderTable();
            }
        });
    }

    async function init() {
        bindLangListener();
        const container = document.getElementById("view-entities");
        if (container && window.I18n && typeof window.I18n.apply === "function") {
            window.I18n.apply(container);
        }
        if (!initialized) {
            await loadConfig();
            initialized = true;
        } else {
            applyTokenPlaceholder();
        }
        await loadEntities();
    }

    async function loadConfig() {
        const res = await fetch("/api/ha/config");
        if (!res.ok) return;
        const cfg = await res.json();
        const urlEl = document.getElementById("ha-url");
        const tokenEl = document.getElementById("ha-token");
        if (urlEl) urlEl.value = cfg.ha_url || "";
        lastHasToken = Boolean(cfg.has_token || cfg.ha_token);
        if (tokenEl) {
            // A v0.4.2 backend nem küldi vissza a tokent a kliensnek (has_token=true)
            tokenEl.value = "";
            applyTokenPlaceholder();
        }
    }

    async function testConnection() {
        const ha_url = document.getElementById("ha-url").value.trim();
        const ha_token = document.getElementById("ha-token").value.trim();
        const statusEl = document.getElementById("ha-conn-status");
        statusEl.textContent = tr("entities.conn.testing", null, "Kapcsolódás folyamatban...");
        statusEl.style.color = "var(--muted)";

        const res = await fetch("/api/ha/test-connection", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ha_url, ha_token })
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok) {
            statusEl.textContent = tr("entities.conn.test_ok", { count: data.entity_count }, `✅ Sikeres kapcsolat! (${data.entity_count} entitás elérhető)`);
            statusEl.style.color = "var(--success)";
        } else {
            statusEl.textContent = tr("entities.conn.test_err", { detail: data.detail || tr("entities.conn.test_err_default", null, "Kapcsolódási hiba") }, `❌ ${data.detail || "Kapcsolódási hiba"}`);
            statusEl.style.color = "var(--danger)";
        }
    }

    async function saveConfig() {
        const ha_url = document.getElementById("ha-url").value.trim();
        const ha_token = document.getElementById("ha-token").value.trim();
        const res = await fetch("/api/ha/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ha_url, ha_token })
        });
        if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            showToast(tr("entities.conn.save_err", { detail: data.detail || tr("entities.conn.save_err_default", null, "Mentési hiba") }, `❌ ${data.detail || "Mentési hiba"}`));
            return;
        }
        showToast(tr("entities.conn.save_ok", null, "Home Assistant kapcsolat elmentve!"));
        await loadConfig();
        await loadEntities();
    }

    async function loadEntities() {
        const tbody = document.getElementById("ha-entities-tbody");
        if (tbody) {
            tbody.innerHTML = `<tr><td colspan="4" style="color:var(--muted);">${escapeHtml(tr("entities.list.loading", null, "Entitások lekérése..."))}</td></tr>`;
        }

        const res = await fetch("/api/ha/entities");
        if (!res.ok) return;
        const data = await res.json();
        allEntities = data.entities || [];
        dirtyMap = {};
        updateMonitoredBadge();
        renderTable();

        if (window.EntityGroupingModule && typeof window.EntityGroupingModule.loadMetadata === "function") {
            await window.EntityGroupingModule.loadMetadata();
        }
    }

    function updateMonitoredBadge() {
        const activeCount = allEntities.filter(e => e.role && e.role !== "ignore").length;
        const el = document.getElementById("ha-monitored-count");
        if (el) {
            el.textContent = tr("entities.list.monitored_count", { count: activeCount }, `${activeCount} kijelölt szenzor`);
        }
    }

    function onRoleChange(idx, newRole) {
        const item = allEntities[idx];
        item.role = newRole;
        dirtyMap[item.entity_id] = item;
        updateMonitoredBadge();
    }

    function onGroupChange(idx, newGroup) {
        const item = allEntities[idx];
        item.group_name = newGroup;
        dirtyMap[item.entity_id] = item;
    }

    function renderTable() {
        const tbody = document.getElementById("ha-entities-tbody");
        if (!tbody) return;
        const q = (document.getElementById("ha-search").value || "").toLowerCase().trim();
        const domFilter = document.getElementById("ha-domain-filter").value;
        const assignedFilter = document.getElementById("ha-assigned-filter").value;

        const filtered = allEntities
            .map((e, idx) => ({ ...e, _idx: idx }))
            .filter(e => {
                if (domFilter !== "ALL" && e.domain !== domFilter) return false;
                if (assignedFilter === "ASSIGNED" && e.role === "ignore") return false;
                if (assignedFilter === "UNASSIGNED" && e.role !== "ignore") return false;
                if (q && !e.entity_id.toLowerCase().includes(q) && !e.friendly_name.toLowerCase().includes(q)) return false;
                return true;
            });

        if (filtered.length === 0) {
            tbody.innerHTML = `<tr><td colspan="4" style="color:var(--muted);">${escapeHtml(tr("entities.list.no_match", null, "Nincs a szűrésnek megfelelő entitás."))}</td></tr>`;
            return;
        }

        const grpPlaceholder = escapeHtml(tr("entities.list.group_placeholder", null, "pl. Hálószoba / Puffer"));

        tbody.innerHTML = filtered.slice(0, 300).map(e => {
            const isAssigned = e.role !== "ignore";
            const rowStyle = isAssigned ? "background: rgba(14, 165, 233, 0.08);" : "";
            const optionsHtml = ROLE_KEYS.map(rk =>
                `<option value="${rk}" ${e.role === rk ? "selected" : ""}>${escapeHtml(tr(`entities.role.${rk}`, null, rk))}</option>`
            ).join("");

            return `
                <tr style="${rowStyle}">
                    <td>
                        <div style="font-weight:600;">${escapeHtml(e.friendly_name)}</div>
                        <div style="font-size:0.78rem; color:var(--muted);"><code>${escapeHtml(e.entity_id)}</code></div>
                    </td>
                    <td>
                        <span class="badge ${isAssigned ? "badge-central" : ""}">${escapeHtml(String(e.state))} ${escapeHtml(e.unit)}</span>
                        ${e.details ? `<div style="font-size:0.76rem; color:var(--muted); margin-top:4px;">${escapeHtml(e.details)}</div>` : ""}
                    </td>
                    <td>
                        <select style="width:100%;" onchange="HaEntitiesModule.onRoleChange(${e._idx}, this.value)">
                            ${optionsHtml}
                        </select>
                    </td>
                    <td>
                        <input type="text" style="width:100%;" value="${escapeHtml(e.group_name || "")}"
                               placeholder="${grpPlaceholder}"
                               oninput="HaEntitiesModule.onGroupChange(${e._idx}, this.value)">
                    </td>
                </tr>
            `;
        }).join("");
    }

    async function saveAllChanges() {
        const items = Object.values(dirtyMap);
        const hasGroupingSaver =
            window.EntityGroupingModule &&
            typeof window.EntityGroupingModule.saveAllGrouping === "function";

        if (items.length === 0 && !hasGroupingSaver) {
            showToast(tr("entities.list.no_changes", null, "Nincs mentésre váró változtatás."));
            return;
        }

        if (items.length > 0) {
            const res = await fetch("/api/ha/entities", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ items })
            });
            if (res.ok) {
                dirtyMap = {};
                if (!hasGroupingSaver) {
                    showToast(tr("entities.list.roles_saved", { count: items.length }, `${items.length} entitás szerepköre elmentve!`));
                    renderTable();
                }
            }
        }

        if (hasGroupingSaver) {
            await window.EntityGroupingModule.saveAllGrouping();
        }
    }

    return {
        init,
        testConnection,
        saveConfig,
        loadEntities,
        renderTable,
        onRoleChange,
        onGroupChange,
        saveAllChanges
    };
})();
