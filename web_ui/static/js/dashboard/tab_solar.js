window.DashboardSolarTab = (() => {
    let selectedHours = 24;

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

    function fmtPower(watts) {
        if (watts === null || watts === undefined || Number.isNaN(Number(watts))) return "—";
        const w = Number(watts);
        if (Math.abs(w) >= 1000) {
            return `${(w / 1000).toFixed(2)} kW`;
        }
        return `${Math.round(w)} W`;
    }

    function getHostContainer() {
        return (
            document.getElementById("dash-sub-solar") ||
            document.getElementById("dash-tab-solar") ||
            document.getElementById("tab-solar") ||
            document.getElementById("dashboard-solar-container")
        );
    }

    function ensureLayout() {
        const host = getHostContainer();
        if (!host) return null;
        if (host.dataset.solarLayoutReady === "1") {
            if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(host);
            return host;
        }

        host.dataset.solarLayoutReady = "1";
        host.innerHTML = `
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(235px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.sl.kpi.pv_title">☀️ Napelem Termelés & Solcast</div>
                    <div id="sl-kpi-pv-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— W</div>
                    <div id="sl-kpi-pv-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.sl.kpi.pv_sub_init">Kihasználtság: — • Solcast: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.sl.kpi.bat_title">🔋 Akkumulátor & Energiatartalék</div>
                    <div id="sl-kpi-bat-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— %</div>
                    <div id="sl-kpi-bat-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.sl.kpi.bat_sub_init">Hasznos: — • Akku + Puffer: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.sl.kpi.house_title">🏠 Ház Fogyasztás & Önellátás</div>
                    <div id="sl-kpi-house-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— W</div>
                    <div id="sl-kpi-house-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.sl.kpi.house_sub_init">Önellátás: — • Klíma/Gépészet: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="dash.sl.kpi.grid_title">⚡ Hálózati Mérleg & Termikus Kapcsolat</div>
                    <div id="sl-kpi-grid-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— W</div>
                    <div id="sl-kpi-grid-sub" style="font-size:0.8rem; color:var(--muted);" data-i18n="dash.sl.kpi.grid_sub_init">PV többlet: — • Fűtés: —</div>
                </div>
            </div>

            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
                    <h2 style="margin:0; border:none; padding:0;" data-i18n="dash.sl.flow.title">🔌 Élő Energiaáramlás és Villamos–Termikus Egyensúly</h2>
                    <span id="sl-system-badge" class="badge" data-i18n="dash.sl.flow.loading">Rendszeradatok betöltése...</span>
                </div>
                <div id="sl-flow-grid" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap:12px; margin-bottom:12px;"></div>
                <div id="sl-solcast-hourly-wrap" style="display:none; margin-top:12px; padding-top:12px; border-top:1px dashed var(--border);"></div>
                <div id="sl-sensors-bar" style="display:flex; flex-wrap:wrap; gap:8px; margin-top:10px;"></div>
            </div>

            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-bottom:12px;">
                    <h2 style="margin:0; border:none; padding:0;" data-i18n="dash.sl.chart.title">📈 Teljesítmény és Akkumulátor SoC Idősor</h2>
                    <div style="display:flex; gap:6px;">
                        <button type="button" class="btn btn-secondary sl-range-btn" data-hours="6" onclick="DashboardSolarTab.setHistoryHours(6)" data-i18n="dash.time.range_6h">6 óra</button>
                        <button type="button" class="btn sl-range-btn" data-hours="24" onclick="DashboardSolarTab.setHistoryHours(24)" data-i18n="dash.time.range_24h">24 óra</button>
                        <button type="button" class="btn btn-secondary sl-range-btn" data-hours="72" onclick="DashboardSolarTab.setHistoryHours(72)" data-i18n="dash.time.range_3d">3 nap</button>
                        <button type="button" class="btn btn-secondary sl-range-btn" data-hours="168" onclick="DashboardSolarTab.setHistoryHours(168)" data-i18n="dash.time.range_7d">7 nap</button>
                    </div>
                </div>
                <div style="display:flex; gap:14px; flex-wrap:wrap; font-size:0.8rem; margin-bottom:8px;">
                    <span><strong style="color:#facc15;">━</strong> <span data-i18n="dash.sl.chart.leg_pv">PV Termelés (W)</span></span>
                    <span><strong style="color:#38bdf8;">━</strong> <span data-i18n="dash.sl.chart.leg_house">Ház Fogyasztás (W)</span></span>
                    <span><strong style="color:#f87171;">━</strong> <span data-i18n="dash.sl.chart.leg_grid">Hálózat (W, +vételezés / -betáplálás)</span></span>
                    <span><strong style="color:#22c55e;">┄</strong> <span data-i18n="dash.sl.chart.leg_soc">Akkumulátor SoC (0–100%)</span></span>
                </div>
                <div id="sl-history-chart" style="width:100%; min-height:230px; background:rgba(15,23,42,0.45); border:1px solid var(--border); border-radius:8px; padding:10px;"></div>
                <div id="sl-daily-rollup-wrap" style="margin-top:14px;"></div>
            </div>
        `;
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(host);
        return host;
    }

    function renderFlowCards(live, sys) {
        const grid = document.getElementById("sl-flow-grid");
        if (!grid) return;

        const pvW = live.pv_power_w;
        const batW = live.battery_power_w;
        const gridW = live.grid_power_w;
        const houseW = live.house_load_w;

        let batStateTxt = tr("dash.sl.flow.bat_idle", null, "Készenlét");
        let batColor = "rgba(148,163,184,0.25)";
        let batBg = "rgba(15,23,42,0.45)";
        if (live.battery_mode === "charging") {
            batStateTxt = tr("dash.sl.flow.bat_chg", null, "🟢 Töltés");
            batColor = "rgba(34,197,94,0.45)";
            batBg = "rgba(34,197,94,0.10)";
        } else if (live.battery_mode === "discharging") {
            batStateTxt = tr("dash.sl.flow.bat_dis", null, "🟠 Kisütés");
            batColor = "rgba(249,115,22,0.45)";
            batBg = "rgba(249,115,22,0.10)";
        }

        let gridStateTxt = tr("dash.sl.flow.grid_bal", null, "Kiegyenlített");
        let gridColor = "rgba(148,163,184,0.25)";
        let gridBg = "rgba(15,23,42,0.45)";
        let gridValStr = fmtPower(gridW);
        if (live.grid_direction === "import") {
            gridStateTxt = tr("dash.sl.flow.grid_imp", null, "🔴 Hálózati vételezés");
            gridColor = "rgba(239,68,68,0.45)";
            gridBg = "rgba(239,68,68,0.10)";
            gridValStr = fmtPower(live.grid_import_w);
        } else if (live.grid_direction === "export") {
            gridStateTxt = tr("dash.sl.flow.grid_exp", null, "🟢 Betáplálás");
            gridColor = "rgba(34,197,94,0.45)";
            gridBg = "rgba(34,197,94,0.10)";
            gridValStr = fmtPower(live.grid_export_w);
        }

        const pvActive = pvW !== null && Number(pvW) > 30;
        const pvBorder = pvActive ? "rgba(250,204,21,0.45)" : "rgba(148,163,184,0.25)";
        const pvBg = pvActive ? "rgba(250,204,21,0.08)" : "rgba(15,23,42,0.45)";

        const hvacW = Number(live.hvac_power_w || 0);
        const otherW = live.other_load_w !== null && live.other_load_w !== undefined ? Number(live.other_load_w) : null;
        const hvacSharePct = (houseW && Number(houseW) > 10 && hvacW > 0)
            ? Math.min(100, Math.round((hvacW / Number(houseW)) * 100))
            : 0;

        const pvSelfStr = live.pv_self_consumption_pct !== null && live.pv_self_consumption_pct !== undefined
            ? `${live.pv_self_consumption_pct}%`
            : "—";
        const pvTodayStr = live.ha_pv_daily_kwh !== null && live.ha_pv_daily_kwh !== undefined
            ? tr("dash.sl.flow.pv_today", { kwh: live.ha_pv_daily_kwh }, ` • Ma: ${live.ha_pv_daily_kwh} kWh`)
            : "";

        const houseBadge = live.self_sufficiency_pct !== null && live.self_sufficiency_pct !== undefined
            ? tr("dash.sl.flow.house_self_badge", { pct: live.self_sufficiency_pct }, `Önellátás: ${live.self_sufficiency_pct}%`)
            : tr("dash.sl.flow.house_load_badge", null, "Fogyasztás");

        const gridDailyStr = live.ha_grid_daily_kwh !== null && live.ha_grid_daily_kwh !== undefined
            ? tr("dash.sl.flow.grid_daily", { kwh: live.ha_grid_daily_kwh }, `Napi mérő: ${live.ha_grid_daily_kwh} kWh • `)
            : "";

        grid.innerHTML = `
            <div style="background:${pvBg}; border:1px solid ${pvBorder}; border-radius:8px; padding:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                    <strong style="font-size:0.88rem;">${esc(tr("dash.sl.flow.pv_card", null, "☀️ Napelem Mező"))}</strong>
                    <span class="badge">${sys.pv_kwp ? sys.pv_kwp + " kWp" : "PV"}</span>
                </div>
                <div style="font-size:1.3rem; font-weight:700; margin:4px 0;">${fmtPower(pvW)}</div>
                <div style="font-size:0.78rem; color:var(--muted);">
                    ${esc(tr("dash.sl.flow.pv_self", { pct: pvSelfStr }, `Saját felhasználás: ${pvSelfStr}`))}${esc(pvTodayStr)}
                </div>
            </div>

            <div style="background:${batBg}; border:1px solid ${batColor}; border-radius:8px; padding:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                    <strong style="font-size:0.88rem;">${esc(tr("dash.sl.flow.bat_card", null, "🔋 Akkumulátor"))}</strong>
                    <span class="badge">${esc(batStateTxt)}</span>
                </div>
                <div style="font-size:1.3rem; font-weight:700; margin:4px 0;">
                    ${batW !== null && batW !== undefined ? fmtPower(Math.abs(Number(batW))) : "—"}
                    <span style="font-size:0.9rem; font-weight:500; color:var(--muted);">(${live.battery_soc !== null && live.battery_soc !== undefined ? live.battery_soc + "%" : "—"})</span>
                </div>
                <div style="font-size:0.78rem; color:var(--muted);">${esc(live.battery_eta_label || "—")}</div>
            </div>

            <div style="background:rgba(14,165,233,0.08); border:1px solid rgba(14,165,233,0.35); border-radius:8px; padding:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                    <strong style="font-size:0.88rem;">${esc(tr("dash.sl.flow.house_card", null, "🏠 Ház Terhelés"))}</strong>
                    <span class="badge">${esc(houseBadge)}</span>
                </div>
                <div style="font-size:1.3rem; font-weight:700; margin:4px 0;">${fmtPower(houseW)}</div>
                <div style="font-size:0.78rem; color:var(--muted);">
                    ${esc(tr("dash.sl.flow.house_detail", { hvac: fmtPower(hvacW), pct: hvacSharePct, other: otherW !== null ? fmtPower(otherW) : "—" }, `Gépészet/Klíma: ${fmtPower(hvacW)} (${hvacSharePct}%) • Egyéb: ${otherW !== null ? fmtPower(otherW) : "—"}`))}
                </div>
            </div>

            <div style="background:${gridBg}; border:1px solid ${gridColor}; border-radius:8px; padding:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                    <strong style="font-size:0.88rem;">${esc(tr("dash.sl.flow.grid_card", null, "⚡ Villamos Hálózat"))}</strong>
                    <span class="badge">${esc(gridStateTxt)}</span>
                </div>
                <div style="font-size:1.3rem; font-weight:700; margin:4px 0;">${gridValStr}</div>
                <div style="font-size:0.78rem; color:var(--muted);">
                    ${esc(gridDailyStr)}${esc(tr("dash.sl.flow.active_ac", { n: live.active_ac_units_count || 0 }, `Aktív klíma: ${live.active_ac_units_count || 0} db`))}
                </div>
            </div>
        `;
    }

    function renderSolcastHourly(hourlyList) {
        const wrap = document.getElementById("sl-solcast-hourly-wrap");
        if (!wrap) return;
        if (!Array.isArray(hourlyList) || hourlyList.length === 0) {
            wrap.style.display = "none";
            return;
        }

        wrap.style.display = "block";
        const maxKw = Math.max(0.5, ...hourlyList.map(p => Number(p.kw) || 0));
        const barsHtml = hourlyList.slice(0, 18).map(p => {
            const kw = Number(p.kw) || 0;
            const hPct = Math.max(4, Math.round((kw / maxKw) * 100));
            return `
                <div style="flex:1; min-width:34px; display:flex; flex-direction:column; align-items:center; gap:3px;" title="${esc(p.time)}: ${kw} kW">
                    <span style="font-size:0.68rem; color:var(--muted);">${kw.toFixed(1)}</span>
                    <div style="width:100%; height:54px; display:flex; align-items:flex-end; background:rgba(148,163,184,0.12); border-radius:4px; overflow:hidden;">
                        <div style="width:100%; height:${hPct}%; background:linear-gradient(180deg, #facc15, #f59e0b);"></div>
                    </div>
                    <span style="font-size:0.68rem; color:var(--muted);">${esc(p.time)}</span>
                </div>
            `;
        }).join("");

        wrap.innerHTML = `
            <div style="font-size:0.82rem; font-weight:600; color:var(--muted); margin-bottom:8px;">${esc(tr("dash.sl.solcast.title", null, "🔮 Solcast Órás Termelési Előrejelzés (kW)"))}</div>
            <div style="display:flex; gap:6px; overflow-x:auto; padding-bottom:4px;">${barsHtml}</div>
        `;
    }

    function renderSvgChart(samples) {
        const container = document.getElementById("sl-history-chart");
        if (!container) return;

        if (!Array.isArray(samples) || samples.length < 2) {
            container.innerHTML = `
                <div style="padding:36px 16px; text-align:center; color:var(--muted); font-size:0.86rem;">
                    ${esc(tr("dash.sl.chart.no_samples", null, "⏳ Még nincs elegendő idősoros minta a grafikonhoz."))}
                </div>
            `;
            return;
        }

        const powerSeries = [
            { key: "pv_power_w", color: "#facc15" },
            { key: "house_load_w", color: "#38bdf8" },
            { key: "grid_power_w", color: "#f87171" },
        ];

        const powerVals = [0];
        samples.forEach(s => {
            powerSeries.forEach(ps => {
                const v = s[ps.key];
                if (v !== null && v !== undefined && !Number.isNaN(Number(v))) {
                    powerVals.push(Number(v));
                }
            });
        });

        const minW = Math.floor(Math.min(...powerVals) / 100) * 100;
        const maxW = Math.max(500, Math.ceil(Math.max(...powerVals) / 100) * 100);
        const spanW = Math.max(200, maxW - minW);

        const W = 860;
        const H = 220;
        const padL = 52;
        const padR = 42;
        const padT = 14;
        const padB = 26;
        const plotW = W - padL - padR;
        const plotH = H - padT - padB;

        const xForIdx = idx => padL + (idx / Math.max(1, samples.length - 1)) * plotW;
        const yForWatt = w => padT + plotH - ((w - minW) / spanW) * plotH;
        const yForSoc = soc => padT + plotH - (Math.min(100, Math.max(0, soc)) / 100) * plotH;

        let gridLines = "";
        const steps = 4;
        for (let i = 0; i <= steps; i++) {
            const wVal = minW + (spanW * i) / steps;
            const socVal = (100 * i) / steps;
            const y = yForWatt(wVal).toFixed(1);
            gridLines += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="3,3" />`;
            gridLines += `<text x="${padL - 6}" y="${Number(y) + 4}" text-anchor="end" fill="#94a3b8" font-size="11">${Math.round(wVal)} W</text>`;
            gridLines += `<text x="${W - padR + 6}" y="${Number(y) + 4}" text-anchor="start" fill="#22c55e" font-size="11">${Math.round(socVal)}%</text>`;
        }

        if (minW < 0 && maxW > 0) {
            const yZero = yForWatt(0).toFixed(1);
            gridLines += `<line x1="${padL}" y1="${yZero}" x2="${W - padR}" y2="${yZero}" stroke="rgba(248,250,252,0.32)" stroke-width="1.2" />`;
        }

        let polylines = "";
        powerSeries.forEach(ps => {
            const pts = [];
            samples.forEach((s, idx) => {
                const raw = s[ps.key];
                if (raw !== null && raw !== undefined && !Number.isNaN(Number(raw))) {
                    pts.push(`${xForIdx(idx).toFixed(1)},${yForWatt(Number(raw)).toFixed(1)}`);
                }
            });
            if (pts.length >= 2) {
                polylines += `<polyline fill="none" stroke="${ps.color}" stroke-width="2.2" points="${pts.join(" ")}" />`;
            }
        });

        const socPts = [];
        samples.forEach((s, idx) => {
            const rawSoc = s.battery_soc;
            if (rawSoc !== null && rawSoc !== undefined && !Number.isNaN(Number(rawSoc))) {
                socPts.push(`${xForIdx(idx).toFixed(1)},${yForSoc(Number(rawSoc)).toFixed(1)}`);
            }
        });
        if (socPts.length >= 2) {
            polylines += `<polyline fill="none" stroke="#22c55e" stroke-width="2" stroke-dasharray="5,4" points="${socPts.join(" ")}" />`;
        }

        const firstTs = String(samples[0].ts_iso || "").slice(5, 16);
        const midTs = String(samples[Math.floor(samples.length / 2)].ts_iso || "").slice(5, 16);
        const lastTs = String(samples[samples.length - 1].ts_iso || "").slice(5, 16);

        container.innerHTML = `
            <svg viewBox="0 0 ${W} ${H}" style="width:100%; height:auto; display:block;">
                ${gridLines}
                ${polylines}
                <text x="${padL}" y="${H - 6}" text-anchor="start" fill="#94a3b8" font-size="11">${esc(firstTs)}</text>
                <text x="${(padL + W - padR) / 2}" y="${H - 6}" text-anchor="middle" fill="#94a3b8" font-size="11">${esc(midTs)}</text>
                <text x="${W - padR}" y="${H - 6}" text-anchor="end" fill="#94a3b8" font-size="11">${esc(lastTs)}</text>
            </svg>
        `;
    }

    function renderDailySummary(dailyList) {
        const wrap = document.getElementById("sl-daily-rollup-wrap");
        if (!wrap) return;
        if (!Array.isArray(dailyList) || dailyList.length === 0) {
            wrap.innerHTML = "";
            return;
        }

        const rowsHtml = dailyList.map(d => {
            const selfStr = d.self_sufficiency_pct !== null && d.self_sufficiency_pct !== undefined
                ? `${d.self_sufficiency_pct}%`
                : "—";
            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.15);">
                    <td style="padding:6px 8px; font-weight:600;">${esc(d.date_str)}</td>
                    <td style="padding:6px 8px; color:#facc15; font-weight:600;">${fmtNum(d.pv_generated_kwh, 2, " kWh")}</td>
                    <td style="padding:6px 8px;">${fmtNum(d.house_consumed_kwh, 2, " kWh")}</td>
                    <td style="padding:6px 8px; color:#f87171;">${fmtNum(d.grid_import_kwh, 2, " kWh")}</td>
                    <td style="padding:6px 8px; color:#22c55e;">${fmtNum(d.grid_export_kwh, 2, " kWh")}</td>
                    <td style="padding:6px 8px;">${fmtNum(d.hvac_elec_kwh, 2, " kWh")}</td>
                    <td style="padding:6px 8px; font-weight:600;">${selfStr}</td>
                </tr>
            `;
        }).join("");

        wrap.innerHTML = `
            <div style="font-size:0.84rem; font-weight:600; margin-bottom:6px; color:var(--muted);">${esc(tr("dash.sl.daily.title", null, "📅 Napi villamos energiamérleg (elmúlt 7 nap)"))}</div>
            <div style="overflow-x:auto;">
                <table style="width:100%; border-collapse:collapse; font-size:0.82rem;">
                    <thead>
                        <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                            <th style="padding:6px 8px;">${esc(tr("dash.ht.daily.col_date", null, "Dátum"))}</th>
                            <th style="padding:6px 8px;">${esc(tr("dash.sl.daily.col_pv", null, "PV Termelés"))}</th>
                            <th style="padding:6px 8px;">${esc(tr("dash.sl.daily.col_house", null, "Ház Fogyasztás"))}</th>
                            <th style="padding:6px 8px;">${esc(tr("dash.sl.daily.col_imp", null, "Hálózat Vételezés"))}</th>
                            <th style="padding:6px 8px;">${esc(tr("dash.sl.daily.col_exp", null, "Hálózat Betáplálás"))}</th>
                            <th style="padding:6px 8px;">${esc(tr("dash.sl.daily.col_hvac", null, "Gépészet / Klíma"))}</th>
                            <th style="padding:6px 8px;">${esc(tr("dash.sl.daily.col_self", null, "Önellátás"))}</th>
                        </tr>
                    </thead>
                    <tbody>${rowsHtml}</tbody>
                </table>
            </div>
        `;
    }

    function setHistoryHours(hours) {
        selectedHours = hours;
        document.querySelectorAll(".sl-range-btn").forEach(btn => {
            const h = parseInt(btn.dataset.hours, 10);
            if (h === selectedHours) {
                btn.classList.remove("btn-secondary");
            } else {
                btn.classList.add("btn-secondary");
            }
        });
        refresh();
    }

    async function refresh() {
        const host = ensureLayout();
        if (!host) return;

        const res = await fetch(`/api/dashboard/solar?hours=${selectedHours}`);
        if (!res.ok) return;
        const d = await res.json();

        if (window.DashboardShell && typeof window.DashboardShell.setStatusText === "function") {
            window.DashboardShell.setStatusText(
                d.ha_online
                    ? tr("dash.status.online", { count: d.monitored_count, ts: d.timestamp }, `🟢 HA Élő (${d.monitored_count} szenzor) • ${d.timestamp}`)
                    : tr("dash.status.offline", { ts: d.timestamp }, `🟠 HA Offline / Nincs élő adat • ${d.timestamp}`),
                d.ha_online
            );
        }

        const sys = d.system || {};
        const live = d.live || {};

        document.getElementById("sl-kpi-pv-main").textContent = fmtPower(live.pv_power_w);
        const utilTxt = live.pv_utilization_pct !== null && live.pv_utilization_pct !== undefined
            ? `${live.pv_utilization_pct}% (${sys.pv_kwp} kWp)`
            : (sys.pv_kwp ? tr("dash.sl.kpi.pv_array", { kwp: sys.pv_kwp }, `${sys.pv_kwp} kWp mező`) : tr("dash.sl.kpi.pv_no_kwp", null, "Nincs kWp adat"));
        const fcTxt = live.pv_forecast_kwh !== null && live.pv_forecast_kwh !== undefined
            ? `${live.pv_forecast_kwh} kWh`
            : "—";
        document.getElementById("sl-kpi-pv-sub").textContent = tr("dash.sl.kpi.pv_sub", { util: utilTxt, fc: fcTxt }, `Kihasználtság: ${utilTxt} • Solcast: ${fcTxt}`);

        const socMainStr = live.battery_soc !== null && live.battery_soc !== undefined
            ? `${live.battery_soc}%${live.battery_stored_kwh !== null && live.battery_stored_kwh !== undefined ? ` (${live.battery_stored_kwh} kWh)` : ""}`
            : "— %";
        document.getElementById("sl-kpi-bat-main").textContent = socMainStr;
        const usableStr = live.usable_battery_kwh !== null && live.usable_battery_kwh !== undefined
            ? `${live.usable_battery_kwh} kWh`
            : "—";
        const combStr = live.combined_reserve_kwh !== null && live.combined_reserve_kwh !== undefined
            ? `${live.combined_reserve_kwh} kWh`
            : "—";
        document.getElementById("sl-kpi-bat-sub").textContent = tr(
            "dash.sl.kpi.bat_sub",
            { soc: sys.min_soc_pct || 10, usable: usableStr, comb: combStr },
            `Hasznos (${sys.min_soc_pct || 10}%-ig): ${usableStr} • Akku + Puffer: ${combStr}`
        );

        document.getElementById("sl-kpi-house-main").textContent = fmtPower(live.house_load_w);
        const selfPctTxt = live.self_sufficiency_pct !== null && live.self_sufficiency_pct !== undefined
            ? `${live.self_sufficiency_pct}%`
            : "—";
        document.getElementById("sl-kpi-house-sub").textContent = tr(
            "dash.sl.kpi.house_sub",
            { pct: selfPctTxt, hvac: fmtPower(live.hvac_power_w) },
            `Önellátás: ${selfPctTxt} • Klíma/Gépészet: ${fmtPower(live.hvac_power_w)}`
        );

        let gridMainTxt = fmtPower(live.grid_power_w);
        if (live.grid_direction === "import") {
            gridMainTxt = `↓ ${fmtPower(live.grid_import_w)}`;
        } else if (live.grid_direction === "export") {
            gridMainTxt = `↑ ${fmtPower(live.grid_export_w)}`;
        }
        document.getElementById("sl-kpi-grid-main").textContent = gridMainTxt;

        const surpStr = live.pv_net_surplus_w !== null && live.pv_net_surplus_w !== undefined
            ? `${live.pv_net_surplus_w >= 0 ? "+" : ""}${fmtPower(live.pv_net_surplus_w)}`
            : "—";
        const thermStr = tr(
            "dash.sl.kpi.grid_therm",
            { circ: fmtNum(live.circuit_thermal_kw, 2, " kW"), elec: fmtNum(live.electric_heating_kw, 2, " kW") },
            `${fmtNum(live.circuit_thermal_kw, 2, " kW")} kör / ${fmtNum(live.electric_heating_kw, 2, " kW")} vill.`
        );
        document.getElementById("sl-kpi-grid-sub").textContent = tr("dash.sl.kpi.grid_sub", { surp: surpStr, therm: thermStr }, `PV mérleg: ${surpStr} • Fűtés: ${thermStr}`);

        const sysBadge = document.getElementById("sl-system-badge");
        if (sysBadge) {
            sysBadge.textContent = tr(
                "dash.sl.flow.sys_badge",
                { pv: sys.pv_kwp || 0, inv: sys.inverter_kw || 0, bat: sys.battery_capacity_kwh || 0 },
                `☀️ ${sys.pv_kwp || 0} kWp PV • 🔌 ${sys.inverter_kw || 0} kW Inverter • 🔋 ${sys.battery_capacity_kwh || 0} kWh Akku`
            );
        }

        renderFlowCards(live, sys);
        renderSolcastHourly(d.solcast_hourly || []);

        const sensBar = document.getElementById("sl-sensors-bar");
        if (sensBar) {
            const sensors = d.sensors || [];
            sensBar.innerHTML = sensors.length > 0
                ? sensors.map(s => `<span class="badge" style="padding:5px 9px;">${esc(s.icon)} ${esc(s.name)}: <strong>${esc(s.value)}</strong></span>`).join("")
                : `<span style="font-size:0.82rem; color:var(--muted);">${esc(tr("dash.sl.no_sensors", null, "Nincs villamos/napelemes szenzor hozzárendelve a HA Entitások fülön."))}</span>`;
        }

        const hist = d.history || {};
        renderSvgChart(hist.samples || []);
        renderDailySummary(hist.daily_summary || []);
    }

    return { refresh, setHistoryHours };
})();
