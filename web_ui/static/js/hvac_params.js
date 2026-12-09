window.HvacParamsModule = (() => {
    let initialized = false;
    let hasManifold = false;
    let cachedState = null;
    let buildingObserver = null;
    let isAnnotating = false;
    let refreshTimer = null;
    let lastFetchTs = 0;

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

    function buildCardHtml() {
        return `
            <div id="hvac-math-params-card" class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:14px;">
                    <h2 style="border:none; margin:0; padding:0;" data-i18n="hvac_params.title">⚙️ Üzemi Küszöbök és Rendszer-parametrizálás</h2>
                    <div style="display:flex; gap:8px; flex-wrap:wrap;">
                        <button type="button" class="btn btn-secondary" onclick="HvacParamsModule.recalibrate()" data-i18n="hvac_params.btn_recalc">🧮 Újrakalkulálás most</button>
                        <button type="button" class="btn" onclick="HvacParamsModule.save()" data-i18n="hvac_params.btn_save">💾 Beállítások mentése</button>
                    </div>
                </div>
                <p style="font-size:0.85rem; color:var(--muted); margin-top:0; margin-bottom:14px;" data-i18n-html="hvac_params.desc_html">
                    A küszöbértékek megadhatók fix számként, vagy ráköthetők egy Home Assistant <code>climate.*</code> termosztátra (pl. <code>generic_thermostat</code>), amelynek élő célhőmérsékletét és kapcsolási állapotát a motor automatikusan átveszi.
                </p>

                <div id="hp-active-math-status" style="background:rgba(14,165,233,0.10); border:1px solid rgba(14,165,233,0.35); border-radius:8px; padding:12px 14px; font-size:0.85rem; margin-bottom:16px;" data-i18n="hvac_params.status_loading">
                    ⏳ Kalkulált rendszerértékek betöltése...
                </div>

                <!-- 1. PUFFER SZIVATTYÚ INDÍTÁS (HIBRID) -->
                <h3 style="font-size:0.95rem; margin:0 0 10px 0; color:var(--accent, #38bdf8);" data-i18n="hvac_params.sec_pump">🛢️ Puffer Szivattyú Indítás és Üzemi Tartomány</h3>
                <div class="grid-3" style="margin-bottom:8px;">
                    <div class="field">
                        <label data-i18n="hvac_params.pump_src">Puffer szivattyú küszöb forrása</label>
                        <select id="hp-pump-mode" onchange="HvacParamsModule.syncHybridControls()">
                            <option value="static" data-i18n="hvac_params.mode_static_c">✏️ Statikus hőmérséklet (°C)</option>
                            <option value="thermostat" data-i18n="hvac_params.mode_thermostat">🎛️ HA Termosztát (climate.*)</option>
                        </select>
                    </div>
                    <div class="field" id="hp-pump-entity-wrap" style="display:none;">
                        <label data-i18n="hvac_params.pump_entity">Puffer indító termosztát entitás</label>
                        <select id="hp-pump-entity"></select>
                    </div>
                    <div class="field">
                        <label id="hp-pump-temp-label" data-i18n="hvac_params.pump_temp_static">Puffer szivattyú bekapcsolás (°C)</label>
                        <input type="number" step="0.1" id="hp-buffer-pump-start" placeholder="34.0">
                    </div>
                    <div class="field">
                        <label data-i18n="hvac_params.buf_max_temp">Puffer max. üzemi hőmérséklet / 100% (°C)</label>
                        <input type="number" step="0.5" id="hp-buffer-max-temp" placeholder="80.0">
                    </div>
                </div>
                <div id="hp-pump-live-hint" style="display:none; font-size:0.82rem; padding:7px 10px; border-radius:6px; background:rgba(34,197,94,0.10); border:1px solid rgba(34,197,94,0.30); margin-bottom:16px;"></div>

                <!-- 2. HASZNOS VISSZATÉRŐ / HŐLEADÓ ENGEDÉLYEZÉS (HIBRID) -->
                <h3 style="font-size:0.95rem; margin:14px 0 10px 0; color:var(--accent, #38bdf8);" data-i18n="hvac_params.sec_return">🌡️ Hasznos Visszatérő / Hőleadó (Fancoil) Retesz</h3>
                <div class="grid-3" style="margin-bottom:8px;">
                    <div class="field">
                        <label data-i18n="hvac_params.return_src">Visszatérő retesz forrása</label>
                        <select id="hp-return-mode" onchange="HvacParamsModule.syncHybridControls()">
                            <option value="static" data-i18n="hvac_params.mode_static_c">✏️ Statikus hőmérséklet (°C)</option>
                            <option value="thermostat" data-i18n="hvac_params.mode_thermostat">🎛️ HA Termosztát (climate.*)</option>
                        </select>
                    </div>
                    <div class="field" id="hp-return-entity-wrap" style="display:none;">
                        <label data-i18n="hvac_params.return_entity">Visszatérő / hőleadó retesz termosztát</label>
                        <select id="hp-return-entity"></select>
                    </div>
                    <div class="field">
                        <label id="hp-return-temp-label" data-i18n="hvac_params.return_temp_static">Hasznos visszatérő / hőleadó indítás (°C)</label>
                        <input type="number" step="0.1" id="hp-min-usable-return" placeholder="29.0">
                    </div>
                </div>
                <div id="hp-return-live-hint" style="display:none; font-size:0.82rem; padding:7px 10px; border-radius:6px; background:rgba(34,197,94,0.10); border:1px solid rgba(34,197,94,0.30); margin-bottom:16px;"></div>

                <!-- 3. KAZÁN–PUFFER TÖLTÉS ÉS PRIMER KÖR (HIBRID) -->
                <h3 style="font-size:0.95rem; margin:14px 0 10px 0; color:var(--accent, #38bdf8);" data-i18n="hvac_params.sec_boiler">🪵 Kazán–Puffer Töltés és Primer Kör</h3>
                <div class="grid-3" style="margin-bottom:8px;">
                    <div class="field">
                        <label data-i18n="hvac_params.boiler_src">Kazán töltési vezérlés forrása</label>
                        <select id="hp-boiler-mode" onchange="HvacParamsModule.syncHybridControls()">
                            <option value="static" data-i18n="hvac_params.mode_static_dt">✏️ Statikus ΔT küszöb (K)</option>
                            <option value="thermostat" data-i18n="hvac_params.mode_thermostat">🎛️ HA Termosztát (climate.*)</option>
                        </select>
                    </div>
                    <div class="field" id="hp-boiler-entity-wrap" style="display:none;">
                        <label data-i18n="hvac_params.boiler_entity">Kazán / primer töltés termosztát</label>
                        <select id="hp-boiler-entity"></select>
                    </div>
                    <div class="field">
                        <label id="hp-boiler-dt-label" data-i18n="hvac_params.boiler_dt_static">Min. töltési ΔT kazán–puffer között (K)</label>
                        <input type="number" step="0.1" id="hp-min-dt" placeholder="3.0">
                    </div>
                    <div class="field">
                        <label data-i18n="hvac_params.primary_flow">Primer (kazán–puffer) térfogatáram (L/perc, opcionális)</label>
                        <input type="number" step="0.1" id="hp-primary-flow" placeholder="12.0">
                    </div>
                    <div class="field">
                        <label data-i18n="hvac_params.boiler_kw">Fő hőtermelő névleges teljesítmény (kW)</label>
                        <input type="number" step="0.5" id="hp-boiler-kw" placeholder="12.0">
                    </div>
                </div>
                <div id="hp-boiler-live-hint" style="display:none; font-size:0.82rem; padding:7px 10px; border-radius:6px; background:rgba(34,197,94,0.10); border:1px solid rgba(34,197,94,0.30); margin-bottom:16px;"></div>

                <!-- 4. FŰTŐKÖRI TÉRFOGATÁRAM -->
                <div id="hp-flow-section" style="margin-top:14px; padding-top:14px; border-top:1px solid var(--border);">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <h3 id="hp-flow-section-title" style="font-size:0.95rem; margin:0; color:var(--accent, #38bdf8);" data-i18n="hvac_params.sec_flow">💧 Fűtőköri Térfogatáram és Körök</h3>
                        <span id="hp-flow-source-badge" class="badge" data-i18n="hvac_params.flow_badge_manual_init">Kézi megadás</span>
                    </div>
                    <div id="hp-manifold-banner" style="display:none; background:rgba(34,197,94,0.12); border:1px solid rgba(34,197,94,0.35); border-radius:8px; padding:10px 12px; font-size:0.84rem; margin-bottom:12px;"></div>
                    <div class="grid-3">
                        <div class="field">
                            <label id="hp-circuit-flow-label" data-i18n="hvac_params.circuit_flow">Fűtőköri térfogatáram / kör (L/perc)</label>
                            <input type="number" step="0.1" id="hp-circuit-flow" placeholder="6.0">
                        </div>
                        <div class="field">
                            <label id="hp-circuits-count-label" data-i18n="hvac_params.circuits_count">Aktív párhuzamos fűtőkörök száma (db)</label>
                            <input type="number" step="1" min="1" id="hp-circuits-count" placeholder="1">
                        </div>
                        <div class="field">
                            <label data-i18n="hvac_params.total_active_flow">Eredő aktív fűtőköri térfogatáram (L/perc)</label>
                            <input type="text" id="hp-total-active-flow" disabled style="opacity:0.65; cursor:not-allowed; font-weight:600;">
                        </div>
                    </div>
                </div>
            </div>
        `;
    }

    function injectCard() {
        const mepContainer = document.getElementById("cat-mep");
        if (!mepContainer) return false;
        if (document.getElementById("hvac-math-params-card")) return true;

        const children = Array.from(mepContainer.children);
        const tabBar = children.find(el => el.querySelectorAll("button").length >= 2);

        if (tabBar) {
            const existingBtns = Array.from(tabBar.querySelectorAll("button"));
            const templateBtn = existingBtns[0];

            const newBtn = document.createElement("button");
            newBtn.type = "button";
            newBtn.id = "mep-subbtn-thresholds";
            newBtn.className = templateBtn ? templateBtn.className.replace(/\bactive\b/g, "").trim() : "sub-tab";
            newBtn.setAttribute("data-i18n", "hvac_params.tab_btn");
            newBtn.textContent = tr("hvac_params.tab_btn", null, "🧮 Üzemi küszöbök & Parametrizálás");
            tabBar.appendChild(newBtn);

            const subPanel = document.createElement("div");
            subPanel.id = "mep-sub-thresholds";
            subPanel.style.display = "none";
            subPanel.innerHTML = buildCardHtml();
            mepContainer.appendChild(subPanel);
            if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(subPanel);

            existingBtns.forEach(btn => {
                btn.addEventListener("click", () => {
                    subPanel.style.display = "none";
                    newBtn.classList.remove("active");
                });
            });

            newBtn.addEventListener("click", () => {
                Array.from(tabBar.querySelectorAll("button")).forEach(b => b.classList.remove("active"));
                newBtn.classList.add("active");

                Array.from(mepContainer.children).forEach(child => {
                    if (child !== tabBar && child.tagName === "DIV") {
                        child.style.display = (child === subPanel) ? "block" : "none";
                    }
                });
                load();
            });
        } else {
            mepContainer.insertAdjacentHTML("beforeend", buildCardHtml());
            const cardEl = document.getElementById("hvac-math-params-card");
            if (cardEl && window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(cardEl);
        }

        return true;
    }

    function populateClimateSelect(selectId, candidates, selectedEntityId) {
        const sel = document.getElementById(selectId);
        if (!sel) return;

        const list = Array.isArray(candidates) ? [...candidates] : [];
        const cleanSel = String(selectedEntityId || "").trim();
        if (cleanSel && !list.some(c => c.entity_id === cleanSel)) {
            list.unshift({ entity_id: cleanSel, label: tr("hvac_params.saved_suffix", { eid: cleanSel }, `${cleanSel} (Mentett)`) });
        }

        let html = `<option value="">${esc(tr("hvac_params.select_thermostat", null, "— Válassz HA termosztátot —"))}</option>`;
        list.forEach(c => {
            const isSel = c.entity_id === cleanSel ? " selected" : "";
            html += `<option value="${esc(c.entity_id)}"${isSel}>${esc(c.label)}</option>`;
        });
        sel.innerHTML = html;
    }

    function setInputLocked(inputEl, locked) {
        if (!inputEl) return;
        inputEl.disabled = locked;
        inputEl.style.opacity = locked ? "0.5" : "1";
        inputEl.style.cursor = locked ? "not-allowed" : "";
    }

    function renderThermostatHint(hintId, mode, resolvedObj, unitStr) {
        const hintEl = document.getElementById(hintId);
        if (!hintEl) return;

        if (mode !== "thermostat") {
            hintEl.style.display = "none";
            return;
        }

        hintEl.style.display = "block";
        if (resolvedObj && resolvedObj.mode === "thermostat" && resolvedObj.entity_id) {
            const curPart = (resolvedObj.current_temp !== null && resolvedObj.current_temp !== undefined)
                ? tr("hvac_params.hint_cur_html", { val: resolvedObj.current_temp, unit: unitStr }, ` • Mért érték: <strong>${resolvedObj.current_temp} ${unitStr}</strong>`)
                : "";
            const actBadge = resolvedObj.is_active
                ? tr("hvac_params.hint_active", null, "🟢 Aktív (heating/on)")
                : tr("hvac_params.hint_idle", { state: esc(resolvedObj.hvac_action || resolvedObj.state) }, `⚪ Készenlét (${esc(resolvedObj.hvac_action || resolvedObj.state)})`);
            const onlineIcon = resolvedObj.online ? "🔒" : tr("hvac_params.hint_offline", null, "⚠️ Offline —");
            hintEl.innerHTML = tr(
                "hvac_params.hint_live_html",
                { icon: onlineIcon, name: esc(resolvedObj.friendly_name || resolvedObj.entity_id), val: resolvedObj.effective_value, unit: unitStr, cur: curPart, act: actBadge },
                `${onlineIcon} <strong>HA Termosztát vezérlés (${esc(resolvedObj.friendly_name || resolvedObj.entity_id)}):</strong> Célküszöb: <strong>${resolvedObj.effective_value} ${unitStr}</strong>${curPart} • Állapot: <strong>${actBadge}</strong>`
            );
        } else {
            hintEl.innerHTML = tr("hvac_params.hint_select_html", null, "ℹ️ Válassz ki egy <code>climate.*</code> termosztát entitást és mentsd el.");
        }
    }

    function syncHybridControls() {
        const resolved = (cachedState && cachedState.resolved_thresholds) || {};

        const pumpMode = document.getElementById("hp-pump-mode")?.value || "static";
        const pumpWrap = document.getElementById("hp-pump-entity-wrap");
        const pumpInp = document.getElementById("hp-buffer-pump-start");
        const pumpLbl = document.getElementById("hp-pump-temp-label");
        if (pumpWrap) pumpWrap.style.display = pumpMode === "thermostat" ? "block" : "none";
        setInputLocked(pumpInp, pumpMode === "thermostat");
        if (pumpLbl) {
            pumpLbl.textContent = pumpMode === "thermostat"
                ? tr("hvac_params.pump_temp_fallback", null, "Tartalék küszöb offline esetre (°C)")
                : tr("hvac_params.pump_temp_static", null, "Puffer szivattyú bekapcsolás (°C)");
        }
        renderThermostatHint("hp-pump-live-hint", pumpMode, resolved.pump_start, "°C");

        const retMode = document.getElementById("hp-return-mode")?.value || "static";
        const retWrap = document.getElementById("hp-return-entity-wrap");
        const retInp = document.getElementById("hp-min-usable-return");
        const retLbl = document.getElementById("hp-return-temp-label");
        if (retWrap) retWrap.style.display = retMode === "thermostat" ? "block" : "none";
        setInputLocked(retInp, retMode === "thermostat");
        if (retLbl) {
            retLbl.textContent = retMode === "thermostat"
                ? tr("hvac_params.return_temp_fallback", null, "Tartalék visszatérő küszöb (°C)")
                : tr("hvac_params.return_temp_static", null, "Hasznos visszatérő / hőleadó indítás (°C)");
        }
        renderThermostatHint("hp-return-live-hint", retMode, resolved.min_usable_return, "°C");

        const boilMode = document.getElementById("hp-boiler-mode")?.value || "static";
        const boilWrap = document.getElementById("hp-boiler-entity-wrap");
        const boilInp = document.getElementById("hp-min-dt");
        const boilLbl = document.getElementById("hp-boiler-dt-label");
        if (boilWrap) boilWrap.style.display = boilMode === "thermostat" ? "block" : "none";
        setInputLocked(boilInp, boilMode === "thermostat");
        if (boilLbl) {
            boilLbl.textContent = boilMode === "thermostat"
                ? tr("hvac_params.boiler_dt_fallback", null, "Tartalék töltési küszöb (K/°C)")
                : tr("hvac_params.boiler_dt_static", null, "Min. töltési ΔT kazán–puffer között (K)");
        }
        renderThermostatHint("hp-boiler-live-hint", boilMode, resolved.boiler_charge, "°C");
    }

    function updateTotalFlowPreview() {
        const flowInp = document.getElementById("hp-circuit-flow");
        const countInp = document.getElementById("hp-circuits-count");
        const totInp = document.getElementById("hp-total-active-flow");
        if (!flowInp || !countInp || !totInp) return;

        const f = parseFloat(String(flowInp.value).replace(",", ".")) || 0;
        const c = parseInt(countInp.value, 10) || 1;
        totInp.value = `${(f * c).toFixed(2)}${tr("dash.ht.unit.lpm", null, " L/perc")}`;
    }

    function applyStateToForm(thresholds, calibrated, climateEntities, resolvedThresholds) {
        const flowInp = document.getElementById("hp-circuit-flow");
        const countInp = document.getElementById("hp-circuits-count");
        const totInp = document.getElementById("hp-total-active-flow");
        const bannerEl = document.getElementById("hp-manifold-banner");
        const sourceBadge = document.getElementById("hp-flow-source-badge");
        const statusBox = document.getElementById("hp-active-math-status");

        document.getElementById("hp-buffer-pump-start").value = thresholds.buffer_pump_start_temp ?? 34.0;
        document.getElementById("hp-min-usable-return").value = thresholds.min_usable_return_temp ?? 29.0;
        document.getElementById("hp-buffer-max-temp").value = thresholds.buffer_max_temp ?? 80.0;
        document.getElementById("hp-min-dt").value = thresholds.min_useful_dt_k ?? 3.0;
        document.getElementById("hp-primary-flow").value = thresholds.primary_flow_lpm ?? 12.0;
        document.getElementById("hp-boiler-kw").value = thresholds.boiler_nominal_kw ?? 12.0;

        document.getElementById("hp-pump-mode").value = thresholds.pump_threshold_mode || "static";
        document.getElementById("hp-return-mode").value = thresholds.return_threshold_mode || "static";
        document.getElementById("hp-boiler-mode").value = thresholds.boiler_threshold_mode || "static";

        populateClimateSelect("hp-pump-entity", climateEntities, thresholds.pump_threshold_entity_id);
        populateClimateSelect("hp-return-entity", climateEntities, thresholds.return_threshold_entity_id);
        populateClimateSelect("hp-boiler-entity", climateEntities, thresholds.boiler_threshold_entity_id);

        syncHybridControls();

        hasManifold = Boolean(calibrated && calibrated.has_manifold_flow);

        let activeTotalFlow = 0;
        let activeCircuits = 1;
        let perLoopAvg = 0;

        if (hasManifold) {
            activeCircuits = Number(calibrated.manifold_circuits_count) || 1;
            activeTotalFlow = Number(calibrated.manifold_total_flow_lpm) || 0;
            perLoopAvg = Number((activeTotalFlow / Math.max(1, activeCircuits)).toFixed(2));

            flowInp.value = perLoopAvg;
            countInp.value = activeCircuits;
            totInp.value = tr("hvac_params.manifold_from", { flow: activeTotalFlow.toFixed(2) }, `${activeTotalFlow.toFixed(2)} L/perc (Osztó-gyűjtőből)`);

            setInputLocked(flowInp, true);
            setInputLocked(countInp, true);

            sourceBadge.textContent = tr("hvac_params.flow_badge_manifold", null, "🔒 Osztó-gyűjtőből zárolva");
            sourceBadge.className = "badge badge-central";

            const loops = Array.isArray(calibrated.manifold_loops) ? calibrated.manifold_loops : [];
            const loopsDetail = loops.length > 0
                ? ` (${loops.map((v, idx) => tr("hvac_params.loop_item", { idx: idx + 1, v }, `${idx + 1}. kör: ${v} L/perc`)).join(", ")})`
                : "";

            bannerEl.style.display = "block";
            bannerEl.innerHTML = tr(
                "hvac_params.manifold_banner_html",
                { cnt: activeCircuits, flow: activeTotalFlow.toFixed(2), detail: esc(loopsDetail) },
                `🔒 <strong>Osztó-gyűjtő aktív a rendszerben:</strong> <strong>${activeCircuits} fűtőkör</strong>, összesített térfogatáram: <strong>${activeTotalFlow.toFixed(2)} L/perc</strong>${esc(loopsDetail)}.`
            );
        } else {
            perLoopAvg = Number(thresholds.heating_circuit_flow_lpm) || 6.0;
            activeCircuits = Number(thresholds.active_circuits_count) || 1;
            activeTotalFlow = Number((perLoopAvg * activeCircuits).toFixed(2));

            flowInp.value = perLoopAvg;
            countInp.value = activeCircuits;
            totInp.value = `${activeTotalFlow.toFixed(2)}${tr("dash.ht.unit.lpm", null, " L/perc")}`;

            setInputLocked(flowInp, false);
            setInputLocked(countInp, false);

            flowInp.oninput = updateTotalFlowPreview;
            countInp.oninput = updateTotalFlowPreview;

            sourceBadge.textContent = tr("hvac_params.flow_badge_manual", null, "✏️ Kézi bevitel aktív");
            sourceBadge.className = "badge";
            bannerEl.style.display = "none";
        }

        if (statusBox && calibrated) {
            const hTot = calibrated.h_total_wk ?? 0;
            const hEnv = calibrated.h_envelope_wk ?? 0;
            const hWin = calibrated.h_windows_wk ?? 0;
            const hVent = calibrated.h_ventilation_wk ?? 0;
            const tau = calibrated.building_time_constant_h ?? 0;
            const bufVol = calibrated.buffer_volume_l ?? 0;
            const cpVal = calibrated.specific_heat_kj_kgk ?? 4.186;
            const flowSourceTxt = hasManifold
                ? tr("hvac_params.status_src_manifold", null, "Osztó-gyűjtő komponensből")
                : tr("hvac_params.status_src_manual", null, "Kézi beállításból");

            const modeThermo = tr("hvac_params.status_mode_thermo", null, "HA termosztát");
            const modeStatic = tr("hvac_params.status_mode_static", null, "statikus");

            const resPump = (resolvedThresholds && resolvedThresholds.pump_start) || {};
            const resRet = (resolvedThresholds && resolvedThresholds.min_usable_return) || {};
            const effPumpStr = resPump.effective_value !== undefined
                ? `${resPump.effective_value} °C (${resPump.mode === "thermostat" ? modeThermo : modeStatic})`
                : `${thresholds.buffer_pump_start_temp ?? 34} °C`;
            const effRetStr = resRet.effective_value !== undefined
                ? `${resRet.effective_value} °C (${resRet.mode === "thermostat" ? modeThermo : modeStatic})`
                : `${thresholds.min_usable_return_temp ?? 29} °C`;
            const updStr = calibrated.updated_at
                ? tr("hvac_params.status_updated", { ts: esc(calibrated.updated_at) }, `(frissítve: ${esc(calibrated.updated_at)})`)
                : "";

            statusBox.innerHTML = tr(
                "hvac_params.status_box_html",
                {
                    updated: updStr,
                    hTot,
                    hEnv,
                    hWin,
                    hVent,
                    flow: activeTotalFlow.toFixed(2),
                    circuits: activeCircuits,
                    flowSrc: esc(flowSourceTxt),
                    bufVol,
                    tau,
                    pump: esc(effPumpStr),
                    ret: esc(effRetStr),
                    cp: cpVal
                },
                `<strong>${hTot} W/K</strong> • ${activeTotalFlow.toFixed(2)} L/perc`
            );
        }
    }

    function annotateBuildingAndRooms() {
        if (!cachedState || isAnnotating) return;
        const buildingRoot = document.getElementById("cat-building");
        if (!buildingRoot) return;

        isAnnotating = true;
        if (buildingObserver) {
            buildingObserver.disconnect();
        }

        try {
            const cal = cachedState.calibrated || {};
            const roomsList = cachedState.rooms || [];
            const openingsList = cachedState.openings || [];

            const roomsByName = Object.fromEntries(
                roomsList.map(r => [String(r.room_name || "").trim().toLowerCase(), r])
            );

            const firstCard = buildingRoot.querySelector(".card");
            if (firstCard && (cal.h_total_wk || 0) > 0) {
                let bBadge = document.getElementById("building-total-wk-badge");
                if (!bBadge) {
                    bBadge = document.createElement("div");
                    bBadge.id = "building-total-wk-badge";
                    bBadge.style.cssText = "margin-top:12px; padding:10px 12px; border-radius:8px; background:rgba(14,165,233,0.10); border:1px solid rgba(14,165,233,0.35); font-size:0.85rem;";
                    firstCard.appendChild(bBadge);
                }
                const newHtml = tr(
                    "hvac_params.building_badge_html",
                    { hTot: cal.h_total_wk, hEnv: cal.h_envelope_wk, hWin: cal.h_windows_wk, hVent: cal.h_ventilation_wk },
                    `🏠 <strong>Teljes ház eredő hőveszteségi tényezője: ${cal.h_total_wk} W/K</strong>`
                );
                if (bBadge.innerHTML !== newHtml) {
                    bBadge.innerHTML = newHtml;
                }
            }

            // Nyelvfüggetlen .room-box alapú annotáció (magyarul és angolul is biztosan működik)
            const roomBoxes = Array.from(buildingRoot.querySelectorAll(".room-box"));
            roomBoxes.forEach(roomBox => {
                const subtitleEl = roomBox.querySelector(".room-stats");
                const h3 = roomBox.querySelector(".room-header h3");
                if (!subtitleEl || !h3) return;

                const h3Clone = h3.cloneNode(true);
                h3Clone.querySelectorAll(".badge").forEach(b => b.remove());
                const roomKey = (h3Clone.textContent || "").trim().toLowerCase();
                const rData = roomsByName[roomKey] || null;
                if (!rData) return;

                let wkSpan = subtitleEl.querySelector(".room-wk-annot");
                if (!wkSpan) {
                    wkSpan = document.createElement("span");
                    wkSpan.className = "room-wk-annot";
                    wkSpan.style.cssText = "color: var(--accent, #38bdf8); font-weight: 600;";
                    subtitleEl.appendChild(wkSpan);
                }
                const nextTxt = tr(
                    "hvac_params.room_annot",
                    { tot: rData.h_total_wk, win: rData.h_windows_wk },
                    ` | Hőveszteség: ${rData.h_total_wk} W/K (nyílászárók: ${rData.h_windows_wk} W/K)`
                );
                if (wkSpan.textContent !== nextTxt) {
                    wkSpan.textContent = nextTxt;
                }

                const roomOpenings = openingsList.filter(o => Number(o.room_id) === Number(rData.room_id));
                if (roomOpenings.length === 0) return;

                const itemLabels = Array.from(roomBox.querySelectorAll(".list-item > div:first-child")).filter(
                    el => !el.querySelector(".win-wk-tag") && el.textContent.includes("m²")
                );

                roomOpenings.forEach(op => {
                    const winName = String(op.name || "").trim();
                    if (!winName) return;

                    const targetEl = itemLabels.find(el =>
                        el.textContent.includes(winName) &&
                        !el.querySelector(".win-wk-tag")
                    );
                    if (targetEl) {
                        const tag = document.createElement("span");
                        tag.className = "win-wk-tag";
                        tag.style.cssText = "color: var(--accent, #38bdf8); font-weight: 600; margin-left: 6px;";
                        tag.textContent = `• U≈${op.u_w_wm2k} W/m²K (${op.h_wk} W/K)`;
                        targetEl.appendChild(tag);
                    }
                });
            });
        } finally {
            isAnnotating = false;
            const buildingNode = document.getElementById("cat-building");
            if (buildingObserver && buildingNode) {
                buildingObserver.observe(buildingNode, { childList: true, subtree: true });
            }
        }
    }

    function startBuildingObserver() {
        if (buildingObserver) return;
        const buildingNode = document.getElementById("cat-building");
        if (!buildingNode) return;

        buildingObserver = new MutationObserver(() => {
            annotateBuildingAndRooms();
            if (Date.now() - lastFetchTs > 1500) {
                clearTimeout(refreshTimer);
                refreshTimer = setTimeout(() => {
                    load(true);
                }, 500);
            }
        });
        buildingObserver.observe(buildingNode, { childList: true, subtree: true });
    }

    async function load(silent = false) {
        if (!silent) {
            injectCard();
        }

        lastFetchTs = Date.now();
        const res = await fetch("/api/settings/hvac-math-params");
        if (!res.ok) return;
        const data = await res.json();
        cachedState = data;

        if (document.getElementById("hvac-math-params-card")) {
            applyStateToForm(
                data.thresholds || {},
                data.calibrated || {},
                data.climate_entities || [],
                data.resolved_thresholds || {}
            );
        }
        annotateBuildingAndRooms();
    }

    async function recalibrate() {
        const statusBox = document.getElementById("hp-active-math-status");
        if (statusBox) {
            statusBox.textContent = tr("hvac_params.recalc_running", null, "⏳ Újrakalkulálás folyamatban...");
        }

        const res = await fetch("/api/settings/hvac-math-params/recalibrate", { method: "POST" });
        if (!res.ok) {
            if (statusBox) statusBox.textContent = tr("hvac_params.recalc_err", null, "❌ Hiba a parametrizáló motor futtatásakor.");
            return;
        }
        await load();

        if (typeof showToast === "function") {
            showToast(tr("hvac_params.recalc_ok", null, "✅ Rendszer-parametrizálás frissítve!"));
        }
    }

    async function save() {
        const numVal = (id, def) => {
            const raw = document.getElementById(id)?.value;
            const parsed = parseFloat(String(raw ?? "").replace(",", "."));
            return Number.isFinite(parsed) ? parsed : def;
        };

        const strVal = (id, def = "") => {
            const v = document.getElementById(id)?.value;
            return v !== undefined && v !== null ? String(v).trim() : def;
        };

        const payload = {
            buffer_pump_start_temp: numVal("hp-buffer-pump-start", 34.0),
            min_usable_return_temp: numVal("hp-min-usable-return", 29.0),
            buffer_max_temp: numVal("hp-buffer-max-temp", 80.0),
            min_useful_dt_k: numVal("hp-min-dt", 3.0),
            primary_flow_lpm: numVal("hp-primary-flow", 12.0),
            boiler_nominal_kw: numVal("hp-boiler-kw", 12.0),
            heating_circuit_flow_lpm: numVal("hp-circuit-flow", 6.0),
            active_circuits_count: Math.max(1, Math.round(numVal("hp-circuits-count", 1))),
            pump_threshold_mode: strVal("hp-pump-mode", "static"),
            pump_threshold_entity_id: strVal("hp-pump-entity", ""),
            return_threshold_mode: strVal("hp-return-mode", "static"),
            return_threshold_entity_id: strVal("hp-return-entity", ""),
            boiler_threshold_mode: strVal("hp-boiler-mode", "static"),
            boiler_threshold_entity_id: strVal("hp-boiler-entity", "")
        };

        const res = await fetch("/api/settings/hvac-math-params", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (res.ok) {
            await load();
            if (typeof showToast === "function") {
                showToast(tr("hvac_params.save_ok", null, "✅ Üzemi küszöbök és termosztát-kapcsolatok elmentve!"));
            }
        }
    }

    function init() {
        if (!initialized) {
            initialized = true;
            startBuildingObserver();
            window.addEventListener("ea-lang-changed", () => {
                const tabBtn = document.getElementById("mep-subbtn-thresholds");
                if (tabBtn) tabBtn.textContent = tr("hvac_params.tab_btn", null, "🧮 Üzemi küszöbök & Parametrizálás");
                const cardEl = document.getElementById("hvac-math-params-card");
                if (cardEl && window.I18n && typeof window.I18n.apply === "function") {
                    window.I18n.apply(cardEl);
                }
                if (cachedState && cardEl) {
                    applyStateToForm(
                        cachedState.thresholds || {},
                        cachedState.calibrated || {},
                        cachedState.climate_entities || [],
                        cachedState.resolved_thresholds || {}
                    );
                }
                annotateBuildingAndRooms();
            });
        }
        injectCard();
        load();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }

    return { init, load, save, recalibrate, annotateBuildingAndRooms, syncHybridControls };
})();
