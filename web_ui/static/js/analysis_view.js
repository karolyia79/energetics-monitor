window.AnalysisViewModule = (() => {
    let initialized = false;
    let navBtnEl = null;
    let viewEl = null;

    const ICON_ANALYSIS = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>`;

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

    function fmtFt(val) {
        if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
        return `${Math.round(Number(val)).toLocaleString("hu-HU")} Ft`;
    }

    const BOUNDARY_LABELS = {
        ground: "Talaj",
        unheated: "Fűtetlen tér",
        heated: "Fűtött tér",
        exterior: "Külső tér",
        auto: "Automatikus",
    };

    function fmtFloorBadge(lvl) {
        const n = Number(lvl);
        if (!Number.isFinite(n) || n === 0) return "Fsz";
        if (n === -1) return "Pince";
        if (n < -1) return `${n}. szint`;
        return `${n}. em.`;
    }

    function getAllTopViews() {
        const workspace = document.getElementById("ha-main-workspace") || document.body;
        return Array.from(workspace.querySelectorAll("[id^='view-']"));
    }

    function hideAnalysisView() {
        if (viewEl) {
            viewEl.style.display = "none";
        }
        if (navBtnEl) {
            navBtnEl.classList.remove("ha-nav-active");
            navBtnEl.classList.add("btn-secondary");
        }
    }

    function showAnalysisView() {
        ensureMounted();
        if (!viewEl) return;

        getAllTopViews().forEach((v) => {
            if (v !== viewEl) {
                v.style.display = "none";
            }
        });

        if (window.DashboardShell && typeof window.DashboardShell.stopPolling === "function") {
            window.DashboardShell.stopPolling();
        }
        if (window.RoiViewModule && typeof window.RoiViewModule.hideRoiView === "function") {
            window.RoiViewModule.hideRoiView();
        }
        if (window.EnergyCostsViewModule && typeof window.EnergyCostsViewModule.hideEnergyCostsView === "function") {
            window.EnergyCostsViewModule.hideEnergyCostsView();
        }
        if (window.ChartsViewModule && typeof window.ChartsViewModule.hideChartsView === "function") {
            window.ChartsViewModule.hideChartsView();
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
        refresh();
    }

    function buildSkeletonHtml() {
        return `
            <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; margin-bottom:16px;">
                <div style="flex:1; min-width:280px;">
                    <h1 style="margin:0; font-size:1.35rem; font-weight:600;">📊 Épületenergetikai Elemzés & Diagnosztika</h1>
                    <div id="an-confidence-sub" style="font-size:0.84rem; color:var(--muted); margin-top:3px;">
                        Mintavételezési és épületfizikai adatok kiértékelése...
                    </div>
                    <div id="an-24h-progress-wrap" style="margin-top:8px; max-width:520px;">
                        <div style="display:flex; justify-content:space-between; font-size:0.76rem; color:var(--muted); margin-bottom:3px;">
                            <span id="an-24h-progress-label">24 órás bázis: 0,0 / 24,0 óra</span>
                            <span id="an-24h-progress-pct">0%</span>
                        </div>
                        <div style="width:100%; height:7px; background:rgba(148,163,184,0.18); border-radius:999px; overflow:hidden;">
                            <div id="an-24h-progress-bar" style="width:0%; height:100%; background:var(--ha-primary, #03a9f4); transition:width 0.3s ease;"></div>
                        </div>
                    </div>
                </div>
                <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                    <span id="an-sample-badge" class="badge" style="padding:6px 12px;">⏳ Betöltés...</span>
                    <button type="button" class="btn btn-secondary" onclick="EnergyCostsViewModule && EnergyCostsViewModule.showEnergyCostsView()">🧾 Energiaköltségek</button>
                    <button type="button" class="btn btn-secondary" onclick="RoiViewModule && RoiViewModule.showRoiView()">💰 Megtérülés</button>
                    <button type="button" class="btn btn-secondary" onclick="window.open('/api/reports/analysis.pdf', '_blank')">📄 PDF Riport</button>
                    <button type="button" id="an-recalc-btn" class="btn" onclick="AnalysisViewModule.refresh(true)">🔄 Újraszámítás</button>
                </div>
            </div>

            <!-- 4 Összesítő KPI Kártya -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(235px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">🏅 Energetikai Besorolás</div>
                    <div id="an-kpi-rating-main" style="font-size:1.65rem; font-weight:700; margin:6px 0 4px 0;">—</div>
                    <div id="an-kpi-rating-sub" style="font-size:0.8rem; color:var(--muted);">Primer energia: — • Burok: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">🧱 Modell vs. Mért Hőveszteség</div>
                    <div id="an-kpi-hwk-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— W/K</div>
                    <div id="an-kpi-hwk-sub" style="font-size:0.8rem; color:var(--muted);">Mért minta: — • Eltérés: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">🔥 Éves Fűtési Hőigény & Költség</div>
                    <div id="an-kpi-heat-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— kWh/év</div>
                    <div id="an-kpi-heat-sub" style="font-size:0.8rem; color:var(--muted);">Fajlagos: — • -15 °C csúcs: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">☀️ Téli PV & Időállandó (τ)</div>
                    <div id="an-kpi-pv-main" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— óra</div>
                    <div id="an-kpi-pv-sub" style="font-size:0.8rem; color:var(--muted);">PV fűtési fedezet: — • Mért önellátás: —</div>
                </div>
            </div>

            <!-- Energetikai Tanúsítvány Skála + Mintavételezési Összesítő -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">🏷️ Energetikai Minősítési Skála (A+++ – I)</h2>
                        <span id="an-heating-mix-badge" class="badge badge-central" style="font-size:0.75rem;">—</span>
                    </div>
                    <div id="an-rating-scale-bar" style="display:flex; flex-direction:column; gap:5px;"></div>
                </div>

                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">📡 Eddigi Mintavételezések Összesítése</h2>
                        <span id="an-sampling-window" style="font-size:0.78rem; color:var(--muted);">—</span>
                    </div>
                    <div id="an-sampling-summary-grid"></div>
                </div>
            </div>

            <div class="card" style="margin-bottom:16px;">
                <h2 style="margin:0 0 10px 0; border:none; padding:0;">🔥 Fűtési Rendszerek Szerinti Energia- és Költségbontás</h2>
                <div style="overflow-x:auto;">
                    <table style="width:100%; border-collapse:collapse; font-size:0.83rem;">
                        <thead>
                            <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                <th style="padding:7px;">Fűtési rendszer</th>
                                <th style="padding:7px;">Arány</th>
                                <th style="padding:7px;">Hasznos hő</th>
                                <th style="padding:7px;">Tüzelő / Villamos igény</th>
                                <th style="padding:7px;">Primer energia</th>
                                <th style="padding:7px;">Hőár</th>
                                <th style="padding:7px;">Éves költség</th>
                            </tr>
                        </thead>
                        <tbody id="an-system-breakdown-tbody"></tbody>
                    </table>
                </div>
            </div>

            <!-- Szerkezeti U-érték Audit + Helyiségek Hőveszteségi Rangsora -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <h2 style="margin:0 0 10px 0; border:none; padding:0;">📐 Épületszerkezeti Audit (KNE Referencia)</h2>
                    <div style="overflow-x:auto;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.83rem;">
                            <thead>
                                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                    <th style="padding:7px;">Szerkezet</th>
                                    <th style="padding:7px;">Jelenlegi U</th>
                                    <th style="padding:7px;">KNE Cél U</th>
                                    <th style="padding:7px;">Hőveszteség</th>
                                    <th style="padding:7px;">Állapot</th>
                                </tr>
                            </thead>
                            <tbody id="an-envelope-tbody"></tbody>
                        </table>
                    </div>
                </div>

                <div class="card" style="margin:0;">
                    <h2 style="margin:0 0 10px 0; border:none; padding:0;">🏠 Helyiségek Hőveszteségi Rangsora</h2>
                    <div id="an-rooms-estimate-note" style="display:none; font-size:0.78rem; padding:7px 10px; border-radius:6px; margin-bottom:10px;"></div>
                    <div style="overflow-x:auto;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.83rem;">
                            <thead>
                                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                    <th style="padding:7px;">Helyiség</th>
                                    <th style="padding:7px;">Fajlagos</th>
                                    <th style="padding:7px;">Össz W/K</th>
                                    <th style="padding:7px;">Arány</th>
                                    <th style="padding:7px;">Fő veszteség</th>
                                </tr>
                            </thead>
                            <tbody id="an-rooms-rank-tbody"></tbody>
                        </table>
                    </div>
                </div>
            </div>

            <!-- Konkrét Fejlesztési és Optimalizálási Javaslatok -->
            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
                    <h2 style="margin:0; border:none; padding:0;">💡 Konkrét Energetikai Javítási és Optimalizálási Javaslatok</h2>
                    <span id="an-rec-count-badge" class="badge">0 javaslat</span>
                </div>
                <div id="an-recommendations-list" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap:12px;"></div>
            </div>
        `;
    }

    function renderRatingScale(rating) {
        const wrap = document.getElementById("an-rating-scale-bar");
        if (!wrap) return;

        const scale = rating.scale || [];
        const activeCode = (rating.overall || {}).code || "";
        const envCode = (rating.envelope_only || {}).code || "";

        wrap.innerHTML = scale.map((tier, idx) => {
            const isOverall = tier.code === activeCode;
            const isEnv = tier.code === envCode;
            const widthPct = Math.min(100, 34 + idx * 5.8);

            let markers = "";
            if (isOverall) {
                markers += `<span class="badge" style="background:#ffffff; color:#0f172a; font-weight:700; font-size:0.72rem; margin-left:8px;">◀ Összesített (${rating.specific_primary_kwh_m2y} kWh/m²év)</span>`;
            }
            if (isEnv && !isOverall) {
                markers += `<span class="badge" style="font-size:0.7rem; margin-left:6px;">◀ Csak burok (${rating.envelope_only_kwh_m2y} kWh/m²év)</span>`;
            }

            return `
                <div style="display:flex; align-items:center; gap:8px;">
                    <div style="width:${widthPct}%; background:${tier.color}; color:${idx >= 4 && idx <= 6 ? "#111827" : "#ffffff"}; font-weight:700; font-size:0.8rem; padding:4px 10px; border-radius:4px; display:flex; justify-content:space-between; align-items:center; ${isOverall ? "outline:2px solid #ffffff; box-shadow:0 0 10px rgba(255,255,255,0.35);" : "opacity:0.85;"}">
                        <span>${esc(tier.code)}</span>
                        <span style="font-size:0.7rem; font-weight:500;">${tier.max_kwh_m2y < 90000 ? "≤ " + tier.max_kwh_m2y : "> 500"}</span>
                    </div>
                    <div style="flex:1; min-width:0;">${markers}</div>
                </div>
            `;
        }).join("");
    }

    function renderSamplingSummary(sampling) {
        const grid = document.getElementById("an-sampling-summary-grid");
        const winEl = document.getElementById("an-sampling-window");
        if (!grid) return;

        if (winEl) {
            winEl.textContent = sampling.first_ts && sampling.last_ts
                ? `${sampling.first_ts.slice(0, 16)} → ${sampling.last_ts.slice(0, 16)}`
                : "Még nincs rögzített idősor";
        }

        const avg = sampling.averages || {};
        const cum = sampling.cumulative_kwh || {};

        grid.innerHTML = `
            <div style="display:grid; grid-template-columns: repeat(2, 1fr); gap:8px; margin-bottom:10px;">
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--ha-border); border-radius:8px; padding:9px;">
                    <div style="font-size:0.74rem; color:var(--muted);">Átlag kinti / benti hőm.</div>
                    <div style="font-size:1.02rem; font-weight:700; margin-top:2px;">
                        ${avg.outdoor_temp !== null && avg.outdoor_temp !== undefined ? avg.outdoor_temp + " °C" : "—"} / ${avg.indoor_temp !== null && avg.indoor_temp !== undefined ? avg.indoor_temp + " °C" : "—"}
                    </div>
                    <div style="font-size:0.72rem; color:var(--muted);">Kinti min/max: ${avg.min_outdoor_temp ?? "—"} / ${avg.max_outdoor_temp ?? "—"} °C</div>
                </div>
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--ha-border); border-radius:8px; padding:9px;">
                    <div style="font-size:0.74rem; color:var(--muted);">Átlag puffer / előremenő</div>
                    <div style="font-size:1.02rem; font-weight:700; margin-top:2px;">
                        ${avg.buffer_temp !== null && avg.buffer_temp !== undefined ? avg.buffer_temp + " °C" : "—"} / ${avg.supply_temp !== null && avg.supply_temp !== undefined ? avg.supply_temp + " °C" : "—"}
                    </div>
                    <div style="font-size:0.72rem; color:var(--muted);">Aktív fűtési ΔT: ${avg.active_water_dt !== null && avg.active_water_dt !== undefined ? avg.active_water_dt + " K" : "—"}</div>
                </div>
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--ha-border); border-radius:8px; padding:9px;">
                    <div style="font-size:0.74rem; color:var(--muted);">Halmozott hőveszteség / fűtés</div>
                    <div style="font-size:1.02rem; font-weight:700; margin-top:2px;">
                        ${fmtNum(cum.heat_loss_kwh, 1, " kWh")} / ${fmtNum(cum.heating_delivered_kwh, 1, " kWh")}
                    </div>
                    <div style="font-size:0.72rem; color:var(--muted);">Átlag veszteség: ${avg.building_loss_kw !== null && avg.building_loss_kw !== undefined ? avg.building_loss_kw + " kW" : "—"}</div>
                </div>
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--ha-border); border-radius:8px; padding:9px;">
                    <div style="font-size:0.74rem; color:var(--muted);">Halmozott PV / Hálózat vételezés</div>
                    <div style="font-size:1.02rem; font-weight:700; margin-top:2px;">
                        ${fmtNum(cum.pv_generated_kwh, 1, " kWh")} / ${fmtNum(cum.grid_import_kwh, 1, " kWh")}
                    </div>
                    <div style="font-size:0.72rem; color:var(--muted);">Átlag akku SoC: ${avg.battery_soc !== null && avg.battery_soc !== undefined ? avg.battery_soc + "%" : "—"}</div>
                </div>
            </div>
            ${(Number(cum.gas_consumed_m3 || 0) > 0 || sampling.gas_meter_used) ? `
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--ha-border); border-radius:8px; padding:9px; margin-bottom:10px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                    <div>
                        <div style="font-size:0.74rem; color:var(--muted);">🔥 Halmozott gázfogyasztás / gázfűtési hő</div>
                        <div style="font-size:0.98rem; font-weight:700; margin-top:2px;">
                            ${fmtNum(cum.gas_consumed_m3, 2, " m³")} / ${fmtNum(cum.gas_thermal_kwh, 1, " kWh")}
                        </div>
                    </div>
                    <div style="font-size:0.72rem; color:var(--muted); text-align:right;">
                        ${sampling.gas_dedup_applied ? "✅ Vízkör + gázóra duplaszámolás kizárva" : "Gázóra integrálva a hőmérlegbe"}
                    </div>
                </div>
            ` : ""}
            <div style="font-size:0.78rem; color:var(--muted);">
                ${esc(sampling.confidence_label || "")} (${sampling.samples_count || 0} minta, ${sampling.days_count || 0} nap)${sampling.thermal_source_label ? ` • Forrás: ${esc(sampling.thermal_source_label)}` : ""}.
            </div>
            ${sampling.measurement_incomplete ? `
                <div style="margin-top:7px; padding:7px 9px; border-radius:6px; font-size:0.76rem; background:rgba(245,158,11,0.12); border:1px solid rgba(245,158,11,0.38); color:#fbbf24;">
                    ⚠️ <strong>Hiányos hőmérés:</strong> ${esc((sampling.measurement_incomplete_reasons || ["nem mért hőforrás"]).join("; "))}. A mért W/K nincs beépítve a tényleges hőveszteségbe.
                </div>
            ` : ""}
            ${sampling.gains_note ? `
                <div style="margin-top:6px; font-size:0.73rem; color:var(--muted); opacity:0.9;">
                    ℹ️ ${esc(sampling.gains_note)}
                </div>
            ` : ""}
        `;
    }

    function renderSystemBreakdown(econ, rat) {
        const bdTbody = document.getElementById("an-system-breakdown-tbody");
        if (!bdTbody) return;

        const rows = (econ && econ.system_breakdown) || [];
        const totalHeatKwh = Math.round(Number((rat && rat.annual_net_heat_kwh) || 0)).toLocaleString("hu-HU");
        const pvUsedKwh = Math.round(Number((econ && econ.pv_used_heating_elec_kwh) || 0)).toLocaleString("hu-HU");
        const heatingPrimaryKwh = Math.round(Number((econ && econ.heating_primary_kwh) || 0)).toLocaleString("hu-HU");
        const gasM3 = Number((econ && econ.gas_heating_m3) || 0);
        const footerInputParts = [];
        if (gasM3 > 0.1) footerInputParts.push(`Gáz: ~${fmtNum(gasM3, 1, " m³")}`);
        footerInputParts.push(`PV fedezet: ${pvUsedKwh} kWh vill.`);
        const footerInputText = footerInputParts.join(" • ");

        bdTbody.innerHTML = rows.map((it) => `
            <tr style="border-bottom:1px solid rgba(148,163,184,0.15);">
                <td style="padding:7px; font-weight:600;">${esc(it.name)}</td>
                <td style="padding:7px; font-weight:700;">${fmtNum(it.share_pct, 1, "%")}</td>
                <td style="padding:7px;">${Math.round(it.heat_kwh || 0).toLocaleString("hu-HU")} kWh/év</td>
                <td style="padding:7px; color:var(--muted);">${esc(it.input_detail)}</td>
                <td style="padding:7px;">${Math.round(it.primary_kwh || 0).toLocaleString("hu-HU")} kWh</td>
                <td style="padding:7px;">${fmtNum(it.unit_price_ft_kwh, 1, " Ft/kWh")}</td>
                <td style="padding:7px; font-weight:700;">${fmtFt(it.annual_cost_ft)}</td>
            </tr>
        `).join("") + `
            <tr style="background:rgba(148,163,184,0.1); font-weight:700;">
                <td style="padding:7px;">ÖSSZESEN (Fűtés)</td>
                <td style="padding:7px;">100%</td>
                <td style="padding:7px;">${totalHeatKwh} kWh/év</td>
                <td style="padding:7px;">${footerInputText}</td>
                <td style="padding:7px;">${heatingPrimaryKwh} kWh</td>
                <td style="padding:7px;">${fmtNum(econ && econ.blended_ft_per_kwh, 1, " Ft/kWh")}</td>
                <td style="padding:7px;">${fmtFt(econ && econ.annual_heating_cost_ft)}</td>
            </tr>
        `;
    }

    function renderEnvelopeAudit(rows) {
        const tbody = document.getElementById("an-envelope-tbody");
        if (!tbody) return;

        tbody.innerHTML = (rows || []).map((r) => {
            let badgeHtml = `<span class="badge">Nincs adat</span>`;
            if (r.status === "good") {
                badgeHtml = `<span class="badge" style="background:rgba(34,197,94,0.18); border-color:rgba(34,197,94,0.5); color:#4ade80;">✅ Megfelelő</span>`;
            } else if (r.status === "moderate") {
                badgeHtml = `<span class="badge" style="background:rgba(245,158,11,0.18); border-color:rgba(245,158,11,0.5); color:#fbbf24;">⚠️ Javítható</span>`;
            } else if (r.status === "poor") {
                badgeHtml = `<span class="badge" style="background:rgba(239,68,68,0.18); border-color:rgba(239,68,68,0.5); color:#f87171;">🔴 Gyenge pont</span>`;
            }

            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.15);">
                    <td style="padding:7px; font-weight:600;">${esc(r.component)}</td>
                    <td style="padding:7px;">${r.actual_u !== null && r.actual_u !== undefined ? `${r.actual_u} W/m²K` : "—"}</td>
                    <td style="padding:7px; color:var(--muted);">${r.target_u !== null && r.target_u !== undefined ? `≤ ${r.target_u} W/m²K` : "—"}</td>
                    <td style="padding:7px;"><strong>${r.h_wk} W/K</strong> <span style="color:var(--muted); font-size:0.76rem;">(${r.share_pct}%)</span></td>
                    <td style="padding:7px;">${badgeHtml}</td>
                </tr>
            `;
        }).join("");
    }

    function renderRoomRanking(rooms, bm = {}) {
        const tbody = document.getElementById("an-rooms-rank-tbody");
        const noteEl = document.getElementById("an-rooms-estimate-note");
        if (!tbody) return;

        if (!rooms || rooms.length === 0) {
            if (noteEl) noteEl.style.display = "none";
            tbody.innerHTML = `<tr><td colspan="5" style="padding:10px; color:var(--muted);">Nincs fűtött helyiség rögzítve.</td></tr>`;
            return;
        }

        const estCount = rooms.filter((r) => Boolean(r.is_estimated)).length;
        const showLevels = Number(bm.heated_floors || 1) > 1 || rooms.some((r) => Number(r.floor_level || 0) !== 0);

        if (noteEl) {
            if (estCount > 0) {
                noteEl.style.display = "block";
                noteEl.style.background = "rgba(245, 158, 11, 0.12)";
                noteEl.style.border = "1px solid rgba(245, 158, 11, 0.35)";
                noteEl.style.color = "#fbbf24";
                noteEl.textContent = `⚠️ Becsült helyiségenkénti értékek (${estCount}/${rooms.length} fűtött helyiségnél hiányzik a pontos külső fal- vagy lábazathossz — a Beállítások → Épület & Helyiségek fülön pontosítható).`;
            } else {
                noteEl.style.display = "block";
                noteEl.style.background = "rgba(34, 197, 94, 0.10)";
                noteEl.style.border = "1px solid rgba(34, 197, 94, 0.32)";
                noteEl.style.color = "#4ade80";
                noteEl.textContent = "✅ Pontos helyiséggeometria: minden fűtött helyiség külső fal- és lábazathossza rögzítve.";
            }
        }

        tbody.innerHTML = rooms.map((r, idx) => {
            const isTop = idx === 0 && r.specific_wk_m2 > 0;
            const lvlBadge = showLevels
                ? `<span class="badge" style="font-size:0.68rem; padding:1px 6px; margin-right:5px;">${esc(fmtFloorBadge(r.floor_level))}</span>`
                : "";

            let estBadge = "";
            if (r.is_estimated) {
                const estParts = [];
                if (r.ext_wall_estimated) estParts.push("külső falhossz");
                if (r.plinth_estimated) estParts.push("lábazathossz");
                const estTip = `Becsült: ${estParts.join(" és ") || "geometria"}`;
                estBadge = ` <span class="badge" title="${esc(estTip)}" style="font-size:0.68rem; padding:1px 6px; margin-left:4px; background:rgba(245,158,11,0.16); border-color:rgba(245,158,11,0.45); color:#fbbf24;">Becsült</span>`;
            }

            const bBelow = BOUNDARY_LABELS[r.below_boundary] || r.below_boundary || "—";
            const bAbove = BOUNDARY_LABELS[r.above_boundary] || r.above_boundary || "—";
            const breakdownTip = `Alul: ${bBelow} • Felül: ${bAbove} • Fal: ${fmtNum(r.h_wall_wk, 1)} W/K, Födém: ${fmtNum(r.h_roof_wk, 1)} W/K, Padló: ${fmtNum(r.h_floor_wk, 1)} W/K, Lábazat: ${fmtNum(r.h_plinth_wk, 1)} W/K`;

            return `
                <tr title="${esc(breakdownTip)}" style="border-bottom:1px solid rgba(148,163,184,0.15);">
                    <td style="padding:7px; font-weight:600;">${lvlBadge}${isTop ? "🔥 " : ""}${esc(r.name)} <span style="color:var(--muted); font-weight:400;">(${r.area_m2} m²)</span>${estBadge}</td>
                    <td style="padding:7px; font-weight:700; ${isTop ? "color:#fb923c;" : ""}">${fmtNum(r.specific_wk_m2, 2, " W/m²K")}</td>
                    <td style="padding:7px;">${fmtNum(r.h_total_wk, 2, " W/K")}</td>
                    <td style="padding:7px; color:var(--muted);">${r.share_pct}%</td>
                    <td style="padding:7px;"><span class="badge" style="font-size:0.73rem;">${esc(r.dominant_loss)}</span></td>
                </tr>
            `;
        }).join("");
    }

    function toggleCardRoiForm(recKey) {
        const el = document.getElementById(`an-roi-form-${recKey}`);
        if (!el) return;
        el.style.display = el.style.display === "none" ? "block" : "none";
    }

    async function saveCardRoi(recKey) {
        const formEl = document.getElementById(`an-roi-form-${recKey}`);
        if (!formEl) return;

        const mat = Number(formEl.querySelector("input[data-field='material']").value) || 0;
        const lab = Number(formEl.querySelector("input[data-field='labor']").value) || 0;
        const sub = Number(formEl.querySelector("input[data-field='subsidy']").value) || 0;
        const label = formEl.getAttribute("data-rec-label") || recKey;

        const res = await fetch("/api/roi/investment", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                rec_key: recKey,
                label: label,
                material_cost_ft: mat,
                labor_cost_ft: lab,
                subsidy_ft: sub,
                note: "",
            }),
        });
        if (res.ok) {
            if (typeof showToast === "function") {
                showToast("✅ Beruházási költség elmentve, megtérülés frissítve.");
            }
            await refresh(false);
        }
    }

    function renderRecommendations(recs) {
        const listEl = document.getElementById("an-recommendations-list");
        const countBadge = document.getElementById("an-rec-count-badge");
        if (!listEl) return;

        if (countBadge) {
            countBadge.textContent = `${(recs || []).length} fejlesztési javaslat`;
        }

        if (!recs || recs.length === 0) {
            listEl.innerHTML = `<div style="color:var(--muted); font-size:0.86rem;">Az épület minden fő energetikai mutatója kiváló tartományban van.</div>`;
            return;
        }

        listEl.innerHTML = recs.map((rec) => {
            let prioBadge = `<span class="badge">Alacsony prioritás</span>`;
            let borderCol = "var(--border)";
            if (rec.priority === "high") {
                prioBadge = `<span class="badge" style="background:rgba(239,68,68,0.18); border-color:rgba(239,68,68,0.55); color:#f87171;">🔴 Magas hatás</span>`;
                borderCol = "rgba(239,68,68,0.4)";
            } else if (rec.priority === "medium") {
                prioBadge = `<span class="badge" style="background:rgba(245,158,11,0.18); border-color:rgba(245,158,11,0.55); color:#fbbf24;">🟠 Közepes hatás</span>`;
                borderCol = "rgba(245,158,11,0.35)";
            }

            const roi = rec.roi || {};
            const annualFt = Number(rec.annual_saving_ft || 0);
            const netCost = Number(roi.net_cost_ft || 0);
            const payback = roi.payback_years;
            const tenY = roi.ten_year_net_ft;
            const safeKey = esc(rec.rec_key || "");

            let roiBlockHtml = "";
            if (rec.investable && rec.rec_key) {
                let roiSummary = "";
                if (netCost > 0 && payback !== null && payback !== undefined) {
                    const pCol = payback <= 5 ? "#4ade80" : (payback <= 10 ? "#fbbf24" : "#f87171");
                    roiSummary = `
                        <div style="font-size:0.78rem; margin-top:4px; color:var(--text);">
                            Beruházás: <strong>${fmtFt(netCost)}</strong>
                            • Megtérülés: <strong style="color:${pCol};">${Number(payback).toFixed(1)} év</strong>
                            ${tenY !== null && tenY !== undefined ? `• 10 év nettó: <strong>${tenY >= 0 ? "+" : ""}${fmtFt(tenY)}</strong>` : ""}
                        </div>
                    `;
                } else {
                    roiSummary = `<div style="font-size:0.75rem; margin-top:3px; color:var(--muted);">Megtérüléshez add meg a várható anyag/munkadíjat.</div>`;
                }

                roiBlockHtml = `
                    ${roiSummary}
                    <div style="display:flex; gap:6px; flex-wrap:wrap; margin-top:7px;">
                        <button type="button" class="btn btn-secondary" style="padding:4px 9px; font-size:0.74rem;" onclick="AnalysisViewModule.toggleCardRoiForm('${safeKey}')">
                            ✏️ ${netCost > 0 ? "Ár módosítása" : "Beruházási ár megadása"}
                        </button>
                        <button type="button" class="btn btn-secondary" style="padding:4px 9px; font-size:0.74rem;" onclick="RoiViewModule && RoiViewModule.showRoiView('${safeKey}')">
                            💰 Megtérülés oldal
                        </button>
                    </div>
                    <div id="an-roi-form-${safeKey}" data-rec-label="${esc(rec.title)}" style="display:none; margin-top:8px; padding:9px; border-radius:8px; background:rgba(15,23,42,0.45); border:1px solid var(--border);">
                        <div style="display:grid; grid-template-columns: repeat(3, 1fr); gap:6px; margin-bottom:7px;">
                            <div>
                                <label style="font-size:0.7rem; color:var(--muted);">Anyagár (Ft)</label>
                                <input type="number" min="0" step="5000" data-field="material" value="${roi.material_cost_ft || 0}" style="width:100%; padding:4px 6px; font-size:0.78rem;">
                            </div>
                            <div>
                                <label style="font-size:0.7rem; color:var(--muted);">Munkadíj (Ft)</label>
                                <input type="number" min="0" step="5000" data-field="labor" value="${roi.labor_cost_ft || 0}" style="width:100%; padding:4px 6px; font-size:0.78rem;">
                            </div>
                            <div>
                                <label style="font-size:0.7rem; color:var(--muted);">Támogatás (Ft)</label>
                                <input type="number" min="0" step="5000" data-field="subsidy" value="${roi.subsidy_ft || 0}" style="width:100%; padding:4px 6px; font-size:0.78rem;">
                            </div>
                        </div>
                        <button type="button" class="btn" style="padding:4px 10px; font-size:0.75rem;" onclick="AnalysisViewModule.saveCardRoi('${safeKey}')">💾 Mentés & Megtérülés</button>
                    </div>
                `;
            }

            return `
                <div style="background:var(--ha-bg-subpanel); border:1px solid ${borderCol}; border-radius:10px; padding:13px; display:flex; flex-direction:column; justify-content:space-between; gap:8px;">
                    <div>
                        <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:6px;">
                            <span style="font-size:0.76rem; font-weight:600; color:var(--accent);">${esc(rec.category)}</span>
                            ${prioBadge}
                        </div>
                        <div style="font-size:0.98rem; font-weight:700; margin-bottom:5px;">${esc(rec.title)}</div>
                        <div style="font-size:0.81rem; color:var(--muted); margin-bottom:6px;">${esc(rec.problem)}</div>
                        <div style="font-size:0.82rem;"><strong>Javasolt lépés:</strong> ${esc(rec.action)}</div>
                    </div>
                    <div style="padding-top:7px; border-top:1px dashed var(--border);">
                        <div style="font-size:0.8rem; font-weight:600; color:#4ade80;">
                            💰 ${esc(rec.saving_label)}${annualFt > 0 ? ` • ~${fmtFt(annualFt)}/év` : ""}
                        </div>
                        ${roiBlockHtml}
                    </div>
                </div>
            `;
        }).join("");
    }

    async function refresh(manualClick = false) {
        ensureMounted();
        if (!viewEl) return;

        const btn = document.getElementById("an-recalc-btn");
        if (btn) {
            btn.disabled = true;
            btn.textContent = "⏳ Számítás...";
        }

        try {
            const res = await fetch(`/api/analysis?recalc=1&_t=${Date.now()}`, {
                cache: "no-store",
            });
            if (!res.ok) return;
            const d = await res.json();

            const rat = d.rating || {};
            const econ = d.economics || rat.economics || {};
            const ov = rat.overall || {};
            const env = rat.envelope_only || {};
            const bm = d.building_metrics || {};
            const smp = d.sampling || {};
            const cum = smp.cumulative_kwh || {};

            const floorsLabel = bm.heated_floors ? ` • ${bm.heated_floors} fűtött szint` : "";
            document.getElementById("an-confidence-sub").textContent =
                `${smp.confidence_label || ""} • Fűtött terület: ${bm.heated_area_m2 || 0} m² (${bm.heated_volume_m3 || 0} m³)${floorsLabel}`;

            const sampleBadge = document.getElementById("an-sample-badge");
            if (sampleBadge) {
                sampleBadge.textContent = `📡 ${smp.samples_count || 0} minta (${smp.days_count || 0} nap)`;
            }

            const hrsSampled = Number(smp.hours_sampled || 0);
            const minHrs = Number(smp.min_sampling_hours || 24);
            const pct24 = Number(smp.progress_24h_pct || 0);
            const met24 = Boolean(smp.min_24h_met);
            const progLabel = document.getElementById("an-24h-progress-label");
            const progPct = document.getElementById("an-24h-progress-pct");
            const progBar = document.getElementById("an-24h-progress-bar");
            if (progLabel) {
                progLabel.textContent = met24
                    ? `24 órás minimum teljesítve (${hrsSampled.toFixed(1)} / ${minHrs.toFixed(1)} óra)`
                    : `24 órás bázis: ${hrsSampled.toFixed(1)} / ${minHrs.toFixed(1)} óra (még ~${Number(smp.hours_remaining_24h || 24).toFixed(1)} óra)`;
            }
            if (progPct) progPct.textContent = `${pct24}%`;
            if (progBar) {
                progBar.style.width = `${Math.min(100, Math.max(0, pct24))}%`;
                progBar.style.background = met24 ? "#22c55e" : "var(--ha-primary, #03a9f4)";
            }

            const rMain = document.getElementById("an-kpi-rating-main");
            if (rMain) {
                rMain.innerHTML = `<span style="display:inline-block; padding:2px 12px; border-radius:6px; background:${ov.color || "#03a9f4"}; color:#ffffff;">${esc(ov.code || "—")}</span> <span style="font-size:0.95rem; font-weight:500;">${esc(ov.label || "")}</span>`;
            }
            document.getElementById("an-kpi-rating-sub").textContent =
                `Primer: ${rat.specific_primary_kwh_m2y ?? "—"} kWh/m²év • Csak burok: ${env.code || "—"} (${rat.envelope_only_kwh_m2y ?? "—"} kWh/m²év)`;

            const devStr = smp.model_deviation_pct !== null && smp.model_deviation_pct !== undefined
                ? `${smp.model_deviation_pct >= 0 ? "+" : ""}${smp.model_deviation_pct}%`
                : "—";
            let measStr = "24h összefüggő gyűjtés alatt";
            if (smp.measurement_incomplete) {
                measStr = "Hiányos mérés (nem beépítve)";
            } else if (smp.measured_h_wk !== null && smp.measured_h_wk !== undefined) {
                const srcTag = smp.thermal_estimated ? " (becsült COP)" : (smp.gas_meter_used ? " (gázóra)" : "");
                measStr = `${smp.measured_h_wk} W/K${srcTag}`;
            }
            document.getElementById("an-kpi-hwk-main").textContent = `${fmtNum(bm.h_effective_wk, 1, " W/K")} (${fmtNum(bm.specific_wk_m2, 2, " W/m²K")})`;
            document.getElementById("an-kpi-hwk-sub").textContent = smp.measurement_incomplete
                ? `Modell: ${bm.h_model_wk ?? "—"} W/K • Mért: ${measStr}`
                : `Modell: ${bm.h_model_wk ?? "—"} W/K • Mért: ${measStr} (eltérés: ${devStr})`;

            document.getElementById("an-kpi-heat-main").textContent = `${Math.round(rat.annual_net_heat_kwh || 0).toLocaleString("hu-HU")} kWh/év`;
            const costStr = econ.annual_heating_cost_ft ? ` • ~${fmtFt(econ.annual_heating_cost_ft)}/év` : "";
            document.getElementById("an-kpi-heat-sub").textContent =
                `Fajlagos: ${rat.specific_net_heat_kwh_m2y ?? "—"} kWh/m²év • -15 °C: ${fmtNum(bm.design_loss_kw, 2, " kW")}${costStr}`;

            document.getElementById("an-kpi-pv-main").textContent = `${fmtNum(bm.building_time_constant_h, 1, " óra")} (τ)`;
            const selfStr = cum.self_sufficiency_pct !== null && cum.self_sufficiency_pct !== undefined
                ? `${cum.self_sufficiency_pct}%`
                : "—";
            document.getElementById("an-kpi-pv-sub").textContent =
                `PV fűtési fedezet (${econ.pv_mode_label || "Bruttó"}): ${Math.round(econ.pv_used_heating_elec_kwh || 0).toLocaleString("hu-HU")} kWh vill. • Önellátás: ${selfStr}`;

            const mixBadge = document.getElementById("an-heating-mix-badge");
            if (mixBadge) {
                mixBadge.textContent = rat.heating_mix_label || "Fűtési rendszer";
            }

            renderRatingScale(rat);
            renderSamplingSummary(smp);
            renderSystemBreakdown(econ, rat);
            renderEnvelopeAudit(d.envelope_audit || []);
            renderRoomRanking(d.room_ranking || [], bm);
            renderRecommendations(d.recommendations || []);

            if (manualClick && typeof showToast === "function") {
                showToast("✅ Elemzés újraszámítva a legfrissebb épület- és áradatokból.");
            }
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = "🔄 Újraszámítás";
            }
        }
    }

    function ensureMounted() {
        if (initialized && viewEl && navBtnEl) return;

        const sidebarNav = document.getElementById("ha-sidebar-nav");
        const workspace = document.getElementById("ha-main-workspace");
        if (!sidebarNav || !workspace) return;

        initialized = true;

        viewEl = document.getElementById("view-analysis");
        if (!viewEl) {
            viewEl = document.createElement("div");
            viewEl.id = "view-analysis";
            viewEl.style.display = "none";
            viewEl.innerHTML = buildSkeletonHtml();
            workspace.appendChild(viewEl);
        }

        navBtnEl = document.getElementById("nav-btn-analysis");
        if (!navBtnEl) {
            navBtnEl = document.createElement("button");
            navBtnEl.type = "button";
            navBtnEl.id = "nav-btn-analysis";
            navBtnEl.className = "btn btn-secondary";
            navBtnEl.dataset.haViewKey = "analysis";
            navBtnEl.innerHTML = `<span class="ha-nav-icon">${ICON_ANALYSIS}</span><span>Elemzés</span>`;
            navBtnEl.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                showAnalysisView();
            });

            const navChildren = Array.from(sidebarNav.children);
            const dashBtn = navChildren.find((b) => (b.dataset.haViewKey || "") === "dashboard") || navChildren[0];
            if (dashBtn && dashBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, dashBtn.nextSibling);
            } else {
                sidebarNav.appendChild(navBtnEl);
            }

            sidebarNav.addEventListener("click", (e) => {
                const clicked = e.target.closest("button, a");
                if (clicked && clicked !== navBtnEl) {
                    hideAnalysisView();
                }
            });
        }
    }

    function init() {
        ensureMounted();
        if (!navBtnEl) {
            setTimeout(ensureMounted, 150);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        setTimeout(init, 50);
    }

    return { showAnalysisView, hideAnalysisView, refresh, toggleCardRoiForm, saveCardRoi };
})();