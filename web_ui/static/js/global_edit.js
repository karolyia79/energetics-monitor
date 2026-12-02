window.GlobalEditModule = (() => {
    const FIELD_LABELS = {
        name: "Megnevezés",
        room_id: "Helyiség",
        window_type_id: "Nyílászáró típus (külső / fő)",
        secondary_window_type_id: "Belső (dupla) nyílászáró (opcionális)",
        air_gap_mode: "Légrés típusa (dupla nyílászárónál)",
        opening_type: "Kategória",
        opening_type_id: "Nyílászáró típus",
        frame_material: "Keret anyaga",
        glazing_layers: "Üvegezés rétegszáma",
        gas_lowe: "Üveg gáz / bevonat",
        width_cm: "Szélesség (cm)",
        height_cm: "Magasság (cm)",
        glass_width_cm: "Üveg szélesség (cm)",
        glass_height_cm: "Üveg magasság (cm)",
        glass_area_m2: "Üveg felület (m²)",
        garage_door_type: "Garázsajtó kivitele",
        emitter_id: "Hőleadó típus",
        emitter_type_id: "Hőleadó típus",
        generator_id: "Hőtermelő típus",
        generator_type_id: "Hőtermelő típus",
        u_value: "Hőátbocsátási tényező U (W/m²K)",
        g_value: "Napsugárzás átbocsátás (g-érték)",
        width: "Szélesség (m)",
        width_m: "Szélesség (m)",
        height: "Magasság (m)",
        height_m: "Magasság (m)",
        area: "Alapterület (m²)",
        area_m2: "Felület / Alapterület (m²)",
        ceiling_height: "Belmagasság (m)",
        ceiling_height_m: "Belmagasság (m)",
        heated_floors: "Fűtött szintek száma",
        floor_level: "Szint (pl. -1 = Pince, 0 = Földszint, 1 = 1. emelet)",
        below_boundary: "Alatta lévő tér",
        below_layer_id: "Alsó rétegrend (padló / födém)",
        above_boundary: "Fölötte lévő tér",
        above_layer_id: "Felső rétegrend (födém / tető)",
        ext_wall_length_m: "Külső fal hossza (m) — üres = becsült, 0 = belső helyiség",
        plinth_length_m: "Lábazat hossza (m) — üres = becsült, 0 = nincs lábazat",
        role: "Rétegrend szerepe",
        structure_material: "Tartószerkezet anyaga",
        structure_cm: "Tartószerkezet vastagsága (cm)",
        insulation_type: "Hőszigetelés anyaga",
        insulation_cm: "Hőszigetelés vastagsága (cm)",
        screed_cm: "Aljzatbeton / esztrich vastagsága (cm)",
        custom_u_value: "Egyedi U-érték felülírás (W/m²K, opcionális)",
        volume_m3: "Légtérfogat (m³)",
        volume_l: "Térfogat (liter)",
        emitter_type: "Hőleadó jellege",
        generator_type: "Hőtermelő jellege",
        component_type: "Komponens típusa",
        power_w: "Névleges teljesítmény (W)",
        power_kw: "Névleges teljesítmény (kW)",
        rated_power_kw: "Névleges teljesítmény (kW)",
        nominal_power_w: "Névleges teljesítmény (W)",
        supply_temp: "Tervezett előremenő (°C)",
        supply_temp_c: "Tervezett előremenő (°C)",
        return_temp: "Tervezett visszatérő (°C)",
        return_temp_c: "Tervezett visszatérő (°C)",
        delta_t: "Tervezett ΔT (K)",
        efficiency: "Hatásfok (0.0 – 1.0 vagy %)",
        efficiency_pct: "Hatásfok (%)",
        cop: "COP / SCOP érték",
        scop: "SCOP érték",
        flow_rate_lpm: "Térfogatáram (L/perc)",
        quantity: "Darabszám (db)",
        count: "Darabszám (db)",
        orientation: "Tájolás (É / K / D / Ny)",
        target_temp: "Célhőmérséklet (°C)",
        target_temp_c: "Célhőmérséklet (°C)",
        is_heated: "Fűtött helyiség (1 = igen, 0 = nem)",
        note: "Megjegyzés"
    };

    const ENUM_OPTIONS = {
        opening_type: [
            { value: "window", label: "Ablak" },
            { value: "door", label: "Ajtó / Teraszajtó" },
            { value: "garage_door", label: "Garázsajtó" }
        ],
        frame_material: [
            { value: "pvc", label: "Műanyag (PVC)" },
            { value: "pvc_alu", label: "Műanyag + Alu (PVC+Alu)" },
            { value: "wood_modern", label: "Korszerű fa" },
            { value: "wood_alu", label: "Fa-Alumínium" },
            { value: "wood_old", label: "Régi fa (gerébtokos)" },
            { value: "alu", label: "Alumínium" }
        ],
        glazing_layers: [
            { value: "0", label: "Nincs üveg (tömör)" },
            { value: "1", label: "1 rétegű" },
            { value: "2", label: "2 rétegű" },
            { value: "3", label: "3 rétegű" }
        ],
        gas_lowe: [
            { value: "none", label: "Nincs üveg" },
            { value: "air", label: "Levegő (régi)" },
            { value: "argon_lowe", label: "Argon + Low-E" },
            { value: "krypton_lowe", label: "Kripton + 2×Low-E" }
        ],
        garage_door_type: [
            { value: "", label: "— Nem garázsajtó —" },
            { value: "solid_wood", label: "Tömörfa garázsajtó (1,8–2,5 W/m²K)" },
            { value: "insulated_wood_40", label: "Hőszigetelt fa 40–45 mm, PU/EPS (1,1–1,5 W/m²K)" },
            { value: "insulated_double_wood", label: "Hőszigetelt kétszárnyú fa (1,2–1,6 W/m²K)" },
            { value: "thick_wood_60", label: "Vastagított fa 60+ mm (0,8–1,1 W/m²K)" }
        ],
        air_gap_mode: [
            { value: "closed", label: "Zárt légrés (R = 0,18 m²K/W)" },
            { value: "slightly_ventilated", label: "Enyhén szellőző légrés (R = 0,09 m²K/W)" }
        ],
        role: [
            { value: "ground_floor", label: "Talajon fekvő padló" },
            { value: "basement_ceiling", label: "Pince / garázs feletti födém" },
            { value: "intermediate", label: "Szintek közötti (közbenső) födém" },
            { value: "roof_slab", label: "Zárófödém / tető" }
        ],
        structure_material: [
            { value: "concrete", label: "Vasbeton / monolit" },
            { value: "beam_brick", label: "Betongerenda + béléstest" },
            { value: "wood", label: "Fafödém" },
            { value: "lightweight", label: "Könnyűszerkezetes" },
            { value: "lean_concrete", label: "Szerelőbeton / kavicságy" }
        ],
        insulation_type: [
            { value: "none", label: "Nincs szigetelés" },
            { value: "eps", label: "EPS (fehér polisztirol)" },
            { value: "graphite_eps", label: "Grafitos EPS" },
            { value: "xps", label: "XPS (zártcellás)" },
            { value: "rockwool", label: "Kőzetgyapot" },
            { value: "glasswool", label: "Üveggyapot" },
            { value: "cellulose", label: "Fújt cellulóz" },
            { value: "pur", label: "Szórt PUR / PIR hab" }
        ],
        below_boundary: [
            { value: "auto", label: "Automatikus (szint alapján)" },
            { value: "ground", label: "Talaj (b = 0,50)" },
            { value: "unheated", label: "Fűtetlen tér / pince / garázs (b = 0,60)" },
            { value: "heated", label: "Fűtött szint (b = 0)" },
            { value: "exterior", label: "Külső tér / áthajtó (b = 1,0)" }
        ],
        above_boundary: [
            { value: "auto", label: "Automatikus (szint alapján)" },
            { value: "unheated", label: "Fűtetlen padlás (b = 0,92)" },
            { value: "heated", label: "Fűtött szint (b = 0)" },
            { value: "exterior", label: "Külső tér / lapostető (b = 1,0)" }
        ],
        is_heated: [
            { value: "1", label: "Igen (fűtött helyiség)" },
            { value: "0", label: "Nem (fűtetlen, pl. pincegarázs)" }
        ]
    };

    const OPTIONAL_LOOKUP_EMPTY_LABELS = {
        secondary_window_type_id: "— Szimpla (nincs belső nyílászáró) —",
        below_layer_id: "— Alapértelmezett (épület általános) —",
        above_layer_id: "— Alapértelmezett (épület általános) —"
    };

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
        if (document.getElementById("global-edit-modal")) return;

        const modal = document.createElement("div");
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
                    <h3 id="global-edit-title" style="margin:0; font-size:1.08rem;">✏️ Elem szerkesztése</h3>
                    <button type="button" class="btn btn-secondary" style="padding:4px 10px;" onclick="GlobalEditModule.closeModal()">✕</button>
                </div>
                <form id="global-edit-form" onsubmit="GlobalEditModule.submitEdit(event)">
                    <div id="global-edit-fields" style="display:flex; flex-direction:column; gap:12px;"></div>
                    <div style="display:flex; justify-content:flex-end; gap:10px; margin-top:18px; border-top:1px solid var(--border, #334155); padding-top:12px;">
                        <button type="button" class="btn btn-secondary" onclick="GlobalEditModule.closeModal()">Mégse</button>
                        <button type="submit" class="btn">💾 Módosítások mentése</button>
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
            editBtn.title = "Szerkesztés";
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
            // Az opening_type mezőt a backend automatikusan szinkronizálja a window_type_id-ből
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

        titleEl.textContent = "⏳ Adatok betöltése...";
        fieldsEl.innerHTML = "";
        modal.style.display = "flex";

        const res = await fetch(`/api/settings/item/${encodeURIComponent(table)}/${id}`);
        const data = await res.json();

        if (!res.ok) {
            closeModal();
            if (typeof showToast === "function") showToast(data.detail || "Hiba a betöltéskor.");
            return;
        }

        currentEdit = data;
        titleEl.textContent = `✏️ ${data.title} (#${id})`;

        fieldsEl.innerHTML = data.columns.map((col) => {
            const label = FIELD_LABELS[col.name] || col.name;
            const currentVal = data.item[col.name] ?? "";
            const lookupList = data.lookups[col.name];

            if (Array.isArray(lookupList) && (lookupList.length > 0 || OPTIONAL_LOOKUP_EMPTY_LABELS[col.name])) {
                let emptyOpt = "";
                if (!col.notnull || OPTIONAL_LOOKUP_EMPTY_LABELS[col.name]) {
                    const emptyLbl = OPTIONAL_LOOKUP_EMPTY_LABELS[col.name] || "— Nincs kiválasztva —";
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

            if (ENUM_OPTIONS[col.name]) {
                const opts = ENUM_OPTIONS[col.name];
                const curStr = String(currentVal ?? "");
                const hasMatch = opts.some((o) => String(o.value) === curStr);
                let options = opts.map((o) =>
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
            if (typeof showToast === "function") showToast(`❌ ${data.detail || "Mentési hiba"}`);
            return;
        }

        closeModal();
        if (typeof showToast === "function") showToast("✅ Módosítás elmentve!");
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
