window.ChartsViewModule = (() => {
    let initialized = false;
    let navBtnEl = null;
    let viewEl = null;
    let currentPeriod = "weekly";

    const ICON_CHARTS = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>`;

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

    function getAllTopViews() {
        const workspace = document.getElementById("ha-main-workspace") || document.body;
        return Array.from(workspace.querySelectorAll("[id^='view-']"));
    }

    function hideChartsView() {
        if (viewEl) viewEl.style.display = "none";
        if (navBtnEl) {
            navBtnEl.classList.remove("ha-nav-active");
            navBtnEl.classList.add("btn-secondary");
        }
    }

    function showChartsView() {
        ensureMounted();
        if (!viewEl) return;

        getAllTopViews().forEach((v) => {
            if (v !== viewEl) v.style.display = "none";
        });

        if (window.DashboardShell && typeof window.DashboardShell.stopPolling === "function") {
            window.DashboardShell.stopPolling();
        }
        if (window.AnalysisViewModule && typeof window.AnalysisViewModule.hideAnalysisView === "function") {
            window.AnalysisViewModule.hideAnalysisView();
        }
        if (window.RoiViewModule && typeof window.RoiViewModule.hideRoiView === "function") {
            window.RoiViewModule.hideRoiView();
        }
        if (window.EnergyCostsViewModule && typeof window.EnergyCostsViewModule.hideEnergyCostsView === "function") {
            window.EnergyCostsViewModule.hideEnergyCostsView();
        }

        const sidebarNav = document.getElementById("ha-sidebar-nav");
        if (sidebarNav) {
            Array.from(sidebarNav.children).forEach((btn) => {
                btn.classList.remove("ha-nav-active");
                btn.classList.add("btn-secondary");
            });
        }
        if (navBtnEl) {
            navBtnEl.classList.add("ha-nav-active");
            navBtnEl.classList.remove("btn-secondary");
        }

        viewEl.style.display = "block";
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(viewEl);
        refresh(currentPeriod);
    }

    function downloadPdf() {
        window.open(`/api/reports/charts.pdf?period=${encodeURIComponent(currentPeriod)}`, "_blank");
    }

    function buildSkeletonHtml() {
        return `
            <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; margin-bottom:14px;">
                <div>
                    <h1 style="margin:0; font-size:1.35rem; font-weight:600;" data-i18n="charts.title">📈 Diagramok, Tartalék & Terv vs. Tény</h1>
                    <div id="ch-subtitle" style="font-size:0.84rem; color:var(--muted); margin-top:3px;" data-i18n="charts.subtitle_init">
                        Mért idősorok, puffer-tartalék felhasználási ütem és előkalkuláció vs. valóság összehasonlítás.
                    </div>
                </div>
                <div style="display:flex; gap:7px; align-items:center; flex-wrap:wrap;">
                    <div style="display:inline-flex; gap:4px; background:var(--ha-bg-subpanel); border:1px solid var(--border); padding:3px; border-radius:8px;">
                        <button type="button" class="btn btn-secondary" data-ch-period="daily" style="padding:5px 10px; font-size:0.8rem;" onclick="ChartsViewModule.setPeriod('daily')" data-i18n="charts.period.daily">Napi</button>
                        <button type="button" class="btn" data-ch-period="weekly" style="padding:5px 10px; font-size:0.8rem;" onclick="ChartsViewModule.setPeriod('weekly')" data-i18n="charts.period.weekly">Heti</button>
                        <button type="button" class="btn btn-secondary" data-ch-period="monthly" style="padding:5px 10px; font-size:0.8rem;" onclick="ChartsViewModule.setPeriod('monthly')" data-i18n="charts.period.monthly">Havi</button>
                        <button type="button" class="btn btn-secondary" data-ch-period="yearly" style="padding:5px 10px; font-size:0.8rem;" onclick="ChartsViewModule.setPeriod('yearly')" data-i18n="charts.period.yearly">Éves</button>
                    </div>
                    <button type="button" class="btn btn-secondary" onclick="ChartsViewModule.downloadPdf()" data-i18n="charts.btn.pdf">📄 PDF Riport</button>
                    <button type="button" id="ch-refresh-btn" class="btn" onclick="ChartsViewModule.refresh()" data-i18n="charts.btn.refresh">🔄 Frissítés</button>
                </div>
            </div>

            <!-- 4 KPI Kártya -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(235px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="charts.kpi.plan_title">🎯 Terv (Modell) vs. Tény Bevitt Hő</div>
                    <div id="ch-kpi-plan-actual" style="font-size:1.45rem; font-weight:700; margin:6px 0 4px 0;">—</div>
                    <div id="ch-kpi-plan-delta" style="font-size:0.79rem; color:var(--muted);" data-i18n="charts.kpi.plan_sub_init">Eltérés: — • Szezonális előkalkuláció: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="charts.kpi.buf_title">🔋 Aktuális Puffer Tartalék & Ütem</div>
                    <div id="ch-kpi-buf-main" style="font-size:1.45rem; font-weight:700; margin:6px 0 4px 0;">— kWh</div>
                    <div id="ch-kpi-buf-sub" style="font-size:0.79rem; color:var(--muted);" data-i18n="charts.kpi.buf_sub_init">Ürítési ütem: — • Becsült üzemidő: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="charts.kpi.mix_title">🔥 Hőforrás Mix (Fa / Klíma / Direkt)</div>
                    <div id="ch-kpi-mix-main" style="font-size:1.45rem; font-weight:700; margin:6px 0 4px 0;">— kWh</div>
                    <div id="ch-kpi-mix-sub" style="font-size:0.79rem; color:var(--muted);" data-i18n="charts.kpi.mix_sub_init">Fa: — • Klíma: — • Direkt (SCOP=1): —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="charts.kpi.pv_title">☀️ PV Termelés & Önellátás</div>
                    <div id="ch-kpi-pv-main" style="font-size:1.45rem; font-weight:700; margin:6px 0 4px 0;">—%</div>
                    <div id="ch-kpi-pv-sub" style="font-size:0.79rem; color:var(--muted);" data-i18n="charts.kpi.pv_sub_init">PV: — • Ház: — • Import: —</div>
                </div>
            </div>

            <!-- 2x2 SVG Diagram rács -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(430px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                        <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="charts.chart1.title">⚖️ Tervezett (Modell) vs. Tény Fűtés & Kinti °C</h2>
                        <div style="font-size:0.74rem; color:var(--muted);">
                            <span style="color:#38bdf8;">■</span> <span data-i18n="charts.chart1.leg_plan">Modell terv</span> &nbsp;
                            <span style="color:#f59e0b;">■</span> <span data-i18n="charts.chart1.leg_actual">Tény bevitt hő</span> &nbsp;
                            <span style="color:#a855f7;">━</span> <span data-i18n="charts.chart1.leg_out">Kinti °C</span>
                        </div>
                    </div>
                    <div id="ch-svg-plan-actual" style="width:100%; min-height:230px;"></div>
                </div>

                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                        <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="charts.chart2.title">🛢️ Puffer Tartalék Hő (kWh) & Felhasználási Ütem (kW)</h2>
                        <div style="font-size:0.74rem; color:var(--muted);">
                            <span style="color:#ef4444;">■</span> <span data-i18n="charts.chart2.leg_buf">Tartalék (kWh)</span> &nbsp;
                            <span style="color:#22c55e;">━</span> <span data-i18n="charts.chart2.leg_rate">Felhasználási ütem (kW)</span>
                        </div>
                    </div>
                    <div id="ch-svg-buffer" style="width:100%; min-height:230px;"></div>
                </div>

                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                        <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="charts.chart3.title">🔥 Hőforrás Megoszlás (Fa / Klíma / Direkt villany)</h2>
                        <div style="font-size:0.74rem; color:var(--muted);">
                            <span style="color:#f97316;">■</span> <span data-i18n="charts.chart3.leg_wood">Fa/puffer</span> &nbsp;
                            <span style="color:#38bdf8;">■</span> <span data-i18n="charts.chart3.leg_ac">Klíma (hő)</span> &nbsp;
                            <span style="color:#f43f5e;">■</span> <span data-i18n="charts.chart3.leg_direct">Direkt (SCOP=1)</span>
                        </div>
                    </div>
                    <div id="ch-svg-mix" style="width:100%; min-height:220px;"></div>
                </div>

                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                        <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="charts.chart4.title">☀️ PV Termelés, Házfogyasztás, Import & Akku SoC</h2>
                        <div style="font-size:0.74rem; color:var(--muted);">
                            <span style="color:#22c55e;">■</span> <span data-i18n="charts.chart4.leg_pv">PV</span> &nbsp;
                            <span style="color:#60a5fa;">■</span> <span data-i18n="charts.chart4.leg_house">Ház</span> &nbsp;
                            <span style="color:#ef4444;">■</span> <span data-i18n="charts.chart4.leg_imp">Import</span> &nbsp;
                            <span style="color:#eab308;">━</span> <span data-i18n="charts.chart4.leg_soc">Akku %</span>
                        </div>
                    </div>
                    <div id="ch-svg-solar" style="width:100%; min-height:220px;"></div>
                </div>
            </div>

            <!-- Részletes Terv vs. Tény táblázat -->
            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                    <h2 style="margin:0; border:none; padding:0;" data-i18n="charts.table.title">📋 Részletes Terv vs. Tény Idősor Táblázat</h2>
                    <button type="button" class="btn btn-secondary" style="padding:5px 11px; font-size:0.78rem;" onclick="ChartsViewModule.downloadPdf()" data-i18n="charts.btn.pdf_view">📄 Aktuális nézet PDF-be</button>
                </div>
                <div style="overflow-x:auto;">
                    <table style="width:100%; border-collapse:collapse; font-size:0.81rem;">
                        <thead>
                            <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                <th style="padding:7px;" data-i18n="charts.table.col_period">Időszak</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_seasonal">Szezon terv</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_model">Modell veszteség</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_actual">Tény bevitt hő</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_delta">Eltérés</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_buf">Puffer tartalék</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_rate">Ürítési ütem</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_out">Kinti °C</th>
                                <th style="padding:7px;" data-i18n="charts.table.col_pv_imp">PV / Import</th>
                            </tr>
                        </thead>
                        <tbody id="ch-table-tbody"></tbody>
                    </table>
                </div>
            </div>
        `;
    }

    function renderGroupedBarsWithLine(containerId, series, barDefs, lineDef) {
        const el = document.getElementById(containerId);
        if (!el) return;
        if (!series || series.length === 0) {
            el.innerHTML = `<div style="padding:36px 10px; text-align:center; color:var(--muted); font-size:0.85rem;">${esc(tr("charts.no_telemetry", null, "Nincs rögzített telemetria adat ehhez az időszakhoz."))}</div>`;
            return;
        }

        const W = 620, H = 225;
        const padL = 44, padR = lineDef ? 40 : 14, padT = 14, padB = 30;
        const plotW = W - padL - padR;
        const plotH = H - padT - padB;

        const barVals = [];
        series.forEach((p) => barDefs.forEach((b) => barVals.push(Math.max(0, Number(p[b.key]) || 0))));
        const maxBar = Math.max(1, ...barVals) * 1.15;

        let minLine = 0, maxLine = 10;
        if (lineDef) {
            const lVals = series.map((p) => p[lineDef.key]).filter((v) => v !== null && v !== undefined && !Number.isNaN(Number(v))).map(Number);
            if (lVals.length > 0) {
                minLine = lineDef.minZero ? 0 : Math.floor(Math.min(...lVals) - 2);
                maxLine = Math.ceil(Math.max(...lVals) + 2);
                if (maxLine <= minLine) maxLine = minLine + 5;
            }
        }

        const n = series.length;
        const grpW = plotW / Math.max(1, n);
        const innerPad = Math.min(8, grpW * 0.16);
        const usableW = Math.max(4, grpW - innerPad * 2);
        const barW = Math.max(3, (usableW / barDefs.length) - 1.5);
        const labelStep = n <= 12 ? 1 : (n <= 24 ? 2 : 4);

        let gridSvg = "";
        for (let i = 0; i <= 4; i++) {
            const y = padT + (plotH * i) / 4;
            const v = maxBar * (1 - i / 4);
            gridSvg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="3,3"/>`;
            gridSvg += `<text x="${padL - 5}" y="${y + 3}" text-anchor="end" fill="#94a3b8" font-size="9.5">${v >= 100 ? Math.round(v) : v.toFixed(1)}</text>`;
            if (lineDef) {
                const lv = maxLine - ((maxLine - minLine) * i) / 4;
                gridSvg += `<text x="${W - padR + 5}" y="${y + 3}" text-anchor="start" fill="${lineDef.color}" font-size="9">${lv.toFixed(0)}${lineDef.unit || ""}</text>`;
            }
        }

        let barsSvg = "";
        let linePoints = [];
        let labelsSvg = "";

        series.forEach((p, idx) => {
            const gx = padL + idx * grpW + innerPad;
            const cx = padL + idx * grpW + grpW / 2;

            barDefs.forEach((b, bi) => {
                const val = Math.max(0, Number(p[b.key]) || 0);
                const bh = (val / maxBar) * plotH;
                const x = gx + bi * (barW + 1.5);
                const y = padT + plotH - bh;
                const tip = `${p.label} • ${b.label}: ${val.toFixed(1)} ${b.unit || "kWh"}`;
                barsSvg += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(0.5, bh).toFixed(1)}" rx="2" fill="${b.color}" opacity="0.9"><title>${esc(tip)}</title></rect>`;
            });

            if (lineDef && p[lineDef.key] !== null && p[lineDef.key] !== undefined) {
                const lv = Number(p[lineDef.key]);
                const ly = padT + plotH - ((lv - minLine) / (maxLine - minLine)) * plotH;
                linePoints.push({ x: cx, y: Math.min(padT + plotH, Math.max(padT, ly)), val: lv, label: p.label });
            }

            if (idx % labelStep === 0 || idx === n - 1) {
                labelsSvg += `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="#94a3b8" font-size="9.5">${esc(p.label)}</text>`;
            }
        });

        let lineSvg = "";
        if (lineDef && linePoints.length > 0) {
            const pathD = linePoints.map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" ");
            lineSvg += `<path d="${pathD}" fill="none" stroke="${lineDef.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;
            linePoints.forEach((pt) => {
                const tip = `${pt.label} • ${lineDef.label}: ${pt.val.toFixed(1)}${lineDef.unit || ""}`;
                lineSvg += `<circle cx="${pt.x.toFixed(1)}" cy="${pt.y.toFixed(1)}" r="3.2" fill="${lineDef.color}" stroke="#0f172a" stroke-width="1"><title>${esc(tip)}</title></circle>`;
            });
        }

        el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%; height:auto; display:block;">${gridSvg}${barsSvg}${lineSvg}${labelsSvg}</svg>`;
    }

    function renderStackedBars(containerId, series, stackDefs) {
        const el = document.getElementById(containerId);
        if (!el) return;
        if (!series || series.length === 0) {
            el.innerHTML = `<div style="padding:36px 10px; text-align:center; color:var(--muted); font-size:0.85rem;">${esc(tr("charts.no_data", null, "Nincs adat."))}</div>`;
            return;
        }

        const W = 620, H = 215;
        const padL = 44, padR = 14, padT = 14, padB = 30;
        const plotW = W - padL - padR;
        const plotH = H - padT - padB;

        const totals = series.map((p) => stackDefs.reduce((acc, s) => acc + Math.max(0, Number(p[s.key]) || 0), 0));
        const maxTot = Math.max(1, ...totals) * 1.15;

        const n = series.length;
        const grpW = plotW / Math.max(1, n);
        const barW = Math.max(6, Math.min(34, grpW * 0.62));
        const labelStep = n <= 12 ? 1 : (n <= 24 ? 2 : 4);

        let gridSvg = "";
        for (let i = 0; i <= 4; i++) {
            const y = padT + (plotH * i) / 4;
            const v = maxTot * (1 - i / 4);
            gridSvg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="3,3"/>`;
            gridSvg += `<text x="${padL - 5}" y="${y + 3}" text-anchor="end" fill="#94a3b8" font-size="9.5">${v >= 100 ? Math.round(v) : v.toFixed(1)}</text>`;
        }

        let barsSvg = "";
        let labelsSvg = "";

        series.forEach((p, idx) => {
            const cx = padL + idx * grpW + grpW / 2;
            const x = cx - barW / 2;
            let curY = padT + plotH;

            stackDefs.forEach((s) => {
                const val = Math.max(0, Number(p[s.key]) || 0);
                if (val <= 0) return;
                const bh = (val / maxTot) * plotH;
                curY -= bh;
                const tip = `${p.label} • ${s.label}: ${val.toFixed(1)} kWh`;
                barsSvg += `<rect x="${x.toFixed(1)}" y="${curY.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1, bh).toFixed(1)}" fill="${s.color}" opacity="0.92"><title>${esc(tip)}</title></rect>`;
            });

            if (idx % labelStep === 0 || idx === n - 1) {
                labelsSvg += `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="#94a3b8" font-size="9.5">${esc(p.label)}</text>`;
            }
        });

        el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%; height:auto; display:block;">${gridSvg}${barsSvg}${labelsSvg}</svg>`;
    }

    function renderTable(series) {
        const tbody = document.getElementById("ch-table-tbody");
        if (!tbody) return;
        if (!series || series.length === 0) {
            tbody.innerHTML = `<tr><td colspan="9" style="padding:12px; color:var(--muted);">${esc(tr("charts.table.empty", null, "Nincs megjeleníthető adat az időszakra."))}</td></tr>`;
            return;
        }
        tbody.innerHTML = series.slice().reverse().map((p) => {
            const dCol = p.delta_kwh > 2 ? "#f87171" : (p.delta_kwh < -2 ? "#4ade80" : "var(--muted)");
            const dTxt = `${p.delta_kwh >= 0 ? "+" : ""}${fmtNum(p.delta_kwh, 1, " kWh")}` +
                (p.delta_pct !== null && p.delta_pct !== undefined ? ` (${p.delta_pct >= 0 ? "+" : ""}${p.delta_pct}%)` : "");
            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.14);">
                    <td style="padding:7px; font-weight:600;">${esc(p.label)}</td>
                    <td style="padding:7px; color:var(--muted);">${fmtNum(p.seasonal_plan_kwh, 1, " kWh")}</td>
                    <td style="padding:7px;">${fmtNum(p.planned_loss_kwh, 1, " kWh")}</td>
                    <td style="padding:7px; font-weight:600;">${fmtNum(p.actual_heat_kwh, 1, " kWh")}</td>
                    <td style="padding:7px; font-weight:600; color:${dCol};">${esc(dTxt)}</td>
                    <td style="padding:7px;">${fmtNum(p.buffer_stored_kwh, 1, " kWh")}${p.buffer_temp !== null ? ` <span style="color:var(--muted); font-size:0.75rem;">(${p.buffer_temp} °C)</span>` : ""}</td>
                    <td style="padding:7px;">${fmtNum(p.discharge_rate_kw, 2, " kW")}</td>
                    <td style="padding:7px;">${fmtNum(p.outdoor_temp, 1, " °C")}</td>
                    <td style="padding:7px;">${fmtNum(p.pv_kwh, 1)} / ${fmtNum(p.grid_import_kwh, 1)} kWh</td>
                </tr>
            `;
        }).join("");
    }

    function setPeriod(p) {
        currentPeriod = p;
        document.querySelectorAll("button[data-ch-period]").forEach((b) => {
            const active = b.getAttribute("data-ch-period") === p;
            b.classList.toggle("btn-secondary", !active);
        });
        refresh(p);
    }

    async function refresh(period = currentPeriod) {
        ensureMounted();
        if (!viewEl) return;
        currentPeriod = period || currentPeriod;

        const btn = document.getElementById("ch-refresh-btn");
        if (btn) btn.disabled = true;

        try {
            const res = await fetch(`/api/charts/telemetry?period=${encodeURIComponent(currentPeriod)}&_t=${Date.now()}`, {
                cache: "no-store",
            });
            if (!res.ok) return;
            const d = await res.json();
            const s = d.summary || {};
            const series = d.series || [];

            document.getElementById("ch-subtitle").textContent = tr(
                "charts.subtitle_fmt",
                { period: d.period_label || "", count: s.points_count || 0, ts: s.last_ts ? s.last_ts.slice(0, 16) : "—" },
                `${d.period_label || ""} • ${s.points_count || 0} adatpont • Utolsó mérés: ${s.last_ts ? s.last_ts.slice(0, 16) : "—"}`
            );

            document.getElementById("ch-kpi-plan-actual").textContent =
                `${fmtNum(s.planned_loss_kwh, 1)} → ${fmtNum(s.actual_heat_kwh, 1, " kWh")}`;
            const dSign = (s.delta_kwh || 0) >= 0 ? "+" : "";
            const pTxt = s.delta_pct !== null && s.delta_pct !== undefined ? ` (${s.delta_pct >= 0 ? "+" : ""}${s.delta_pct}%)` : "";
            document.getElementById("ch-kpi-plan-delta").textContent = tr(
                "charts.kpi.plan_sub",
                { delta: `${dSign}${fmtNum(s.delta_kwh, 1, " kWh")}`, pct: pTxt, seasonal: fmtNum(s.seasonal_plan_kwh, 1, " kWh") },
                `Eltérés: ${dSign}${fmtNum(s.delta_kwh, 1, " kWh")}${pTxt} • Szezonális terv: ${fmtNum(s.seasonal_plan_kwh, 1, " kWh")}`
            );

            const hUnit = tr("dash.rm.kpi.tau_unit", null, " óra");
            document.getElementById("ch-kpi-buf-main").textContent =
                `${fmtNum(s.current_buffer_kwh, 1, " kWh")}${s.current_buffer_temp !== null ? ` (${s.current_buffer_temp} °C)` : ""}`;
            document.getElementById("ch-kpi-buf-sub").textContent = tr(
                "charts.kpi.buf_sub",
                { cur: fmtNum(s.current_discharge_kw, 2, " kW"), avg: fmtNum(s.avg_discharge_kw, 2), autonomy: fmtNum(s.autonomy_hours, 1, hUnit) },
                `Ürítési ütem: ${fmtNum(s.current_discharge_kw, 2, " kW")} (átl. ${fmtNum(s.avg_discharge_kw, 2)}) • Üzemidő: ${fmtNum(s.autonomy_hours, 1, hUnit)}`
            );

            document.getElementById("ch-kpi-mix-main").textContent = fmtNum(s.actual_heat_kwh, 1, " kWh");
            document.getElementById("ch-kpi-mix-sub").textContent = tr(
                "charts.kpi.mix_sub",
                { wood: fmtNum(s.wood_heat_kwh, 1), ac: fmtNum(s.ac_heat_kwh, 1), direct: fmtNum(s.direct_elec_kwh, 1) },
                `Fa: ${fmtNum(s.wood_heat_kwh, 1)} • Klíma: ${fmtNum(s.ac_heat_kwh, 1)} • Direkt: ${fmtNum(s.direct_elec_kwh, 1)} kWh`
            );

            document.getElementById("ch-kpi-pv-main").textContent = fmtNum(s.self_sufficiency_pct, 1, "%");
            document.getElementById("ch-kpi-pv-sub").textContent = tr(
                "charts.kpi.pv_sub",
                { pv: fmtNum(s.pv_kwh, 1), house: fmtNum(s.house_kwh, 1), imp: fmtNum(s.grid_import_kwh, 1) },
                `PV: ${fmtNum(s.pv_kwh, 1)} • Ház: ${fmtNum(s.house_kwh, 1)} • Imp: ${fmtNum(s.grid_import_kwh, 1)} kWh`
            );

            renderGroupedBarsWithLine(
                "ch-svg-plan-actual",
                series,
                [
                    { key: "planned_loss_kwh", label: tr("charts.chart1.leg_plan", null, "Modell terv"), color: "#38bdf8", unit: "kWh" },
                    { key: "actual_heat_kwh", label: tr("charts.chart1.leg_actual", null, "Tény bevitt hő"), color: "#f59e0b", unit: "kWh" },
                ],
                { key: "outdoor_temp", label: tr("charts.chart1.leg_out", null, "Kinti °C"), color: "#a855f7", unit: "°C", minZero: false }
            );

            renderGroupedBarsWithLine(
                "ch-svg-buffer",
                series,
                [
                    { key: "buffer_stored_kwh", label: tr("charts.chart2.leg_buf", null, "Tartalék (kWh)"), color: "#ef4444", unit: "kWh" },
                ],
                { key: "discharge_rate_kw", label: tr("charts.chart2.leg_rate", null, "Felhasználási ütem (kW)"), color: "#22c55e", unit: "kW", minZero: true }
            );

            renderStackedBars("ch-svg-mix", series, [
                { key: "wood_heat_kwh", label: tr("charts.chart3.leg_wood", null, "Fa/puffer"), color: "#f97316" },
                { key: "ac_heat_kwh", label: tr("charts.chart3.leg_ac", null, "Klíma (hő)"), color: "#38bdf8" },
                { key: "direct_elec_kwh", label: tr("charts.chart3.leg_direct", null, "Direkt (SCOP=1)"), color: "#f43f5e" },
            ]);

            renderGroupedBarsWithLine(
                "ch-svg-solar",
                series,
                [
                    { key: "pv_kwh", label: tr("charts.chart4.leg_pv", null, "PV"), color: "#22c55e", unit: "kWh" },
                    { key: "house_kwh", label: tr("charts.chart4.leg_house", null, "Ház"), color: "#60a5fa", unit: "kWh" },
                    { key: "grid_import_kwh", label: tr("charts.chart4.leg_imp", null, "Import"), color: "#ef4444", unit: "kWh" },
                ],
                { key: "battery_soc", label: tr("charts.chart4.leg_soc", null, "Akku %"), color: "#eab308", unit: "%", minZero: true }
            );

            renderTable(series);
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    function ensureMounted() {
        if (initialized && viewEl && navBtnEl) return;
        const sidebarNav = document.getElementById("ha-sidebar-nav");
        const workspace = document.getElementById("ha-main-workspace");
        if (!sidebarNav || !workspace) return;

        initialized = true;

        viewEl = document.getElementById("view-charts");
        if (!viewEl) {
            viewEl = document.createElement("div");
            viewEl.id = "view-charts";
            viewEl.style.display = "none";
            viewEl.innerHTML = buildSkeletonHtml();
            workspace.appendChild(viewEl);
            if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(viewEl);
        }

        navBtnEl = document.getElementById("nav-btn-charts");
        if (!navBtnEl) {
            navBtnEl = document.createElement("button");
            navBtnEl.type = "button";
            navBtnEl.id = "nav-btn-charts";
            navBtnEl.className = "btn btn-secondary";
            navBtnEl.dataset.haViewKey = "charts";
            navBtnEl.innerHTML = `<span class="ha-nav-icon">${ICON_CHARTS}</span><span class="ha-nav-label">${esc(tr("nav.charts", null, "Diagramok"))}</span>`;
            navBtnEl.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                showChartsView();
            });

            const ecBtn = document.getElementById("nav-btn-energy-costs");
            const roiBtn = document.getElementById("nav-btn-roi");
            const analysisBtn = document.getElementById("nav-btn-analysis");
            const entitiesBtn = Array.from(sidebarNav.children).find((b) => (b.dataset.haViewKey || "") === "entities");

            if (ecBtn && ecBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, ecBtn.nextSibling);
            } else if (roiBtn && roiBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, roiBtn.nextSibling);
            } else if (analysisBtn && analysisBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, analysisBtn.nextSibling);
            } else if (entitiesBtn) {
                sidebarNav.insertBefore(navBtnEl, entitiesBtn);
            } else {
                sidebarNav.appendChild(navBtnEl);
            }

            sidebarNav.addEventListener("click", (e) => {
                const clicked = e.target.closest("button, a");
                if (clicked && clicked !== navBtnEl) hideChartsView();
            });
        }

        window.addEventListener("ea-lang-changed", () => {
            if (navBtnEl) {
                const lbl = navBtnEl.querySelector(".ha-nav-label");
                if (lbl) lbl.textContent = tr("nav.charts", null, "Diagramok");
            }
            if (viewEl && window.I18n && typeof window.I18n.apply === "function") {
                window.I18n.apply(viewEl);
            }
            if (viewEl && viewEl.style.display !== "none") {
                refresh(currentPeriod);
            }
        });
    }

    function init() {
        ensureMounted();
        if (!navBtnEl) setTimeout(ensureMounted, 220);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => setTimeout(init, 100));
    } else {
        setTimeout(init, 140);
    }

    return { showChartsView, hideChartsView, refresh, setPeriod, downloadPdf };
})();
