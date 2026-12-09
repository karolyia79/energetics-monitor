window.DashboardRoomsTab = (() => {
    let currentFilter = "all";
    let lastPayload = null;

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

    function fmtNum(val, digits = 1, suffix = "") {
        if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
        return `${Number(val).toFixed(digits)}${suffix}`;
    }

    function translateState(st) {
        const s = String(st || "").toLowerCase();
        if (s === "heating" || s === "heat" || s === "on") return tr("dash.state.heating", null, "Fűt");
        if (s === "idle" || s === "standby") return tr("dash.state.idle", null, "Készenlét");
        if (s === "cooling" || s === "cool") return tr("dash.state.cooling", null, "Hűt");
        if (s === "off") return tr("dash.state.off", null, "Ki");
        if (s === "unlinked") return tr("dash.state.unlinked", null, "Nincs HA entitás");
        return st || "—";
    }

    function getHostContainer() {
        return (
            document.getElementById("dash-sub-rooms") ||
            document.getElementById("dash-tab-rooms") ||
            document.getElementById("tab-rooms") ||
            document.getElementById("dashboard-rooms-container")
        );
    }

    function ensureLayout() {
        const host = getHostContainer();
        if (!host) return null;
        if (host.dataset.roomsLayoutReady === "1") {
            if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(host);
            return host;
        }

        host.dataset.roomsLayoutReady = "1";
        host.innerHTML = `
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.rm.kpi.wk_title">🧱 Hőveszteségi Tényező & Szellőzés</div>
                    <div id="rm-kpi-wk-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— W/K</div>
                    <div id="rm-kpi-wk-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.rm.kpi.wk_sub_init">Fajlagos: — • U-értékek: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.rm.kpi.loss_title">❄️ Élő vs. Méretezési Hőigény (-15 °C)</div>
                    <div id="rm-kpi-loss-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— kW</div>
                    <div id="rm-kpi-loss-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.rm.kpi.loss_sub_init">Méretezési: — • Terület / Térfogat: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.rm.kpi.tau_title">🏛️ Hőtároló Tömeg & Időállandó (τ)</div>
                    <div id="rm-kpi-tau-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">—</div>
                    <div id="rm-kpi-tau-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.rm.kpi.tau_sub_init">Tömeg: — • Lehűlés: — • Szoláris: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.rm.kpi.cap_title">🔥 Beépített vs. Élő Fűtőkapacitás</div>
                    <div id="rm-kpi-cap-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— kW</div>
                    <div id="rm-kpi-cap-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.rm.kpi.cap_sub_init">Vízoldal: — • Helyi hőtermelő: —</div>
                </div>
            </div>

            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                    <h2 style="margin:0; border:none; padding:0;" data-i18n="dash.rm.matrix.title">📊 Épületburok Hőveszteség-megoszlás és Helyiség-mátrix</h2>
                    <span id="rm-envelope-legend" style="font-size:0.8rem; color:var(--muted);"></span>
                </div>
                <div id="rm-envelope-bar" style="height:12px; border-radius:6px; overflow:hidden; display:flex; background:rgba(148,163,184,0.18); margin-bottom:14px;"></div>
                <div style="overflow-x:auto;">
                    <table style="width:100%; border-collapse:collapse; font-size:0.84rem;">
                        <thead>
                            <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_room">Helyiség</th>
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_size">Méret</th>
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_temp">Mért / Cél</th>
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_wk">Hőveszteség (W/K)</th>
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_live">Élő veszteség</th>
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_design">Méretezési (-15 °C)</th>
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_cap">Beépített kapacitás</th>
                                <th style="padding:8px;" data-i18n="dash.rm.matrix.col_bal">Élő hőmérleg</th>
                            </tr>
                        </thead>
                        <tbody id="rm-matrix-tbody"></tbody>
                    </table>
                </div>
            </div>

            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-bottom:14px;">
                    <h2 style="margin:0; border:none; padding:0;" data-i18n="dash.rm.cards.title">🏠 Helyiségek Részletes Épületfizikai és Gépészeti Nézet</h2>
                    <div style="display:flex; gap:6px; flex-wrap:wrap;">
                        <button type="button" class="btn rm-filter-btn" data-filter="all" onclick="DashboardRoomsTab.setFilter('all')" data-i18n="dash.rm.filter.all">Összes</button>
                        <button type="button" class="btn btn-secondary rm-filter-btn" data-filter="heated" onclick="DashboardRoomsTab.setFilter('heated')" data-i18n="dash.rm.filter.heated">Fűtött</button>
                        <button type="button" class="btn btn-secondary rm-filter-btn" data-filter="ventilation" onclick="DashboardRoomsTab.setFilter('ventilation')" data-i18n="dash.rm.filter.vent">🪟 Nyitva / Szellőzés</button>
                        <button type="button" class="btn btn-secondary rm-filter-btn" data-filter="active" onclick="DashboardRoomsTab.setFilter('active')" data-i18n="dash.rm.filter.active">Aktív fűtés / Deficit</button>
                        <button type="button" class="btn btn-secondary rm-filter-btn" data-filter="unheated" onclick="DashboardRoomsTab.setFilter('unheated')" data-i18n="dash.rm.filter.unheated">Fűtetlen</button>
                    </div>
                </div>
                <div id="rm-cards-grid" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(335px, 1fr)); gap:14px;"></div>
            </div>
        `;
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(host);
        return host;
    }

    function setFilter(filterKey) {
        currentFilter = filterKey;
        document.querySelectorAll(".rm-filter-btn").forEach(btn => {
            if (btn.dataset.filter === currentFilter) {
                btn.classList.remove("btn-secondary");
            } else {
                btn.classList.add("btn-secondary");
            }
        });
        if (lastPayload) {
            renderRoomCards(lastPayload.rooms || []);
        }
    }

    function renderEnvelopeBar(b) {
        const bar = document.getElementById("rm-envelope-bar");
        const leg = document.getElementById("rm-envelope-legend");
        if (!bar || !leg) return;

        const hTot = Number(b.h_total_wk) || 0;
        if (hTot <= 0) {
            bar.innerHTML = "";
            leg.textContent = tr("dash.rm.matrix.no_cal", null, "Nincs kalibrált hőveszteségi adat.");
            return;
        }

        const env = Number(b.h_envelope_wk) || 0;
        const win = Number(b.h_windows_wk) || 0;
        const vent = Number(b.h_ventilation_wk) || 0;
        const ventExtra = Number(b.h_ventilation_extra_wk) || 0;

        const pEnv = Math.round((env / hTot) * 100);
        const pWin = Math.round((win / hTot) * 100);
        const pVent = Math.max(0, 100 - pEnv - pWin);

        bar.innerHTML = `
            <div style="width:${pEnv}%; background:#38bdf8;" title="${esc(tr("dash.rm.matrix.bar_env", { v: env, p: pEnv }, `Burok és lábazat: ${env} W/K (${pEnv}%)`))}"></div>
            <div style="width:${pWin}%; background:#f59e0b;" title="${esc(tr("dash.rm.matrix.bar_win", { v: win, p: pWin }, `Nyílászárók: ${win} W/K (${pWin}%)`))}"></div>
            <div style="width:${pVent}%; background:#22c55e;" title="${esc(tr("dash.rm.matrix.bar_vent", { v: vent, p: pVent }, `Szellőzés: ${vent} W/K (${pVent}%)`))}"></div>
        `;

        const extraBadge = ventExtra > 0
            ? tr("dash.rm.matrix.leg_extra_html", { extra: ventExtra }, ` <span style="color:#f97316; font-weight:600;">(+${ventExtra} W/K nyitott nyílászáró)</span>`)
            : "";

        leg.innerHTML = tr(
            "dash.rm.matrix.leg_html",
            { env, pEnv, win, pWin, vent, pVent, extra: extraBadge },
            `<span style="color:#38bdf8;">■</span> Burok/Lábazat: <strong>${env} W/K (${pEnv}%)</strong> • <span style="color:#f59e0b;">■</span> Nyílászárók: <strong>${win} W/K (${pWin}%)</strong> • <span style="color:#22c55e;">■</span> Szellőzés: <strong>${vent} W/K (${pVent}%)</strong>${extraBadge}`
        );
    }

    function renderMatrixTable(rooms) {
        const tbody = document.getElementById("rm-matrix-tbody");
        if (!tbody) return;

        if (!rooms || rooms.length === 0) {
            tbody.innerHTML = `<tr><td colspan="8" style="padding:12px; color:var(--muted);">${esc(tr("dash.rm.matrix.empty", null, "Még nincs felvett helyiség a Beállítások → Épület & Helyiségek fülön."))}</td></tr>`;
            return;
        }

        const unheatedLbl = esc(tr("dash.ov.unheated", null, "Fűtetlen"));

        tbody.innerHTML = rooms.map(r => {
            const hl = r.heat_loss || {};
            const cap = r.capacity || {};
            const measStr = r.measured_temp !== null && r.measured_temp !== undefined ? `${r.measured_temp} °C` : "—";
            const tgtStr = r.target_temp !== null && r.target_temp !== undefined ? ` / ${r.target_temp} °C` : "";

            const ventExtra = Number(hl.h_vent_extra_wk) || 0;
            const openTag = r.ventilation_active
                ? ` <span class="badge" style="background:rgba(249,115,22,0.2); border-color:rgba(249,115,22,0.5); color:#fb923c; font-size:0.7rem; margin-left:4px;">🪟 +${ventExtra} W/K</span>`
                : "";

            const covBadge = cap.design_coverage_pct !== null && cap.design_coverage_pct !== undefined
                ? ` <span class="badge ${cap.design_coverage_pct >= 100 ? "badge-central" : ""}" style="font-size:0.72rem;">${cap.design_coverage_pct}%</span>`
                : "";

            let balHtml = `<span style="color:var(--muted);">—</span>`;
            if (r.is_heated && cap.net_balance_w !== null && cap.net_balance_w !== undefined) {
                const isPos = cap.net_balance_w >= 0;
                const col = isPos ? "#22c55e" : "#f97316";
                balHtml = `<span style="color:${col}; font-weight:600;">${isPos ? "+" : ""}${Math.round(cap.net_balance_w)} W</span>`;
            }

            const wkColor = ventExtra > 0 ? "color:#fb923c;" : "";

            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.15);">
                    <td style="padding:8px; font-weight:600;">
                        ${esc(r.name)}
                        ${!r.is_heated ? `<span class="badge" style="font-size:0.7rem; margin-left:4px;">${unheatedLbl}</span>` : ""}
                        ${openTag}
                    </td>
                    <td style="padding:8px; color:var(--muted);">${r.area_m2} m² (${r.volume_m3} m³)</td>
                    <td style="padding:8px;"><strong>${measStr}</strong><span style="color:var(--muted);">${tgtStr}</span></td>
                    <td style="padding:8px;">
                        <strong style="${wkColor}">${fmtNum(hl.h_total_wk, 2, " W/K")}</strong>
                        <span style="color:var(--muted); font-size:0.78rem;">(${fmtNum(hl.specific_wk_m2, 2, " W/m²K")})</span>
                    </td>
                    <td style="padding:8px; ${wkColor}">${r.is_heated && hl.live_loss_w !== null ? `${Math.round(hl.live_loss_w)} W` : "—"}</td>
                    <td style="padding:8px; color:var(--muted);">${r.is_heated && hl.design_loss_w > 0 ? `${Math.round(hl.design_loss_w)} W` : "—"}</td>
                    <td style="padding:8px;">${cap.installed_total_kw > 0 ? `${fmtNum(cap.installed_total_kw, 2, " kW")}${covBadge}` : "—"}</td>
                    <td style="padding:8px;">${balHtml}</td>
                </tr>
            `;
        }).join("");
    }

    function renderRoomCards(rooms) {
        const grid = document.getElementById("rm-cards-grid");
        if (!grid) return;

        const filtered = (rooms || []).filter(r => {
            if (currentFilter === "heated") return r.is_heated;
            if (currentFilter === "unheated") return !r.is_heated;
            if (currentFilter === "ventilation") return Boolean(r.ventilation_active);
            if (currentFilter === "active") {
                const cap = r.capacity || {};
                const hasHeat = r.ac_heating_active || (cap.live_delivered_kw || 0) > 0.05;
                const hasDeficit = r.delta_t_target !== null && r.delta_t_target < -0.3;
                return hasHeat || hasDeficit;
            }
            return true;
        });

        if (filtered.length === 0) {
            grid.innerHTML = `<div style="color:var(--muted); font-size:0.86rem; padding:8px;">${esc(tr("dash.rm.cards.empty", null, "Nincs a szűrőnek megfelelő helyiség."))}</div>`;
            return;
        }

        grid.innerHTML = filtered.map(r => {
            const hl = r.heat_loss || {};
            const cap = r.capacity || {};
            const openings = r.openings || [];
            const sensors = r.openings_sensors || [];
            const emitters = r.emitters || [];
            const generators = r.generators || [];
            const ventExtra = Number(hl.h_vent_extra_wk) || 0;

            const badges = [];
            if (r.ventilation_active) {
                const openParts = [];
                if (r.open_windows_count > 0) openParts.push(tr("dash.rm.open_win_cnt", { n: r.open_windows_count }, `${r.open_windows_count} ablak`));
                if (r.open_doors_count > 0) openParts.push(tr("dash.rm.open_door_cnt", { n: r.open_doors_count }, `${r.open_doors_count} ajtó`));
                badges.push(
                    `<span class="badge" style="background:rgba(249,115,22,0.22); border-color:rgba(249,115,22,0.55); color:#fb923c;">${esc(tr("dash.rm.badge_open", { parts: openParts.join(", "), extra: ventExtra }, `🪟 Nyitva (${openParts.join(", ")}) +${ventExtra} W/K`))}</span>`
                );
            }
            if (!r.is_heated) {
                badges.push(`<span class="badge">${esc(tr("dash.rm.badge_unheated", null, "Fűtetlen tér"))}</span>`);
            } else {
                if (r.ac_heating_active) badges.push(`<span class="badge badge-central">${esc(tr("dash.ov.badge_ac_heating", null, "❄️ Klíma fűt"))}</span>`);
                const fcAct = emitters.some(e => e.mode === "active_fan" || e.status === "heating" || e.status === "on");
                if (fcAct) badges.push(`<span class="badge badge-central">${esc(tr("dash.rm.badge_fc_active", null, "🌡️ Fancoil aktív"))}</span>`);
                if (cap.live_electric_kw > 0) badges.push(`<span class="badge badge-central">${esc(tr("dash.rm.badge_elec", null, "⚡ Elektromos fűtés"))}</span>`);
            }

            const measStr = r.measured_temp !== null && r.measured_temp !== undefined ? `${r.measured_temp} °C` : "— °C";
            const tgtStr = r.target_temp !== null && r.target_temp !== undefined ? `${r.target_temp} °C` : "—";
            const dtOutStr = r.delta_t_outdoor !== null && r.delta_t_outdoor !== undefined ? `${r.delta_t_outdoor} K` : "—";

            const pOp = hl.pct_opaque || 0;
            const pWin = hl.pct_windows || 0;
            const pVent = hl.pct_vent || 0;

            const openingsHtml = openings.length > 0
                ? openings.map(op => `
                    <div style="display:flex; justify-content:space-between; gap:6px; font-size:0.78rem; padding:3px 0; color:var(--muted);">
                        <span>🪟 ${esc(op.name)} (${op.quantity}×, ${op.area_m2} m²)</span>
                        <span>U=${op.u_w_wm2k} • <strong>${op.h_wk} W/K</strong> • A<sub>sol</sub>=${op.solar_aperture_m2} m²</span>
                    </div>
                `).join("")
                : `<div style="font-size:0.78rem; color:var(--muted);">${esc(tr("dash.rm.card.no_openings", null, "Nincs nyílászáró rögzítve ehhez a helyiséghez."))}</div>`;

            const sensorsHtml = sensors.length > 0
                ? `<div style="margin-top:6px; padding-top:6px; border-top:1px dotted rgba(148,163,184,0.2);">` +
                  sensors.map(s => {
                      const icon = s.kind === "door" ? "🚪" : "🪟";
                      const stBadge = s.is_open
                          ? `<span class="badge" style="background:rgba(249,115,22,0.22); border-color:rgba(249,115,22,0.55); color:#fb923c; font-size:0.71rem;">${esc(tr("dash.rm.card.sensor_open", { w: s.extra_vent_wk }, `Nyitva (+${s.extra_vent_wk} W/K)`))}</span>`
                          : `<span class="badge" style="font-size:0.71rem;">${esc(tr("dash.rm.card.sensor_closed", null, "Zárva"))}</span>`;
                      return `
                          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; font-size:0.78rem; padding:3px 0;">
                              <span>${icon} ${esc(s.name)}</span>
                              ${stBadge}
                          </div>
                      `;
                  }).join("") +
                  `</div>`
                : "";

            const devicesHtml = [];
            emitters.forEach(em => {
                const isAct = em.mode === "active_fan" || em.status === "heating" || em.status === "on";
                const mLabel = em.mode === "active_fan"
                    ? tr("dash.ov.mode_active", { kw: em.current_kw }, `Aktív (${em.current_kw} kW)`)
                    : (em.mode === "passive_convection" ? tr("dash.ov.mode_passive", { kw: em.current_kw }, `Nyugalmi (${em.current_kw} kW)`) : translateState(em.status));
                const tPart = em.target_temp !== null && em.target_temp !== undefined ? `${tr("dash.target_prefix", { temp: em.target_temp }, `cél: ${em.target_temp} °C`)} • ` : "";
                devicesHtml.push(`
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; padding:3px 0; font-size:0.8rem;">
                        <span>🌡️ ${esc(em.name)} <span style="color:var(--muted);">(${em.nominal_active_kw} kW)</span></span>
                        <span class="badge ${isAct ? "badge-central" : ""}" style="font-size:0.72rem;">${esc(tPart)}${esc(mLabel)}</span>
                    </div>
                `);
            });
            generators.forEach(gen => {
                const tPart = gen.target_temp !== null && gen.target_temp !== undefined ? `${tr("dash.target_prefix", { temp: gen.target_temp }, `cél: ${gen.target_temp} °C`)} • ` : "";
                const icon = gen.kind === "electric" ? "⚡" : "❄️";
                devicesHtml.push(`
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; padding:3px 0; font-size:0.8rem;">
                        <span>${icon} ${esc(gen.name)} <span style="color:var(--muted);">(${gen.nominal_kw} kW)</span></span>
                        <span class="badge ${gen.is_heating ? "badge-central" : ""}" style="font-size:0.72rem;">${esc(tPart)}${esc(translateState(gen.state))}</span>
                    </div>
                `);
            });

            const cardBorder = r.ventilation_active ? "rgba(249,115,22,0.55)" : "var(--border)";
            const ventBoostLabel = ventExtra > 0 ? ` (+${ventExtra})` : "";

            return `
                <div style="background:rgba(15,23,42,0.45); border:1px solid ${cardBorder}; border-radius:10px; padding:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:8px;">
                        <div>
                            <div style="font-size:1.05rem; font-weight:700;">${esc(r.name)}</div>
                            <div style="font-size:0.78rem; color:var(--muted);">${r.area_m2} m² • ${r.volume_m3} m³ • ${esc(tr("dash.rm.card.spec", { val: fmtNum(hl.specific_wk_m2, 2, " W/m²K") }, `Fajlagos: ${fmtNum(hl.specific_wk_m2, 2, " W/m²K")}`))}</div>
                        </div>
                        <div style="display:flex; gap:4px; flex-wrap:wrap; justify-content:flex-end;">${badges.join("")}</div>
                    </div>

                    <div style="display:grid; grid-template-columns: repeat(3, 1fr); gap:8px; background:rgba(2,6,23,0.35); border-radius:8px; padding:8px 10px; margin-bottom:10px;">
                        <div>
                            <div style="font-size:0.72rem; color:var(--muted);">${esc(tr("dash.rm.card.lbl_temp", null, "Mért / Cél"))}</div>
                            <div style="font-size:0.95rem; font-weight:700;">${measStr} <span style="font-weight:400; color:var(--muted);">/ ${tgtStr}</span></div>
                        </div>
                        <div>
                            <div style="font-size:0.72rem; color:var(--muted);">${esc(tr("dash.rm.card.lbl_loss", null, "Élő / -15 °C veszteség"))}</div>
                            <div style="font-size:0.95rem; font-weight:700; ${ventExtra > 0 ? "color:#fb923c;" : ""}">${r.is_heated && hl.live_loss_w !== null ? Math.round(hl.live_loss_w) + " W" : "—"} <span style="font-weight:400; color:var(--muted);">/ ${Math.round(hl.design_loss_w || 0)} W</span></div>
                        </div>
                        <div>
                            <div style="font-size:0.72rem; color:var(--muted);">${tr("dash.rm.card.lbl_dt_sol_html", null, "ΔT kint / Szoláris A<sub>sol</sub>")}</div>
                            <div style="font-size:0.95rem; font-weight:700;">${dtOutStr} <span style="font-weight:400; color:var(--muted);">/ ${fmtNum(hl.solar_aperture_m2, 2, " m²")}</span></div>
                        </div>
                    </div>

                    ${r.is_heated ? `
                        <div style="margin-bottom:10px;">
                            <div style="display:flex; justify-content:space-between; font-size:0.76rem; color:var(--muted); margin-bottom:4px;">
                                <span>${esc(tr("dash.rm.card.lbl_hl", null, "Hőveszteség:"))} <strong style="color:var(--text);">${fmtNum(hl.h_total_wk, 2, " W/K")}</strong></span>
                                <span>${esc(tr("dash.rm.card.split", { pOp, pWin, pVent, boost: ventBoostLabel }, `Burok ${pOp}% • Ablak ${pWin}% • Szell. ${pVent}%${ventBoostLabel}`))}</span>
                            </div>
                            <div style="height:7px; border-radius:4px; overflow:hidden; display:flex; background:rgba(148,163,184,0.18);">
                                <div style="width:${pOp}%; background:#38bdf8;" title="${hl.h_opaque_wk} W/K"></div>
                                <div style="width:${pWin}%; background:#f59e0b;" title="${hl.h_windows_wk} W/K"></div>
                                <div style="width:${pVent}%; background:${ventExtra > 0 ? "#f97316" : "#22c55e"};" title="${hl.h_vent_wk} W/K"></div>
                            </div>
                        </div>
                    ` : ""}

                    <div style="border-top:1px dashed rgba(148,163,184,0.22); padding-top:8px; margin-bottom:8px;">
                        ${openingsHtml}
                        ${sensorsHtml}
                    </div>

                    <div style="border-top:1px dashed rgba(148,163,184,0.22); padding-top:8px;">
                        ${devicesHtml.length > 0 ? devicesHtml.join("") : `<div style="font-size:0.78rem; color:var(--muted);">${esc(tr("dash.rm.card.no_devices", null, "Nincs hőleadó vagy helyi fűtőkészülék hozzárendelve."))}</div>`}
                    </div>
                </div>
            `;
        }).join("");
    }

    async function refresh() {
        const host = ensureLayout();
        if (!host) return;

        const res = await fetch("/api/dashboard/rooms");
        if (!res.ok) return;
        const d = await res.json();
        lastPayload = d;

        if (window.DashboardShell && typeof window.DashboardShell.setStatusText === "function") {
            window.DashboardShell.setStatusText(
                d.ha_online
                    ? tr("dash.status.online", { count: d.monitored_count, ts: d.timestamp }, `🟢 HA Élő (${d.monitored_count} szenzor) • ${d.timestamp}`)
                    : tr("dash.status.offline", { ts: d.timestamp }, `🟠 HA Offline / Nincs élő adat • ${d.timestamp}`),
                d.ha_online
            );
        }

        const b = d.building || {};
        const openWin = Number(b.open_windows_count) || 0;
        const openDoor = Number(b.open_doors_count) || 0;
        const ventExtra = Number(b.h_ventilation_extra_wk) || 0;

        let openSuffix = "";
        if (openWin > 0 || openDoor > 0) {
            const parts = [];
            if (openWin > 0) parts.push(tr("dash.rm.open_win_cnt", { n: openWin }, `${openWin} ablak`));
            if (openDoor > 0) parts.push(tr("dash.rm.open_door_cnt", { n: openDoor }, `${openDoor} ajtó`));
            openSuffix = tr("dash.rm.kpi.open_suffix", { parts: parts.join(", "), extra: ventExtra }, ` • 🪟 Nyitva: ${parts.join(", ")} (+${ventExtra} W/K)`);
        }

        document.getElementById("rm-kpi-wk-main").textContent = `${fmtNum(b.h_total_wk, 2, " W/K")}`;
        document.getElementById("rm-kpi-wk-sub").textContent = tr(
            "dash.rm.kpi.wk_sub",
            { spec: fmtNum(b.specific_wk_m2, 2, " W/m²K"), uwall: b.u_wall_wm2k ?? "—", uroof: b.u_roof_wm2k ?? "—", open: openSuffix },
            `Fajlagos: ${fmtNum(b.specific_wk_m2, 2, " W/m²K")} • U fal: ${b.u_wall_wm2k ?? "—"} • födém: ${b.u_roof_wm2k ?? "—"}${openSuffix}`
        );

        const liveLossStr = b.live_loss_kw !== null && b.live_loss_kw !== undefined
            ? `${fmtNum(b.live_loss_kw, 2, " kW")} (${fmtNum(b.specific_live_wm2, 1, " W/m²")})`
            : tr("dash.rm.kpi.loss_design_prefix", { kw: fmtNum(b.design_loss_kw, 2, " kW") }, `Méretezési: ${fmtNum(b.design_loss_kw, 2, " kW")}`);
        document.getElementById("rm-kpi-loss-main").textContent = liveLossStr;
        document.getElementById("rm-kpi-loss-sub").textContent = tr(
            "dash.rm.kpi.loss_sub",
            { kw: fmtNum(b.design_loss_kw, 2, " kW"), area: b.heated_area_m2 || 0, vol: b.heated_volume_m3 || 0 },
            `-15 °C méretezési: ${fmtNum(b.design_loss_kw, 2, " kW")} • ${b.heated_area_m2 || 0} m² (${b.heated_volume_m3 || 0} m³)`
        );

        const tauUnit = tr("dash.rm.kpi.tau_unit", null, " óra");
        document.getElementById("rm-kpi-tau-main").textContent = `${fmtNum(b.building_time_constant_h, 1, tauUnit)}`;
        const coolStr = b.passive_cooling_k_per_h !== null && b.passive_cooling_k_per_h !== undefined
            ? `${b.passive_cooling_k_per_h} ${tr("dash.rm.kpi.cool_unit", null, "°C/óra")}`
            : "—";
        document.getElementById("rm-kpi-tau-sub").textContent = tr(
            "dash.rm.kpi.tau_sub",
            { mass: fmtNum(b.thermal_mass_kwh_k, 2, " kWh/K"), cool: coolStr, sol: fmtNum(b.total_solar_aperture_m2, 2, " m²") },
            `Tömeg: ${fmtNum(b.thermal_mass_kwh_k, 2, " kWh/K")} • Lehűlés: ${coolStr} • Szoláris: ${fmtNum(b.total_solar_aperture_m2, 2, " m²")}`
        );

        document.getElementById("rm-kpi-cap-main").textContent = `${fmtNum(b.installed_total_kw, 2, " kW")}`;
        document.getElementById("rm-kpi-cap-sub").textContent = tr(
            "dash.rm.kpi.cap_sub",
            { water: fmtNum(b.installed_water_active_kw, 2, " kW"), local: fmtNum(b.installed_local_gen_kw, 2, " kW"), live: fmtNum(b.live_heat_delivered_kw, 2, " kW") },
            `Vízoldal: ${fmtNum(b.installed_water_active_kw, 2, " kW")} • Helyi: ${fmtNum(b.installed_local_gen_kw, 2, " kW")} • Élő leadás: ${fmtNum(b.live_heat_delivered_kw, 2, " kW")}`
        );

        renderEnvelopeBar(b);
        renderMatrixTable(d.rooms || []);
        renderRoomCards(d.rooms || []);
    }

    return { refresh, setFilter };
})();
