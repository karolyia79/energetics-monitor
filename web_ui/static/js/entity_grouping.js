window.EntityGroupingModule = (() => {
    let initialized = false;
    let observer = null;
    let isEnhancing = false;
    let meta = {
        groups: ["Napenergia", "Kazánház", "Alapadat", "Hálózati mérő", "Közművek / Mérők"],
        rooms: [],
        room_emitters: [],
        room_generators: [],
        room_openings: [],
        central_generators: [],
        all_catalog_devices: [],
        hvac_components: [],
        saved_entities: []
    };
    let savedByEntityId = {};

    const EXTRA_ROLE_VALUES = [
        "fancoil_thermostat",
        "fancoil_relay",
        "ac_thermostat",
        "electric_heater_thermostat",
        "electric_heater_switch",
        "electric_heater_level",
        "radiator_thermostat",
        "boiler_thermostat",
        "window_contact",
        "door_contact",
        "device_temp",
        "threshold_thermostat"
    ];

    const UTILITY_METER_ROLE_VALUES = [
        "gas_meter",
        "elec_meter",
        "elec_export_meter",
        "water_meter",
        "sewage_meter"
    ];

    const UTILITY_GROUP_KEYS = [
        "közművek / mérők",
        "közművek / merok",
        "kozmuvek / merok",
        "közművek",
        "kozmuvek",
        "mérők",
        "merok",
        "utilities / meters",
        "utilities",
        "meters"
    ];

    const ROOM_ALIASES = {
        "fürdő": ["fürdőszoba", "furdoszoba", "furdo"],
        "fürdőszoba": ["fürdő", "furdo", "furdoszoba"],
        "háló": ["hálószoba", "haloszoba", "halo"],
        "hálószoba": ["háló", "halo", "haloszoba"]
    };

    function tr(key, params = null, fallback = "") {
        if (window.I18n && typeof window.I18n.t === "function") {
            return window.I18n.t(key, params, fallback);
        }
        return fallback || key;
    }

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function normalizeGroupInput(rawVal) {
        const cleaned = String(rawVal || "").trim();
        if (!cleaned) return "";
        if (cleaned.toLowerCase() === "solar") return "Napenergia";

        const low = cleaned.toLowerCase();
        const found = (meta.groups || []).find(g => g.toLowerCase() === low);
        return found || cleaned;
    }

    function findMatchingRoom(groupName) {
        const gLow = String(groupName || "").trim().toLowerCase();
        if (!gLow) return null;

        const direct = (meta.rooms || []).find(r => r.name.toLowerCase() === gLow);
        if (direct) return direct;

        const aliasList = ROOM_ALIASES[gLow] || [];
        return (meta.rooms || []).find(r => aliasList.includes(r.name.toLowerCase())) || null;
    }

    function ensureDatalist() {
        let dl = document.getElementById("ea-standard-groups");
        if (!dl) {
            dl = document.createElement("datalist");
            dl.id = "ea-standard-groups";
            document.body.appendChild(dl);
        }
        dl.innerHTML = (meta.groups || [])
            .map(g => `<option value="${esc(g)}"></option>`)
            .join("");
    }

    function getTargetGroupsForGroup(groupName, roleValue = "") {
        const gLow = String(groupName || "").trim().toLowerCase();
        const rLow = String(roleValue || "").trim().toLowerCase();
        const optGroups = [];
        const matchedRoom = findMatchingRoom(groupName);

        if (rLow === "gas_meter") {
            const centralGens = meta.central_generators || [];
            const gasBoilers = centralGens.filter(cg => String(cg.category || "").toLowerCase() === "gas_boiler");
            const otherCentral = centralGens.filter(cg => String(cg.category || "").toLowerCase() !== "gas_boiler");
            if (gasBoilers.length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.gas_boiler", null, "Gázkazán (gázóra hozzárendelés)"),
                    items: gasBoilers.map(cg => ({ val: `${cg.target_type}:${cg.target_id}`, label: cg.label }))
                });
            }
            if (otherCentral.length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.other_central", null, "Egyéb központi hőtermelők"),
                    items: otherCentral.map(cg => ({ val: `${cg.target_type}:${cg.target_id}`, label: cg.label }))
                });
            }
            return optGroups;
        }

        if (matchedRoom) {
            const roomItems = [];
            (meta.room_emitters || [])
                .filter(e => Number(e.room_id) === Number(matchedRoom.id))
                .forEach(e => roomItems.push({ val: `${e.target_type}:${e.target_id}`, label: e.label }));
            (meta.room_generators || [])
                .filter(g => Number(g.room_id) === Number(matchedRoom.id))
                .forEach(g => roomItems.push({ val: `${g.target_type}:${g.target_id}`, label: g.label }));
            (meta.room_openings || [])
                .filter(op => Number(op.room_id) === Number(matchedRoom.id))
                .forEach(op => roomItems.push({ val: `${op.target_type}:${op.target_id}`, label: op.label }));

            if (roomItems.length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.room_devices", { room: matchedRoom.name }, `${matchedRoom.name} eszközei és nyílászárói`),
                    items: roomItems
                });
            }

            if ((meta.all_catalog_devices || []).length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.all_catalog", null, "Összes definiált hőleadó / hőtermelő"),
                    items: (meta.all_catalog_devices || []).map(d => ({ val: `${d.target_type}:${d.target_id}`, label: d.label }))
                });
            }
        } else if (["kazánház", "kazanhaz", "kazán", "kazan", "puffer", "gépészet", "gepeszet", "boiler room", "hvac"].includes(gLow)) {
            const centralItems = [];
            (meta.central_generators || []).forEach(cg => centralItems.push({ val: `${cg.target_type}:${cg.target_id}`, label: cg.label }));
            (meta.hvac_components || []).forEach(c => centralItems.push({ val: `${c.target_type}:${c.target_id}`, label: c.label }));
            if (centralItems.length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.central_hvac", null, "Központi kazán és gépészet"),
                    items: centralItems
                });
            }
        } else if (UTILITY_GROUP_KEYS.includes(gLow)) {
            if ((meta.central_generators || []).length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.central_gas", null, "Központi hőtermelők (pl. gázkazán)"),
                    items: (meta.central_generators || []).map(cg => ({ val: `${cg.target_type}:${cg.target_id}`, label: cg.label }))
                });
            }
        } else if (!["napenergia", "alapadat", "hálózati mérő", "halozati mero", "solar"].includes(gLow)) {
            if ((meta.room_openings || []).length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.all_openings", null, "Összes nyílászáró (ablakok, ajtók, garázsajtók)"),
                    items: (meta.room_openings || []).map(op => ({
                        val: `${op.target_type}:${op.target_id}`,
                        label: `${op.room_name ? op.room_name + " — " : ""}${op.label}`
                    }))
                });
            }
            if ((meta.all_catalog_devices || []).length > 0) {
                optGroups.push({
                    groupLabel: tr("grouping.tgt.defined_devices", null, "Definiált hőleadók / hőtermelők"),
                    items: (meta.all_catalog_devices || []).map(d => ({ val: `${d.target_type}:${d.target_id}`, label: d.label }))
                });
            }
        }

        return optGroups;
    }

    function populateTargetSelect(selectEl, groupName, selectedVal = "", roleValue = "") {
        if (!selectEl) return;
        const optGroups = getTargetGroupsForGroup(groupName, roleValue);
        let html = `<option value="">${esc(tr("grouping.tgt.general", null, "— Általános / Helyiség szintű —"))}</option>`;
        let totalCount = 0;
        let foundSelected = !selectedVal;

        optGroups.forEach(grp => {
            if (!grp.items || grp.items.length === 0) return;
            html += `<optgroup label="${esc(grp.groupLabel)}">`;
            grp.items.forEach(o => {
                totalCount += 1;
                const isSel = o.val === selectedVal;
                if (isSel) foundSelected = true;
                html += `<option value="${esc(o.val)}"${isSel ? " selected" : ""}>${esc(o.label)}</option>`;
            });
            html += `</optgroup>`;
        });

        if (selectedVal && !foundSelected) {
            totalCount += 1;
            html += `<option value="${esc(selectedVal)}" selected>${esc(tr("grouping.tgt.saved_fallback", { val: selectedVal }, `Mentett eszköz (${selectedVal})`))}</option>`;
        }

        selectEl.innerHTML = html;
        selectEl.disabled = totalCount === 0;
        selectEl.style.opacity = totalCount === 0 ? "0.45" : "1";
    }

    function ensureExtraRoleOptions(roleSelect, forceRelabel = false) {
        if (!roleSelect) return;
        if (roleSelect.dataset.extraRolesAdded === "1" && !forceRelabel) return;

        if (roleSelect.dataset.extraRolesAdded === "1" && forceRelabel) {
            const mGrp = roleSelect.querySelector('optgroup[data-ea-grp="meters"]');
            if (mGrp) mGrp.label = tr("grouping.optgrp.meters", null, "Közmű mérőórák (növekvő számláló)");
            const dGrp = roleSelect.querySelector('optgroup[data-ea-grp="devices"]');
            if (dGrp) dGrp.label = tr("grouping.optgrp.devices", null, "Készülék, kapcsoló, nyitásérzékelő és termosztát");
            UTILITY_METER_ROLE_VALUES.concat(EXTRA_ROLE_VALUES).forEach(val => {
                const opt = roleSelect.querySelector(`option[value="${val}"]`);
                if (opt) opt.textContent = tr(`grouping.role.${val}`, null, opt.textContent);
            });
            return;
        }

        roleSelect.dataset.extraRolesAdded = "1";
        const existingValues = new Set(Array.from(roleSelect.options).map(o => o.value));

        const meterGrp = document.createElement("optgroup");
        meterGrp.dataset.eaGrp = "meters";
        meterGrp.label = tr("grouping.optgrp.meters", null, "Közmű mérőórák (növekvő számláló)");
        let addedMeter = false;
        UTILITY_METER_ROLE_VALUES.forEach(val => {
            if (!existingValues.has(val)) {
                const opt = document.createElement("option");
                opt.value = val;
                opt.textContent = tr(`grouping.role.${val}`, null, val);
                meterGrp.appendChild(opt);
                existingValues.add(val);
                addedMeter = true;
            }
        });
        if (addedMeter) roleSelect.appendChild(meterGrp);

        const grp = document.createElement("optgroup");
        grp.dataset.eaGrp = "devices";
        grp.label = tr("grouping.optgrp.devices", null, "Készülék, kapcsoló, nyitásérzékelő és termosztát");
        let addedAny = false;
        EXTRA_ROLE_VALUES.forEach(val => {
            if (!existingValues.has(val)) {
                const opt = document.createElement("option");
                opt.value = val;
                opt.textContent = tr(`grouping.role.${val}`, null, val);
                grp.appendChild(opt);
                existingValues.add(val);
                addedAny = true;
            }
        });
        if (addedAny) roleSelect.appendChild(grp);
    }

    function ensureToolbar(entitiesView) {
        const existingBar = document.getElementById("ea-grouping-toolbar");
        if (existingBar) {
            if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(existingBar);
            refreshToolbarFilterOptions();
            return;
        }

        const table = entitiesView.querySelector("table");
        if (!table) return;

        const bar = document.createElement("div");
        bar.id = "ea-grouping-toolbar";
        bar.style.cssText = "display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; background:rgba(14,165,233,0.08); border:1px solid rgba(14,165,233,0.3); border-radius:8px; padding:10px 14px; margin-bottom:12px;";

        bar.innerHTML = `
            <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
                <span style="font-size:0.85rem; font-weight:600; color:var(--accent, #38bdf8);" data-i18n="grouping.toolbar.filter_lbl">📂 Szűrés csoportra / helyiségre:</span>
                <select id="ea-group-filter-select" style="min-width:190px; padding:6px 10px; border-radius:6px;">
                    <option value="">${esc(tr("grouping.toolbar.all_opt", null, "Összes csoport / helyiség"))}</option>
                </select>
                <span id="ea-group-filter-count" style="font-size:0.8rem; color:var(--muted);"></span>
            </div>
            <div style="display:flex; align-items:center; gap:8px;">
                <button type="button" class="btn" id="ea-save-grouping-btn" onclick="EntityGroupingModule.saveAllGrouping()" data-i18n="grouping.toolbar.btn_save">
                    💾 Csoportosítás és eszköz-párosítás mentése
                </button>
            </div>
        `;

        table.parentElement.insertBefore(bar, table);
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(bar);
        refreshToolbarFilterOptions();

        const sel = document.getElementById("ea-group-filter-select");
        if (sel) {
            sel.addEventListener("change", applyGroupFilter);
        }
    }

    function refreshToolbarFilterOptions() {
        const sel = document.getElementById("ea-group-filter-select");
        if (!sel) return;
        const prev = sel.value;
        let html = `<option value="">${esc(tr("grouping.toolbar.all_opt", null, "Összes csoport / helyiség"))}</option>`;
        (meta.groups || []).forEach(g => {
            html += `<option value="${esc(g)}">${esc(g)}</option>`;
        });
        sel.innerHTML = html;
        if (prev) sel.value = prev;
    }

    function applyGroupFilter() {
        const sel = document.getElementById("ea-group-filter-select");
        const countEl = document.getElementById("ea-group-filter-count");
        const entitiesView = document.getElementById("view-entities");
        if (!sel || !entitiesView) return;

        const filterVal = sel.value.trim().toLowerCase();
        const rows = Array.from(entitiesView.querySelectorAll("tbody tr"));
        let visibleCount = 0;

        rows.forEach(trEl => {
            const grpInput = trEl.querySelector(".ea-group-input");
            const rowGrp = (grpInput ? grpInput.value : "").trim().toLowerCase();
            const show = !filterVal || rowGrp === filterVal;
            trEl.style.display = show ? "" : "none";
            if (show) visibleCount += 1;
        });

        if (countEl) {
            countEl.textContent = filterVal
                ? tr("grouping.toolbar.match_count", { count: visibleCount }, `(${visibleCount} találat)`)
                : "";
        }
    }

    function extractEntityIdFromRow(trEl) {
        if (trEl.dataset.entityId) return trEl.dataset.entityId;
        const codeEl = trEl.querySelector("code");
        if (codeEl && codeEl.textContent.includes(".")) {
            return codeEl.textContent.trim();
        }
        const cells = Array.from(trEl.querySelectorAll("td"));
        for (const td of cells) {
            const m = td.textContent.match(/\b[a-z_]+\.[a-z0-9_]+\b/i);
            if (m) return m[0];
        }
        return "";
    }

    function extractFriendlyNameFromRow(trEl, eid) {
        const firstTd = trEl.querySelector("td");
        if (!firstTd) return "";
        const boldEl = firstTd.querySelector("strong, b, div");
        if (boldEl) {
            const txt = boldEl.textContent.trim();
            if (txt && txt !== eid && !txt.includes(".")) {
                return txt;
            }
        }
        return "";
    }

    function enhanceEntitiesTable(forceRefreshTargets = false) {
        if (isEnhancing) return;
        const entitiesView = document.getElementById("view-entities");
        if (!entitiesView) return;

        const table = entitiesView.querySelector("table");
        if (!table) return;

        isEnhancing = true;
        if (observer) observer.disconnect();

        try {
            ensureDatalist();
            ensureToolbar(entitiesView);

            const headRow = table.querySelector("thead tr");
            if (headRow) {
                let targetTh = headRow.querySelector(".ea-target-th");
                if (!targetTh) {
                    const ths = Array.from(headRow.querySelectorAll("th"));
                    const groupTh = ths.find(th => {
                        const i18nKey = th.getAttribute("data-i18n") || "";
                        const txt = th.textContent.toLowerCase();
                        return i18nKey === "entities.list.col_group" || txt.includes("csoport") || txt.includes("helyiség") || txt.includes("group");
                    });
                    targetTh = document.createElement("th");
                    targetTh.className = "ea-target-th";
                    targetTh.setAttribute("data-i18n", "grouping.col_target");
                    targetTh.textContent = tr("grouping.col_target", null, "Kapcsolt eszköz (Hőleadó / Nyílászáró)");
                    if (groupTh && groupTh.nextSibling) {
                        headRow.insertBefore(targetTh, groupTh.nextSibling);
                    } else {
                        headRow.appendChild(targetTh);
                    }
                } else {
                    targetTh.textContent = tr("grouping.col_target", null, "Kapcsolt eszköz (Hőleadó / Nyílászáró)");
                }
            }

            const grpPh = tr("grouping.group_ph", null, "Válassz vagy írj be...");
            const bodyRows = Array.from(table.querySelectorAll("tbody tr"));
            bodyRows.forEach(trEl => {
                const eid = extractEntityIdFromRow(trEl);
                if (!eid) return;
                trEl.dataset.entityId = eid;

                const saved = savedByEntityId[eid] || null;
                const roleSelect = trEl.querySelector("select");
                if (roleSelect) {
                    ensureExtraRoleOptions(roleSelect, forceRefreshTargets);
                    if (saved && saved.role && roleSelect.value !== saved.role) {
                        roleSelect.value = saved.role;
                    }
                }

                const textInputs = Array.from(trEl.querySelectorAll("input[type='text'], input:not([type])"));
                const groupInput = textInputs.find(inp => !inp.classList.contains("ea-unit-input")) || textInputs[0];

                if (roleSelect && roleSelect.dataset.eaRoleListener !== "1") {
                    roleSelect.dataset.eaRoleListener = "1";
                    roleSelect.addEventListener("change", () => {
                        const newRole = roleSelect.value || "";
                        if (
                            UTILITY_METER_ROLE_VALUES.includes(newRole) &&
                            groupInput &&
                            !groupInput.value.trim()
                        ) {
                            groupInput.value = "Közművek / Mérők";
                        }
                        const targetSel = trEl.querySelector(".ea-target-select");
                        const curGrp = groupInput ? groupInput.value : "";
                        populateTargetSelect(targetSel, curGrp, targetSel ? targetSel.value : "", newRole);
                    });
                }

                if (groupInput && !groupInput.classList.contains("ea-group-input")) {
                    groupInput.classList.add("ea-group-input");
                    groupInput.setAttribute("list", "ea-standard-groups");
                    groupInput.setAttribute("autocomplete", "off");
                    groupInput.placeholder = grpPh;

                    if (saved && saved.group_name) {
                        groupInput.value = normalizeGroupInput(saved.group_name);
                    } else if (groupInput.value) {
                        groupInput.value = normalizeGroupInput(groupInput.value);
                    }

                    const onGroupChanged = () => {
                        const norm = normalizeGroupInput(groupInput.value);
                        groupInput.value = norm;
                        if (norm && !(meta.groups || []).some(g => g.toLowerCase() === norm.toLowerCase())) {
                            meta.groups.push(norm);
                            ensureDatalist();
                            refreshToolbarFilterOptions();
                        }
                        const targetSel = trEl.querySelector(".ea-target-select");
                        const curRole = roleSelect ? roleSelect.value : "";
                        populateTargetSelect(targetSel, norm, targetSel ? targetSel.value : "", curRole);
                    };

                    groupInput.addEventListener("change", onGroupChanged);
                    groupInput.addEventListener("input", () => {
                        const targetSel = trEl.querySelector(".ea-target-select");
                        const curRole = roleSelect ? roleSelect.value : "";
                        populateTargetSelect(targetSel, groupInput.value, targetSel ? targetSel.value : "", curRole);
                    });
                } else if (groupInput && forceRefreshTargets) {
                    groupInput.placeholder = grpPh;
                }

                const curRoleVal = roleSelect ? roleSelect.value : (saved ? (saved.role || "") : "");
                const existingTargetTd = trEl.querySelector(".ea-target-td");
                if (!existingTargetTd) {
                    const targetTd = document.createElement("td");
                    targetTd.className = "ea-target-td";
                    const targetSelect = document.createElement("select");
                    targetSelect.className = "ea-target-select";
                    targetSelect.style.maxWidth = "270px";
                    targetTd.appendChild(targetSelect);

                    const groupTd = groupInput ? groupInput.closest("td") : null;
                    if (groupTd && groupTd.nextSibling) {
                        trEl.insertBefore(targetTd, groupTd.nextSibling);
                    } else {
                        trEl.appendChild(targetTd);
                    }

                    const curGroup = groupInput ? groupInput.value : (saved ? saved.group_name : "");
                    const savedTargetVal = (saved && saved.target_type && saved.target_id)
                        ? `${saved.target_type}:${saved.target_id}`
                        : "";
                    populateTargetSelect(targetSelect, curGroup, savedTargetVal, curRoleVal);
                } else if (forceRefreshTargets) {
                    const targetSelect = existingTargetTd.querySelector(".ea-target-select");
                    if (targetSelect) {
                        const curGroup = groupInput ? groupInput.value : (saved ? saved.group_name : "");
                        const curVal = targetSelect.value || ((saved && saved.target_type && saved.target_id)
                            ? `${saved.target_type}:${saved.target_id}`
                            : "");
                        populateTargetSelect(targetSelect, curGroup, curVal, curRoleVal);
                    }
                }
            });

            applyGroupFilter();
        } finally {
            isEnhancing = false;
            if (observer && entitiesView) {
                observer.observe(entitiesView, { childList: true, subtree: true });
            }
        }
    }

    async function loadMetadata() {
        const res = await fetch(`/api/entities/grouping-metadata?_t=${Date.now()}`, { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        meta = data;
        savedByEntityId = Object.fromEntries(
            (data.saved_entities || []).map(item => [item.entity_id, item])
        );
        enhanceEntitiesTable(true);
    }

    async function saveAllGrouping() {
        const entitiesView = document.getElementById("view-entities");
        if (!entitiesView) return;

        const rows = Array.from(entitiesView.querySelectorAll("tbody tr"));
        const items = [];

        rows.forEach(trEl => {
            const eid = trEl.dataset.entityId;
            if (!eid) return;

            const selects = Array.from(trEl.querySelectorAll("select")).filter(
                s => !s.classList.contains("ea-target-select")
            );
            const roleSel = selects[0];
            const role = roleSel ? roleSel.value : "ignore";

            const grpInp = trEl.querySelector(".ea-group-input");
            const groupName = grpInp ? normalizeGroupInput(grpInp.value) : "";
            if (grpInp) grpInp.value = groupName;

            const targetSel = trEl.querySelector(".ea-target-select");
            const rawTarget = targetSel ? targetSel.value : "";
            let targetType = "";
            let targetId = null;
            if (rawTarget && rawTarget.includes(":")) {
                const parts = rawTarget.split(":");
                targetType = parts[0];
                targetId = parseInt(parts[1], 10) || null;
            }

            const existing = savedByEntityId[eid] || {};
            const rowFname = extractFriendlyNameFromRow(trEl, eid);
            items.push({
                entity_id: eid,
                friendly_name: existing.friendly_name || rowFname || "",
                role: role,
                group_name: groupName,
                unit: existing.unit || "",
                target_type: targetType,
                target_id: targetId
            });
        });

        const res = await fetch("/api/entities/save-grouping", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ items })
        });

        if (res.ok) {
            await loadMetadata();
            if (typeof showToast === "function") {
                showToast(tr("grouping.toast_saved", null, "✅ Entitások csoportosítása és eszköz-párosítása elmentve!"));
            }
        }
    }

    function init() {
        if (!initialized) {
            initialized = true;
            window.addEventListener("ea-lang-changed", () => {
                enhanceEntitiesTable(true);
            });
            const entitiesView = document.getElementById("view-entities");
            if (entitiesView) {
                observer = new MutationObserver((mutations) => {
                    const hasTableChange = mutations.some(m =>
                        Array.from(m.addedNodes).some(n =>
                            n.nodeType === 1 && (
                                n.tagName === "TR" ||
                                n.tagName === "TBODY" ||
                                n.tagName === "TABLE" ||
                                (n.querySelector && n.querySelector("tbody tr"))
                            )
                        )
                    );
                    if (hasTableChange) {
                        enhanceEntitiesTable(false);
                    }
                });
                observer.observe(entitiesView, { childList: true, subtree: true });
            }
        }
        loadMetadata();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }

    return { init, loadMetadata, saveAllGrouping, enhanceEntitiesTable };
})();
