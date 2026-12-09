window.GlobalEditModule = (() => {
    function tr(key, params = null, fallback = "") {
        if (window.I18n && typeof window.I18n.t === "function") {
            return window.I18n.t(key, params, fallback);
        }
        return fallback || key;
    }

    function getFieldLabel(colName) {
        return tr(`gedit.field.${colName}`, null, colName);
    }

    function getEnumOptions(colName) {
        const defs = {
            opening_type: [
                { value: "window", key: "settings.win.cat_window", fb: "Ablak" },
                { value: "door", key: "settings.win.cat_door", fb: "Ajtó / Teraszajtó" },
                { value: "garage_door", key: "settings.win.cat_garage", fb: "Garázsajtó" },
            ],
            frame_material: [
                { value: "pvc", key: "settings.win.f_pvc", fb: "Műanyag (PVC)" },
                { value: "pvc_alu", key: "settings.win.f_pvc_alu", fb: "Műanyag + Alu (PVC+Alu)" },
                { value: "wood_modern", key: "settings.win.f_wood_modern", fb: "Korszerű fa" },
                { value: "wood_alu", key: "settings.win.f_wood_alu", fb: "Fa-Alumínium" },
                { value: "wood_old", key: "settings.win.f_wood_old", fb: "Régi fa (gerébtokos)" },
                { value: "alu", key: "settings.win.f_alu", fb: "Alumínium" },
            ],
            glazing_layers: [
                { value: "0", key: "settings.win.glazing_0", fb: "Nincs üveg (tömör)" },
                { value: "1", key: "settings.win.glazing_1", fb: "1 rétegű" },
                { value: "2", key: "settings.win.glazing_2", fb: "2 rétegű" },
                { value: "3", key: "settings.win.glazing_3", fb: "3 rétegű" },
            ],
            gas_lowe: [
                { value: "none", key: "gedit.opt_no_glass", fb: "Nincs üveg" },
                { value: "air", key: "settings.win.gas_air", fb: "Levegő (régi)" },
                { value: "argon_lowe", key: "settings.win.gas_argon", fb: "Argon + Low-E" },
                { value: "krypton_lowe", key: "settings.win.gas_krypton", fb: "Kripton + 2×Low-E" },
            ],
            garage_door_type: [
                { value: "", key: "gedit.opt_no_garage", fb: "— Nem garázsajtó —" },
                { value: "solid_wood", key: "settings.win.g_solid_wood", fb: "Tömörfa garázsajtó (1,8–2,5 W/m²K)" },
                { value: "insulated_wood_40", key: "settings.win.g_ins_40", fb: "Hőszigetelt fa 40–45 mm, PU/EPS (1,1–1,5 W/m²K)" },
                { value: "insulated_double_wood", key: "settings.win.g_ins_double", fb: "Hőszigetelt kétszárnyú fa (1,2–1,6 W/m²K)" },
                { value: "thick_wood_60", key: "settings.win.g_thick_60", fb: "Vastagított fa 60+ mm (0,8–1,1 W/m²K)" },
            ],
            air_gap_mode: [
                { value: "closed", key: "settings.rooms.gap_closed_opt", fb: "Zárt légrés (R=0,18)" },
                { value: "slightly_ventilated", key: "settings.rooms.gap_vent_opt", fb: "Enyhén szellőző (R=0,09)" },
            ],
            role: [
                { value: "ground_floor", key: "settings.slabs.role_ground", fb: "Talajon fekvő padló" },
                { value: "basement_ceiling", key: "settings.slabs.role_basement", fb: "Pince / garázs feletti födém" },
                { value: "intermediate", key: "settings.slabs.role_intermediate", fb: "Szintek közötti (közbenső) födém" },
                { value: "roof_slab", key: "settings.slabs.role_roof", fb: "Zárófödém / tető" },
            ],
            structure_material: [
                { value: "concrete", key: "settings.slabs.mat_concrete", fb: "Vasbeton / monolit" },
                { value: "beam_brick", key: "settings.slabs.mat_beam", fb: "Betongerenda + béléstest" },
                { value: "wood", key: "settings.slabs.mat_wood", fb: "Fafödém" },
                { value: "lightweight", key: "settings.slabs.mat_lightweight", fb: "Könnyűszerkezetes" },
                { value: "lean_concrete", key: "settings.slabs.mat_lean", fb: "Szerelőbeton / kavicságy" },
            ],
            insulation_type: [
                { value: "none", key: "settings.ins.ins_none", fb: "Nincs szigetelés" },
                { value: "eps", key: "settings.ins.ins_eps", fb: "EPS (fehér polisztirol)" },
                { value: "graphite_eps", key: "settings.ins.ins_graphite", fb: "Grafitos EPS" },
                { value: "xps", key: "settings.slabs.ins_xps", fb: "XPS (zártcellás)" },
                { value: "rockwool", key: "settings.ins.ins_rockwool", fb: "Kőzetgyapot" },
                { value: "glasswool", key: "settings.slabs.ins_glasswool", fb: "Üveggyapot" },
                { value: "cellulose", key: "settings.slabs.ins_cellulose", fb: "Fújt cellulóz" },
                { value: "pur", key: "settings.slabs.ins_pur", fb: "Szórt PUR / PIR hab" },
            ],
            below_boundary: [
                { value: "auto", key: "settings.boundary.auto", fb: "Automatikus (szint alapján)" },
                { value: "ground", key: "settings.boundary.ground", fb: "Talaj (b = 0,50)" },
                { value: "unheated", key: "settings.boundary.unheated_below", fb: "Fűtetlen tér / pince (b = 0,60)" },
                { value: "heated", key: "settings.boundary.heated", fb: "Fűtött szint (b = 0)" },
                { value: "exterior", key: "settings.boundary.exterior_below", fb: "Külső tér / áthajtó (b = 1,0)" },
            ],
            above_boundary: [
                { value: "auto", key: "settings.boundary.auto", fb: "Automatikus (szint alapján)" },
                { value: "unheated", key: "settings.boundary.unheated_above", fb: "Fűtetlen padlás (b = 0,92)" },
                { value: "heated", key: "settings.boundary.heated", fb: "Fűtött szint (b = 0)" },
                { value: "exterior", key: "settings.boundary.exterior_above", fb: "Külső tér / lapostető (b = 1,0)" },
            ],
            is_heated: [
                { value: "1", key: "gedit.opt_heated_yes", fb: "Igen (fűtött helyiség)" },
                { value: "0", key: "gedit.opt_heated_no", fb: "Nem (fűtetlen, pl. pincegarázs)" },
            ],
        };
        const arr = defs[colName];
        if (!arr) return null;
        return arr.map((o) => ({ value: o.value, label: tr(o.key, null, o.fb) }));
    }

    function getOptionalLookupEmptyLabel(colName) {
        if (colName === "secondary_window_type_id") return tr("settings.rooms.single_opt", null, "— Szimpla (nincs belső nyílászáró) —");
        if (colName === "below_layer_id" || colName === "above_layer_id") return tr("settings.rooms.layer_default_opt", null, "— Alapértelmezett (épület általános) —");
        return "";
    }

    const DELETE_FN_TO_TABLE = [
        { regex: /deleteSlabLayer\(\s*(\d+)\s*\)/, table: "slab_layers" },
        { regex: /deleteWindowType\(\s*(\d+)\s*\)/, table: "window_types" },
        { regex: /deleteHeatEmitter\(\s*(\d+)\s*\)/, table: "heat_emitters" },
        { regex: /deleteEmitter\(\s*(\d+)\s*\)/, table: "heat_emitters" },
        { regex: /deleteHeatGenerator\(\s*(\d+)\s*\)/, table: "heat_generators" },
        { regex: /deleteGenerator\(\s*(\d+)\s*\)/, table: "heat_generators" },
        { regex: /deleteHvacComponent\(\s*(\d+)\s*\)/, table: "hvac_components" },
        { regex: /deleteHvac\(\s*(\d+)\s*\)/, table: "hvac_components" },
        { regex: /deleteRoomOpening\(\s*(\d+)\s*\)/, table: "room_openings" },
        { regex: /deleteOpening\(\s*(\d+)\s*\)/, table: "room_openings" },
        { regex: /deleteRoomEmitter\(\s*(\d+)\s*\)/, table: "room_emitters" },
        { regex: /deleteRoomGenerator\(\s*(\d+)\s*\)/, table: "room_generators" },
        { regex: /deleteRoom\(\s*(\d+)\s*\)/, table: "rooms" }
    ];

    let currentEdit = null;
    let observer = null;

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function ensureModal() {
        let modal = document.getElementById("global-edit-modal");
        if (modal) {
            if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(modal);
            return;
        }

        modal = document.createElement("div");
        modal.id = "global-edit-modal";
        modal.style.cssText = [
            "display:none",
            "position:fixed",
            "inset:0",
            "background:rgba(2, 6, 23, 0.78)",
            "z-index:9999",
            "align-items:center",
            "justify-content:center",
            "padding:16px"
        ].join(";");

        modal.innerHTML = `
            <div style="background:var(--card, #1e293b); border:1px solid var(--border, #334155); border-radius:12px; width:100%; max-width:540px; max-height:90vh; overflow-y:auto; padding:20px; box-shadow:0 20px 45px rgba(0,0,0,0.55);">
                <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border, #334155); padding-bottom:10px; margin-bottom:16px;">
                    <h3 id="global-edit-title" style="margin:0; font-size:1.08rem;" data-i18n="gedit.modal_title">✏️ Elem szerkesztése</h3>
                    <button type="button" class="btn btn-secondary" style="padding:4px 10px;" onclick="GlobalEditModule.closeModal()">✕</button>
                </div>
                <form id="global-edit-form" onsubmit="GlobalEditModule.submitEdit(event)">
                    <div id="global-edit-fields" style="display:flex; flex-direction:column; gap:12px;"></div>
                    <div style="display:flex; justify-content:flex-end; gap:10px; margin-top:18px; border-top:1px solid var(--border, #334155); padding-top:12px;">
                        <button type="button" class="btn btn-secondary" onclick="GlobalEditModule.closeModal()" data-i18n="gedit.btn_cancel">Mégse</button>
                        <button type="submit" class="btn" data-i18n="gedit.btn_save">💾 Módosítások mentése</button>
                    </div>
                </form>
            </div>
        `;

        modal.addEventListener("click", (e) => {
            if (e.target === modal) closeModal();
        });

        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && modal.style.display === "flex") {
                closeModal();
            }
        });

        document.body.appendChild(modal);
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(modal);
    }

    function resolveTarget(btn) {
        if (btn.dataset.editTable && btn.dataset.editId) {
            return { table: btn.dataset.editTable, id: Number(btn.dataset.editId) };
        }
        const onclickAttr = btn.getAttribute("onclick") || "";
        for (const rule of DELETE_FN_TO_TABLE) {
            const m = onclickAttr.match(rule.regex);
            if (m) {
                return { table: rule.table, id: Number(m[1]) };
            }
        }
        return null;
    }

    function injectEditButtons() {
        const settingsRoot = document.getElementById("view-settings");
        if (!settingsRoot) return;

        const editTitle = tr("gedit.btn_title", null, "Szerkesztés");
        settingsRoot.querySelectorAll("button.global-edit-btn").forEach((b) => {
            b.title = editTitle;
        });

        const buttons = settingsRoot.querySelectorAll("button[onclick]");
        buttons.forEach((btn) => {
            if (btn.classList.contains("global-edit-btn")) return;
            if (btn.dataset.hasEditBtn === "1") return;

            const target = resolveTarget(btn);
            if (!target) return;

            btn.dataset.hasEditBtn = "1";

            const editBtn = document.createElement("button");
            editBtn.type = "button";
            editBtn.className = "btn btn-secondary global-edit-btn";
            editBtn.title = editTitle;
            editBtn.textContent = "✏️";
            editBtn.style.cssText = "padding: 3px 8px; font-size: 0.78rem; margin-right: 4px;";
            editBtn.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                openEdit(target.table, target.id);
            });

            btn.parentNode.insertBefore(editBtn, btn);
        });
    }

    function syncEditFormVisibility(table) {
        const form = document.getElementById("global-edit-form");
        if (!form) return;

        const setFieldVisible = (name, visible) => {
            const el = form.elements[name];
            if (el && el.closest(".field")) {
                el.closest(".field").style.display = visible ? "flex" : "none";
            }
        };

        if (table === "window_types") {
            const opType = form.elements["opening_type"] ? form.elements["opening_type"].value : "window";
            const layers = form.elements["glazing_layers"] ? (parseInt(form.elements["glazing_layers"].value, 10) || 0) : 2;
            const isGarage = opType === "garage_door";
            const hasGlass = layers > 0;

            setFieldVisible("garage_door_type", isGarage);
            setFieldVisible("frame_material", !isGarage);
            setFieldVisible("gas_lowe", hasGlass);
            setFieldVisible("glass_width_cm", hasGlass && opType !== "window");
            setFieldVisible("glass_height_cm", hasGlass && opType !== "window");
            setFieldVisible("glass_area_m2", hasGlass && opType !== "window");
        } else if (table === "room_openings") {
            const secEl = form.elements["secondary_window_type_id"];
            const hasSec = Boolean(secEl && secEl.value);
            setFieldVisible("air_gap_mode", hasSec);
            setFieldVisible("opening_type", false);
        } else if (table === "slab_layers") {
            const insEl = form.elements["insulation_type"];
            const hasIns = Boolean(insEl && insEl.value && insEl.value !== "none");
            setFieldVisible("insulation_cm", hasIns);
        }
    }

    function wireDynamicEditHandlers(table) {
        const form = document.getElementById("global-edit-form");
        if (!form) return;

        if (table === "window_types") {
            ["opening_type", "glazing_layers"].forEach((fname) => {
                const el = form.elements[fname];
                if (el) {
                    el.addEventListener("change", () => {
                        if (fname === "opening_type" && el.value === "garage_door" && form.elements["garage_door_type"] && !form.elements["garage_door_type"].value) {
                            form.elements["garage_door_type"].value = "solid_wood";
                        }
                        if (fname === "glazing_layers" && el.value === "0" && form.elements["gas_lowe"]) {
                            form.elements["gas_lowe"].value = "none";
                        } else if (fname === "glazing_layers" && el.value !== "0" && form.elements["gas_lowe"] && form.elements["gas_lowe"].value === "none") {
                            form.elements["gas_lowe"].value = "argon_lowe";
                        }
                        syncEditFormVisibility(table);
                    });
                }
            });

            const autoCalcArea = (wName, hName, aName) => {
                const wEl = form.elements[wName];
                const hEl = form.elements[hName];
                const aEl = form.elements[aName];
                if (!wEl || !hEl || !aEl) return;
                const recalc = () => {
                    const w = parseFloat(wEl.value) || 0;
                    const h = parseFloat(hEl.value) || 0;
                    if (w > 0 && h > 0) aEl.value = ((w * h) / 10000).toFixed(2);
                };
                wEl.addEventListener("input", recalc);
                hEl.addEventListener("input", recalc);
            };
            autoCalcArea("width_cm", "height_cm", "area_m2");
            autoCalcArea("glass_width_cm", "glass_height_cm", "glass_area_m2");
        } else if (table === "room_openings") {
            const secEl = form.elements["secondary_window_type_id"];
            if (secEl) {
                secEl.addEventListener("change", () => syncEditFormVisibility(table));
            }
        } else if (table === "slab_layers") {
            const insEl = form.elements["insulation_type"];
            if (insEl) {
                insEl.addEventListener("change", () => {
                    if (insEl.value === "none" && form.elements["insulation_cm"]) {
                        form.elements["insulation_cm"].value = "0";
                    }
                    syncEditFormVisibility(table);
                });
            }
        }
        syncEditFormVisibility(table);
    }

    async function openEdit(table, id) {
        ensureModal();
        const modal = document.getElementById("global-edit-modal");
        const titleEl = document.getElementById("global-edit-title");
        const fieldsEl = document.getElementById("global-edit-fields");

        titleEl.textContent = tr("gedit.loading", null, "⏳ Adatok betöltése...");
        fieldsEl.innerHTML = "";
        modal.style.display = "flex";

        const res = await fetch(`/api/settings/item/${encodeURIComponent(table)}/${id}`);
        const data = await res.json();

        if (!res.ok) {
            closeModal();
            if (typeof showToast === "function") showToast(data.detail || tr("gedit.err_load", null, "Hiba a betöltéskor."));
            return;
        }

        currentEdit = data;
        titleEl.textContent = `✏️ ${data.title} (#${id})`;

        fieldsEl.innerHTML = data.columns.map((col) => {
            const label = getFieldLabel(col.name);
            const currentVal = data.item[col.name] ?? "";
            const lookupList = data.lookups[col.name];
            const optEmpty = getOptionalLookupEmptyLabel(col.name);

            if (Array.isArray(lookupList) && (lookupList.length > 0 || optEmpty)) {
                let emptyOpt = "";
                if (!col.notnull || optEmpty) {
                    const emptyLbl = optEmpty || tr("gedit.opt_none", null, "— Nincs kiválasztva —");
                    emptyOpt = `<option value="" ${currentVal === "" || currentVal === null ? "selected" : ""}>${esc(emptyLbl)}</option>`;
                }
                const options = emptyOpt + lookupList.map((opt) =>
                    `<option value="${esc(opt.id)}" ${String(opt.id) === String(currentVal) ? "selected" : ""}>${esc(opt.label)}</option>`
                ).join("");
                return `
                    <div class="field">
                        <label>${esc(label)}</label>
                        <select name="${esc(col.name)}" style="width:100%;">${options}</select>
                    </div>
                `;
            }

            const enumOpts = getEnumOptions(col.name);
            if (enumOpts) {
                const curStr = String(currentVal ?? "");
                const hasMatch = enumOpts.some((o) => String(o.value) === curStr);
                let options = enumOpts.map((o) =>
                    `<option value="${esc(o.value)}" ${String(o.value) === curStr ? "selected" : ""}>${esc(o.label)}</option>`
                ).join("");
                if (curStr && !hasMatch) {
                    options = `<option value="${esc(curStr)}" selected>${esc(curStr)}</option>` + options;
                }
                return `
                    <div class="field">
                        <label>${esc(label)}</label>
                        <select name="${esc(col.name)}" style="width:100%;">${options}</select>
                    </div>
                `;
            }

            const isNumeric = col.type.includes("INT") || col.type.includes("REAL") || col.type.includes("FLOAT") || col.type.includes("NUM");
            const inputType = isNumeric ? "number" : "text";
            const stepAttr = (col.type.includes("REAL") || col.type.includes("FLOAT") || col.type.includes("NUM")) ? 'step="any"' : "";

            return `
                <div class="field">
                    <label>${esc(label)}</label>
                    <input type="${inputType}" ${stepAttr} name="${esc(col.name)}" value="${esc(currentVal)}" style="width:100%;">
                </div>
            `;
        }).join("");

        wireDynamicEditHandlers(table);
    }

    function closeModal() {
        const modal = document.getElementById("global-edit-modal");
        if (modal) modal.style.display = "none";
        currentEdit = null;
    }

    async function submitEdit(event) {
        event.preventDefault();
        if (!currentEdit) return;

        const form = document.getElementById("global-edit-form");
        const fields = {};
        for (const col of currentEdit.columns) {
            const el = form.elements[col.name];
            if (el) fields[col.name] = el.value;
        }

        const res = await fetch(`/api/settings/item/${encodeURIComponent(currentEdit.table)}/${currentEdit.item.id}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ fields })
        });
        const data = await res.json();

        if (!res.ok) {
            if (typeof showToast === "function") showToast(`❌ ${data.detail || tr("gedit.err_save", null, "Mentési hiba")}`);
            return;
        }

        closeModal();
        if (typeof showToast === "function") showToast(tr("gedit.toast_saved", null, "✅ Módosítás elmentve!"));
        await refreshSettingsViews();
    }

    async function refreshSettingsViews() {
        const reloaders = [
            "loadAllSettings",
            "loadBuilding",
            "loadSlabLayers",
            "loadWindowTypes",
            "loadHeatEmitters",
            "loadHeatGenerators",
            "loadHvacComponents",
            "loadSolar",
            "loadRooms"
        ];
        for (const fnName of reloaders) {
            if (typeof window[fnName] === "function") {
                await window[fnName]();
                if (fnName === "loadAllSettings") break;
            }
        }
        if (window.EntityGroupingModule && typeof window.EntityGroupingModule.loadMetadata === "function") {
            window.EntityGroupingModule.loadMetadata();
        }
        injectEditButtons();
    }

    function init() {
        injectEditButtons();
        window.addEventListener("ea-lang-changed", () => {
            injectEditButtons();
            const modal = document.getElementById("global-edit-modal");
            if (modal && window.I18n && typeof window.I18n.apply === "function") {
                window.I18n.apply(modal);
            }
        });
        const settingsRoot = document.getElementById("view-settings");
        if (settingsRoot && !observer) {
            observer = new MutationObserver(() => injectEditButtons());
            observer.observe(settingsRoot, { childList: true, subtree: true });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }

    return { init, openEdit, closeModal, submitEdit, injectEditButtons };
})();
