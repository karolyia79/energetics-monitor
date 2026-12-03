window.EnergyCostsViewModule = (() => {
    let initialized = false;
    let navBtnEl = null;
    let viewEl = null;
    let activeSubTab = "monitor"; // monitor | report | settings
    let reportGranularity = "monthly"; // daily | weekly | monthly | yearly
    let lastSummary = null;
    let lastReport = null;
    let readingsFilter = "all";

    const ICON_COSTS = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/><line x1="6" y1="15" x2="10" y2="15"/></svg>`;

    const UTILITY_LABELS = {
        gas: { label: "Földgáz", icon: "🔥", unit: "m³" },
        elec: { label: "Villany (bejövő)", icon: "⚡", unit: "kWh" },
        elec_export: { label: "Villany (kimenő / PV)", icon: "☀️", unit: "kWh" },
        water: { label: "Víz", icon: "💧", unit: "m³" },
        sewage: { label: "Szennyvíz", icon: "🚰", unit: "m³" },
    };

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
        const n = Number(val);
        return `${n.toLocaleString("hu-HU", { minimumFractionDigits: digits, maximumFractionDigits: digits })}${suffix}`;
    }

    function fmtFt(val) {
        if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
        return `${Math.round(Number(val)).toLocaleString("hu-HU")} Ft`;
    }

    function todayIso() {
        const d = new Date();
        const y = d.getFullYear();
        const m = String(d.getMonth() + 1).padStart(2, "0");
        const day = String(d.getDate()).padStart(2, "0");
        return `${y}-${m}-${day}`;
    }

    function getAllTopViews() {
        const workspace = document.getElementById("ha-main-workspace") || document.body;
        return Array.from(workspace.querySelectorAll("[id^='view-']"));
    }

    function hideEnergyCostsView() {
        if (viewEl) viewEl.style.display = "none";
        if (navBtnEl) {
            navBtnEl.classList.remove("ha-nav-active");
            navBtnEl.classList.add("btn-secondary");
        }
    }

    async function showEnergyCostsView(focusUtility = "", focusMode = "") {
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

        if (focusMode === "dictation") {
            switchSubTab("monitor", false);
        } else if (focusMode === "report") {
            switchSubTab("report", false);
        } else if (focusMode === "settings") {
            switchSubTab("settings", false);
        }

        await refresh();

        if (focusMode === "dictation") {
            const utSel = document.getElementById("ec-read-type");
            if (utSel && focusUtility && UTILITY_LABELS[focusUtility]) {
                utSel.value = focusUtility;
                onReadingTypeChange();
            }
            const card = document.getElementById("ec-reading-card");
            if (card) {
                setTimeout(() => {
                    card.scrollIntoView({ behavior: "smooth", block: "start" });
                    const valInp = document.getElementById("ec-read-value");
                    if (valInp) valInp.focus();
                }, 120);
            }
        }
    }

    function switchSubTab(tab, triggerLoad = true) {
        activeSubTab = ["monitor", "report", "settings"].includes(tab) ? tab : "monitor";
        ["monitor", "report", "settings"].forEach((t) => {
            const panel = document.getElementById(`ec-subtab-${t}`);
            const btn = document.getElementById(`ec-subbtn-${t}`);
            if (panel) panel.style.display = (t === activeSubTab) ? "block" : "none";
            if (btn) btn.classList.toggle("active", t === activeSubTab);
        });
        if (triggerLoad && activeSubTab === "report") {
            refreshReport(reportGranularity);
        }
    }

    function buildSkeletonHtml() {
        return `
            <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; margin-bottom:14px;">
                <div>
                    <h1 style="margin:0; font-size:1.35rem; font-weight:600;">🧾 Energiaköltségek & Rezsi Monitor</h1>
                    <div id="ec-subtitle" style="font-size:0.84rem; color:var(--muted); margin-top:3px;">
                        Hibrid mérőóra-követés (kézi + HA), napelemes kimenő óra, önálló szennyvíz és magyar sávos rezsikeretek.
                    </div>
                </div>
                <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                    <button type="button" class="btn btn-secondary" onclick="EnergyCostsViewModule.downloadReportPdf()">📄 Kimutatás PDF</button>
                    <button type="button" id="ec-refresh-btn" class="btn" onclick="EnergyCostsViewModule.refresh()">🔄 Frissítés</button>
                </div>
            </div>

            <div class="sub-tabs" style="margin-bottom:16px;">
                <button type="button" id="ec-subbtn-monitor" class="sub-tab-btn active" onclick="EnergyCostsViewModule.switchSubTab('monitor')">📊 Rezsi Monitor & Óraállások</button>
                <button type="button" id="ec-subbtn-report" class="sub-tab-btn" onclick="EnergyCostsViewModule.switchSubTab('report')">📈 Kimutatás (Szöveg, Diagram, PDF)</button>
                <button type="button" id="ec-subbtn-settings" class="sub-tab-btn" onclick="EnergyCostsViewModule.switchSubTab('settings')">⚙️ Díjak & Keretek Beállítása</button>
            </div>

            <!-- ==================== 1. FÜL: REZSI MONITOR ==================== -->
            <div id="ec-subtab-monitor">
                <div id="ec-dictation-alert-box" style="display:none; margin-bottom:14px; padding:11px 14px; border-radius:8px; background:rgba(249,115,22,0.14); border:1px solid rgba(249,115,22,0.48); color:#fb923c; font-size:0.85rem;"></div>

                <!-- Összesítő KPI sáv -->
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap:12px; margin-bottom:16px;">
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">📅 Elszámolási év</div>
                        <div id="ec-kpi-period" style="font-size:1.05rem; font-weight:700; margin:5px 0 3px 0;">—</div>
                        <div id="ec-kpi-period-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">💰 Összesített rezsi (eddig)</div>
                        <div id="ec-kpi-grand-total" style="font-size:1.35rem; font-weight:700; color:var(--accent); margin:4px 0 2px 0;">—</div>
                        <div id="ec-kpi-monthly-avg" style="font-size:0.76rem; color:var(--muted);">Havi átlag: —</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">🔥 Fűtés (Gáz + Tűzifa)</div>
                        <div id="ec-kpi-heating-cost" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-kpi-heating-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">⚡ Villany & 💧 Víz/Szennyvíz</div>
                        <div id="ec-kpi-other-cost" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-kpi-other-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                </div>

                <!-- Közmű kártyák -->
                <div id="ec-utility-cards" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap:14px; margin-bottom:16px;"></div>

                <!-- Hibrid óraállás rögzítő + Tűzifa napló -->
                <div class="grid-2" style="gap:14px; align-items:start;">
                    <div class="card" id="ec-reading-card" style="margin:0;">
                        <h2 style="margin-top:0;">📝 Hibrid Mérőóra-állás Rögzítése</h2>
                        <p style="font-size:0.8rem; color:var(--muted); margin:-4px 0 12px 0;">
                            Rögzítsd a havi diktálást vagy <strong>korábbi hónapok óraállásait</strong> is (akkor is, ha most már HA entitással mérsz). A rendszer a HA indulása előtti kézi állásokat automatikusan összefűzi a HA méréssel.
                        </p>
                        <div class="form-row" style="margin-bottom:10px;">
                            <div class="field" style="min-width:170px;">
                                <label for="ec-read-type">Közmű / Mérőóra</label>
                                <select id="ec-read-type" onchange="EnergyCostsViewModule.onReadingTypeChange()">
                                    <option value="gas">🔥 Földgáz (m³)</option>
                                    <option value="elec">⚡ Villany – Bejövő (kWh)</option>
                                    <option value="elec_export">☀️ Villany – Kimenő / PV (kWh)</option>
                                    <option value="water">💧 Víz (m³)</option>
                                    <option value="sewage">🚰 Szennyvíz (m³)</option>
                                </select>
                            </div>
                            <div class="field" style="max-width:150px;">
                                <label for="ec-read-date">Leolvasás dátuma</label>
                                <input type="date" id="ec-read-date" value="${todayIso()}">
                            </div>
                            <div class="field" style="max-width:140px;">
                                <label for="ec-read-value" id="ec-read-val-label">Óraállás (m³)</label>
                                <input type="number" step="0.001" min="0" id="ec-read-value" placeholder="pl. 12450.5">
                            </div>
                        </div>
                        <div class="form-row" style="margin-bottom:12px;">
                            <div class="field">
                                <label for="ec-read-note">Megjegyzés (opcionális)</label>
                                <input type="text" id="ec-read-note" placeholder="pl. Havi diktálás / Induló állás">
                            </div>
                            <label style="display:inline-flex; align-items:center; gap:6px; font-size:0.8rem; cursor:pointer; padding-bottom:8px;">
                                <input type="checkbox" id="ec-read-reset" style="width:auto;">
                                <span>Óracsere (új bázis)</span>
                            </label>
                            <button type="button" class="btn" onclick="EnergyCostsViewModule.submitMeterReading()">+ Óraállás mentése</button>
                        </div>

                        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin:12px 0 8px 0; border-top:1px solid var(--border); padding-top:10px;">
                            <strong style="font-size:0.84rem;">Rögzített óraállások</strong>
                            <select id="ec-read-filter" onchange="EnergyCostsViewModule.setReadingsFilter(this.value)" style="padding:4px 8px; font-size:0.78rem;">
                                <option value="all">Összes mérőóra</option>
                                <option value="gas">🔥 Földgáz</option>
                                <option value="elec">⚡ Villany (bejövő)</option>
                                <option value="elec_export">☀️ Villany (kimenő PV)</option>
                                <option value="water">💧 Víz</option>
                                <option value="sewage">🚰 Szennyvíz</option>
                            </select>
                        </div>
                        <div style="max-height:300px; overflow-y:auto;">
                            <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                                <thead>
                                    <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                        <th style="padding:5px;">Dátum</th>
                                        <th style="padding:5px;">Mérő</th>
                                        <th style="padding:5px;">Állás</th>
                                        <th style="padding:5px;">Forrás / Megj.</th>
                                        <th style="padding:5px;"></th>
                                    </tr>
                                </thead>
                                <tbody id="ec-readings-tbody"></tbody>
                            </table>
                        </div>
                    </div>

                    <div class="card" style="margin:0;">
                        <h2 style="margin-top:0;">🪵 Tűzifa Felhasználás / Vásárlás Napló</h2>
                        <p style="font-size:0.8rem; color:var(--muted); margin:-4px 0 12px 0;">
                            Rögzítsd a felhasznált vagy betárolt tűzifát mázsában (q), kg-ban, ömlesztett m³-ben vagy erdei m³-ben.
                        </p>
                        <div class="form-row" style="margin-bottom:10px;">
                            <div class="field" style="max-width:145px;">
                                <label for="ec-wood-date">Dátum</label>
                                <input type="date" id="ec-wood-date" value="${todayIso()}">
                            </div>
                            <div class="field" style="max-width:110px;">
                                <label for="ec-wood-amount">Mennyiség</label>
                                <input type="number" step="0.1" min="0.01" id="ec-wood-amount" placeholder="pl. 10">
                            </div>
                            <div class="field" style="max-width:130px;">
                                <label for="ec-wood-unit">Egység</label>
                                <select id="ec-wood-unit">
                                    <option value="q">Mázsa (q)</option>
                                    <option value="kg">Kilogramm (kg)</option>
                                    <option value="m3">Ömlesztett m³</option>
                                    <option value="erdei_m3">Erdei m³</option>
                                </select>
                            </div>
                            <div class="field" style="max-width:130px;">
                                <label for="ec-wood-cost">Összeg Ft (opc.)</label>
                                <input type="number" step="100" min="0" id="ec-wood-cost" placeholder="auto">
                            </div>
                        </div>
                        <div class="form-row" style="margin-bottom:12px;">
                            <div class="field">
                                <label for="ec-wood-note">Megjegyzés</label>
                                <input type="text" id="ec-wood-note" placeholder="pl. Száraz akác / tölgy">
                            </div>
                            <button type="button" class="btn" onclick="EnergyCostsViewModule.submitWoodLog()">+ Tűzifa rögzítése</button>
                        </div>

                        <div style="max-height:300px; overflow-y:auto; border-top:1px solid var(--border); padding-top:10px;">
                            <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                                <thead>
                                    <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                        <th style="padding:5px;">Dátum</th>
                                        <th style="padding:5px;">Mennyiség</th>
                                        <th style="padding:5px;">Költség</th>
                                        <th style="padding:5px;">Megjegyzés</th>
                                        <th style="padding:5px;"></th>
                                    </tr>
                                </thead>
                                <tbody id="ec-wood-tbody"></tbody>
                            </table>
                        </div>
                    </div>
                </div>
            </div>

            <!-- ==================== 2. FÜL: KIMUTATÁS ==================== -->
            <div id="ec-subtab-report" style="display:none;">
                <div class="card" style="margin-bottom:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
                        <div>
                            <h2 style="margin:0; border:none; padding:0;">📈 Részletes Rezsi Kimutatás</h2>
                            <div id="ec-rep-subtitle" style="font-size:0.82rem; color:var(--muted); margin-top:3px;">
                                Válaszd ki a bontást (napi, heti, havi, éves) a szöveges értékeléshez, diagramokhoz és PDF generáláshoz.
                            </div>
                        </div>
                        <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                            <div style="display:inline-flex; gap:4px; background:var(--ha-bg-subpanel); border:1px solid var(--border); padding:3px; border-radius:8px;">
                                <button type="button" class="btn btn-secondary" data-ec-gran="daily" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('daily')">Napi</button>
                                <button type="button" class="btn btn-secondary" data-ec-gran="weekly" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('weekly')">Heti</button>
                                <button type="button" class="btn" data-ec-gran="monthly" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('monthly')">Havi</button>
                                <button type="button" class="btn btn-secondary" data-ec-gran="yearly" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('yearly')">Éves</button>
                            </div>
                            <button type="button" class="btn" onclick="EnergyCostsViewModule.downloadReportPdf()">📄 PDF Letöltése</button>
                        </div>
                    </div>
                </div>

                <!-- 4 Kimutatás KPI -->
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap:12px; margin-bottom:14px;">
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">💰 Összesített költség</div>
                        <div id="ec-rep-kpi-total" style="font-size:1.35rem; font-weight:700; color:var(--accent); margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-avg" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">🔥 Földgáz & 🪵 Tűzifa</div>
                        <div id="ec-rep-kpi-heat" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-heat-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">⚡ Villamos energia</div>
                        <div id="ec-rep-kpi-elec" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-elec-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);">💧 Víz & 🚰 Szennyvíz</div>
                        <div id="ec-rep-kpi-water" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-water-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                </div>

                <!-- Szöveges kiértékelés -->
                <div class="card" style="margin-bottom:14px; border-left:3px solid var(--accent);">
                    <h2 style="margin-top:0;">📝 Szöveges kiértékelés</h2>
                    <div id="ec-rep-narrative" style="font-size:0.86rem; line-height:1.58; color:var(--text);">Betöltés...</div>
                    <div id="ec-rep-highlights" style="display:flex; flex-wrap:wrap; gap:6px; margin-top:10px;"></div>
                </div>

                <!-- SVG Diagramok -->
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap:14px; margin-bottom:14px;">
                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:0.98rem;">💰 Költségek alakulása közművenként (Ft)</h2>
                            <div style="font-size:0.73rem; color:var(--muted);">
                                <span style="color:#f97316;">■</span> Gáz &nbsp;
                                <span style="color:#38bdf8;">■</span> Villany &nbsp;
                                <span style="color:#22c55e;">■</span> Fa &nbsp;
                                <span style="color:#60a5fa;">■</span> Víz &nbsp;
                                <span style="color:#14b8a6;">■</span> Szennyvíz
                            </div>
                        </div>
                        <div id="ec-rep-svg-costs" style="width:100%; min-height:220px;"></div>
                    </div>

                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:0.98rem;">⚡ Villamos energia: Bejövő vs. Kimenő PV (kWh)</h2>
                            <div style="font-size:0.73rem; color:var(--muted);">
                                <span style="color:#38bdf8;">■</span> Bejövő (vételezett) &nbsp;
                                <span style="color:#22c55e;">■</span> Kimenő (PV export)
                            </div>
                        </div>
                        <div id="ec-rep-svg-elec" style="width:100%; min-height:220px;"></div>
                    </div>
                </div>

                <div class="card" style="margin-bottom:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                        <h2 style="margin:0; border:none; padding:0; font-size:0.98rem;">💧 Térfogat alapú közművek (Gáz, Víz, Szennyvíz — m³)</h2>
                        <div style="font-size:0.73rem; color:var(--muted);">
                            <span style="color:#f97316;">■</span> Földgáz &nbsp;
                            <span style="color:#60a5fa;">■</span> Víz &nbsp;
                            <span style="color:#14b8a6;">■</span> Szennyvíz
                        </div>
                    </div>
                    <div id="ec-rep-svg-vol" style="width:100%; min-height:210px;"></div>
                </div>

                <!-- Részletes Kimutatás táblázat -->
                <div class="card">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">📋 Részletes Idősor Táblázat</h2>
                        <button type="button" class="btn btn-secondary" style="padding:5px 11px; font-size:0.78rem;" onclick="EnergyCostsViewModule.downloadReportPdf()">📄 Aktuális bontás PDF-be</button>
                    </div>
                    <div style="overflow-x:auto;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                            <thead>
                                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                    <th style="padding:7px;">Időszak</th>
                                    <th style="padding:7px;">Földgáz</th>
                                    <th style="padding:7px;">Villany be / ki</th>
                                    <th style="padding:7px;">Villany Ft</th>
                                    <th style="padding:7px;">Tűzifa</th>
                                    <th style="padding:7px;">Víz</th>
                                    <th style="padding:7px;">Szennyvíz</th>
                                    <th style="padding:7px;">Összesen</th>
                                    <th style="padding:7px;">Forrás</th>
                                </tr>
                            </thead>
                            <tbody id="ec-rep-table-tbody"></tbody>
                        </table>
                    </div>
                </div>
            </div>

            <!-- ==================== 3. FÜL: BEÁLLÍTÁSOK ==================== -->
            <div id="ec-subtab-settings" style="display:none;">
                <div class="card">
                    <h2>📅 Elszámolási év & Sávos árazás</h2>
                    <div class="grid-3-eq">
                        <div class="field">
                            <label for="ec-set-bp-month">Elszámolási év kezdő hónapja</label>
                            <input type="number" id="ec-set-bp-month" min="1" max="12" value="8">
                        </div>
                        <div class="field">
                            <label for="ec-set-bp-day">Kezdő napja</label>
                            <input type="number" id="ec-set-bp-day" min="1" max="31" value="1">
                        </div>
                        <div class="field" style="justify-content:flex-end;">
                            <label style="display:inline-flex; align-items:center; gap:8px; cursor:pointer; font-size:0.88rem; color:var(--text); padding:8px 0;">
                                <input type="checkbox" id="ec-set-tiered" checked style="width:auto;">
                                <span>Magyar sávos (rezsicsökkentett) árazás aktív</span>
                            </label>
                        </div>
                    </div>
                </div>

                <!-- Földgáz beállítások -->
                <div class="card">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">🔥 Földgáz díjak, keret & fűtőérték</h2>
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600;">
                            <input type="checkbox" id="ec-set-gas-en" checked style="width:auto;"> Aktív
                        </label>
                    </div>
                    <div class="grid-4" style="margin-bottom:10px;">
                        <div class="field">
                            <label for="ec-set-gas-src">Forrásmód</label>
                            <select id="ec-set-gas-src">
                                <option value="hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha">Csak HA</option>
                                <option value="manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-p1">1. sáv / alap ár (Ft/m³)</label>
                            <input type="number" step="0.1" id="ec-set-gas-p1" value="102">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-p2">2. sáv / piaci ár (Ft/m³)</label>
                            <input type="number" step="0.1" id="ec-set-gas-p2" value="747">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-fixed">Havi alapdíj (Ft/hó)</label>
                            <input type="number" step="1" id="ec-set-gas-fixed" value="975">
                        </div>
                    </div>
                    <div class="grid-4" style="margin-bottom:10px;">
                        <div class="field">
                            <label for="ec-set-gas-limit">Éves keret (MJ)</label>
                            <input type="number" step="1" id="ec-set-gas-limit" value="63645">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-children">Nagycsaládos gyermekek (db)</label>
                            <input type="number" min="0" max="15" id="ec-set-gas-children" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-pre">Mérés előtti felhasználás</label>
                            <input type="number" step="0.1" min="0" id="ec-set-gas-pre" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-pre-unit">Előzetes egység</label>
                            <select id="ec-set-gas-pre-unit">
                                <option value="m3">m³</option>
                                <option value="mj">MJ</option>
                            </select>
                        </div>
                    </div>
                    <div class="grid-4">
                        <div class="field">
                            <label for="ec-set-gas-mj">Fűtőérték (MJ/m³)</label>
                            <input type="number" step="0.1" id="ec-set-gas-mj" value="34.0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-eff">Gázkazán hatásfok (%)</label>
                            <input type="number" step="0.5" id="ec-set-gas-eff" value="92.0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-nonheat">Nem fűtési gáz (m³/nap)</label>
                            <input type="number" step="0.05" min="0" id="ec-set-gas-nonheat" value="0">
                        </div>
                        <div class="field" style="justify-content:flex-end;">
                            <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; padding:8px 0;">
                                <input type="checkbox" id="ec-set-gas-tier" checked style="width:auto;"> Gáz sávos keret aktív
                            </label>
                        </div>
                    </div>
                </div>

                <!-- Villamos energia + Kimenő PV beállítások -->
                <div class="card">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">⚡ Villamos energia & ☀️ Kimenő PV óra</h2>
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600;">
                            <input type="checkbox" id="ec-set-elec-en" checked style="width:auto;"> Aktív
                        </label>
                    </div>
                    <div class="grid-4" style="margin-bottom:10px;">
                        <div class="field">
                            <label for="ec-set-elec-src">Bejövő forrásmód</label>
                            <select id="ec-set-elec-src">
                                <option value="hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha">Csak HA</option>
                                <option value="manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-p1">1. sáv / alap ár (Ft/kWh)</label>
                            <input type="number" step="0.1" id="ec-set-elec-p1" value="36.9">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-p2">2. sáv / piaci ár (Ft/kWh)</label>
                            <input type="number" step="0.1" id="ec-set-elec-p2" value="70.1">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-limit">Éves keret (kWh)</label>
                            <input type="number" step="1" id="ec-set-elec-limit" value="2523">
                        </div>
                    </div>
                    <div class="grid-4" style="margin-bottom:12px;">
                        <div class="field">
                            <label for="ec-set-elec-fixed">Havi alapdíj (Ft/hó)</label>
                            <input type="number" step="1" id="ec-set-elec-fixed" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-pre">Bejövő előzetes (kWh)</label>
                            <input type="number" step="1" min="0" id="ec-set-elec-pre" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-pvmode">Napelem elszámolás</label>
                            <select id="ec-set-elec-pvmode">
                                <option value="gross">Bruttó elszámolás</option>
                                <option value="net">Szaldó (nettó) elszámolás</option>
                            </select>
                        </div>
                        <div class="field" style="justify-content:flex-end;">
                            <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; padding:8px 0;">
                                <input type="checkbox" id="ec-set-elec-tier" checked style="width:auto;"> Áram sávos keret aktív
                            </label>
                        </div>
                    </div>
                    <div class="sub-form-panel" style="margin-top:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                            <strong style="font-size:0.84rem; color:var(--accent);">☀️ Kimenő (visszatáplált) villanyóra</strong>
                            <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-exp-en" style="width:auto;"> Visszatáplálás mérése aktív
                            </label>
                        </div>
                        <div class="grid-3-eq">
                            <div class="field">
                                <label for="ec-set-exp-src">Kimenő forrásmód</label>
                                <select id="ec-set-exp-src">
                                    <option value="hybrid">Hibrid (Kézi + HA)</option>
                                    <option value="ha">Csak HA</option>
                                    <option value="manual">Csak kézi</option>
                                </select>
                            </div>
                            <div class="field">
                                <label for="ec-set-exp-price">Visszatáplálási ár (Ft/kWh)</label>
                                <input type="number" step="0.1" min="0" id="ec-set-exp-price" value="5.0">
                            </div>
                            <div class="field">
                                <label for="ec-set-exp-pre">Kimenő előzetes (kWh)</label>
                                <input type="number" step="1" min="0" id="ec-set-exp-pre" value="0">
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Tűzifa + Víz + Szennyvíz beállítások -->
                <div class="grid-3-eq" style="gap:14px; margin-bottom:14px;">
                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:1rem;">🪵 Tűzifa</h2>
                            <label style="display:inline-flex; align-items:center; gap:6px; cursor:pointer; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-wood-en" checked style="width:auto;"> Aktív
                            </label>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-wood-src">Forrásmód</label>
                            <select id="ec-set-wood-src">
                                <option value="manual">Manuális napló</option>
                                <option value="auto">Automatikus (Napló / HA)</option>
                                <option value="ha">HA hőből becsülve</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-wood-price">Tűzifa ár (Ft/q)</label>
                            <input type="number" step="50" id="ec-set-wood-price" value="5500">
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-wood-eff">Kazán hatásfok (%)</label>
                            <input type="number" step="1" id="ec-set-wood-eff" value="75">
                        </div>
                        <div class="field">
                            <label for="ec-set-wood-pre">Előzetes felhasználás (q)</label>
                            <input type="number" step="0.1" min="0" id="ec-set-wood-pre" value="0">
                        </div>
                    </div>

                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:1rem;">💧 Víz (bejövő)</h2>
                            <label style="display:inline-flex; align-items:center; gap:6px; cursor:pointer; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-water-en" checked style="width:auto;"> Aktív
                            </label>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-water-src">Forrásmód</label>
                            <select id="ec-set-water-src">
                                <option value="hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha">Csak HA</option>
                                <option value="manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-water-price">Vízdíj (Ft/m³)</label>
                            <input type="number" step="1" id="ec-set-water-price" value="450">
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-water-fixed">Havi alapdíj (Ft/hó)</label>
                            <input type="number" step="1" id="ec-set-water-fixed" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-water-pre">Előzetes fogyasztás (m³)</label>
                            <input type="number" step="0.1" min="0" id="ec-set-water-pre" value="0">
                        </div>
                    </div>

                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:1rem;">🚰 Szennyvíz</h2>
                            <label style="display:inline-flex; align-items:center; gap:6px; cursor:pointer; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-sew-en" checked style="width:auto;"> Aktív
                            </label>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-sew-mode">Mérési mód</label>
                            <select id="ec-set-sew-mode">
                                <option value="water_mirror">💧 Bejövő vízmérő alapján</option>
                                <option value="separate_meter">🚰 Külön szennyvízmérő (pl. kút)</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-sew-src">Forrásmód (külön mérőnél)</label>
                            <select id="ec-set-sew-src">
                                <option value="hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha">Csak HA</option>
                                <option value="manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-sew-price">Szennyvízdíj (Ft/m³)</label>
                            <input type="number" step="1" id="ec-set-sew-price" value="550">
                        </div>
                        <div class="grid-2" style="gap:8px;">
                            <div class="field">
                                <label for="ec-set-sew-fixed">Alapdíj (Ft/hó)</label>
                                <input type="number" step="1" id="ec-set-sew-fixed" value="0">
                            </div>
                            <div class="field">
                                <label for="ec-set-sew-pre">Előzetes (m³)</label>
                                <input type="number" step="0.1" min="0" id="ec-set-sew-pre" value="0">
                            </div>
                        </div>
                    </div>
                </div>

                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
                    <span style="font-size:0.78rem; color:var(--muted);">
                        💡 A HA mérőentitások és a havi diktálási napok a <strong>Rendszerbeállítások → Általános</strong> fülön is bármikor módosíthatók.
                    </span>
                    <button type="button" id="ec-save-settings-btn" class="btn" onclick="EnergyCostsViewModule.saveSettings()">
                        💾 Díjak és keretek mentése
                    </button>
                </div>
            </div>
        `;
    }

    function renderProgressBar(pct, overQuota) {
        const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
        const col = overQuota ? "#ef4444" : (clamped >= 80 ? "#f59e0b" : "#10b981");
        return `
            <div style="width:100%; height:8px; border-radius:999px; background:rgba(148,163,184,0.2); overflow:hidden; margin:6px 0;">
                <div style="width:${clamped.toFixed(1)}%; height:100%; background:${col}; transition:width 0.25s ease;"></div>
            </div>
        `;
    }

    function renderUtilityCards(d) {
        const container = document.getElementById("ec-utility-cards");
        if (!container) return;

        const g = d.gas || {};
        const e = d.elec || {};
        const exp = e.export || {};
        const wd = d.wood || {};
        const wt = d.water || {};
        const sw = d.sewage || {};

        const cards = [];

        // 1. Földgáz
        if (g.enabled) {
            const quotaHtml = g.tier_active
                ? `
                    ${renderProgressBar(g.quota_used_pct, g.over_quota)}
                    <div style="display:flex; justify-content:space-between; font-size:0.75rem; color:var(--muted);">
                        <span>Keret: <strong>${fmtNum(g.quota_used_pct, 1, "%")}</strong> (${fmtNum(g.total_m3, 1)} / ${fmtNum(g.limit_m3, 0, " m³")})</span>
                        <span>Maradék: ${fmtNum(g.remaining_m3, 1, " m³")}</span>
                    </div>
                `
                : `<div style="font-size:0.76rem; color:var(--muted); margin-top:4px;">Egységes ár: ${fmtNum(g.price_tier1_ft_per_m3, 0, " Ft/m³")}</div>`;
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">🔥 Földgáz</strong>
                        <span class="badge">${esc(g.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(g.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        Összesen: <strong>${fmtNum(g.total_m3, 2, " m³")}</strong> (${fmtNum(g.total_mj, 0, " MJ")})
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        Előzetes: ${fmtNum(g.pre_used_m3, 1)} • Kézi: ${fmtNum(g.manual_part_m3, 1)} • HA: ${fmtNum(g.ha_part_m3, 1)} m³
                    </div>
                    ${quotaHtml}
                </div>
            `);
        }

        // 2. Villamos energia (+ Kimenő PV)
        if (e.enabled) {
            const quotaHtml = e.tier_active
                ? `
                    ${renderProgressBar(e.quota_used_pct, e.over_quota)}
                    <div style="display:flex; justify-content:space-between; font-size:0.75rem; color:var(--muted);">
                        <span>Keret: <strong>${fmtNum(e.quota_used_pct, 1, "%")}</strong> (${fmtNum(e.billable_kwh, 0)} / ${fmtNum(e.limit_kwh, 0, " kWh")})</span>
                        <span>Maradék: ${fmtNum(e.remaining_kwh, 0, " kWh")}</span>
                    </div>
                `
                : `<div style="font-size:0.76rem; color:var(--muted); margin-top:4px;">Egységes ár: ${fmtNum(e.price_tier1_ft_per_kwh, 1, " Ft/kWh")}</div>`;
            const exportHtml = exp.enabled
                ? `
                    <div style="margin-top:8px; padding-top:7px; border-top:1px dashed var(--border); font-size:0.77rem;">
                        ☀️ <strong>Kimenő PV (${esc(e.pv_billing_label || "Bruttó")}):</strong> ${fmtNum(exp.total_kwh, 1, " kWh")}
                        <span style="color:#34d399;">(jóváírás: -${fmtFt(e.export_credit_ft)})</span>
                        <div style="font-size:0.73rem; color:var(--muted);">
                            Előzetes: ${fmtNum(exp.pre_used_kwh, 0)} • Kézi: ${fmtNum(exp.manual_part_kwh, 0)} • HA: ${fmtNum(exp.ha_part_kwh, 0)} kWh
                        </div>
                    </div>
                `
                : "";
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">⚡ Villamos energia</strong>
                        <span class="badge">${esc(e.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(e.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        Bejövő: <strong>${fmtNum(e.import_total_kwh, 1, " kWh")}</strong> • Elszámolt: <strong>${fmtNum(e.billable_kwh, 1, " kWh")}</strong>
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        Előzetes: ${fmtNum(e.pre_used_kwh, 0)} • Kézi: ${fmtNum(e.manual_part_kwh, 0)} • HA: ${fmtNum(e.ha_part_kwh, 0)} kWh
                    </div>
                    ${quotaHtml}
                    ${exportHtml}
                </div>
            `);
        }

        // 3. Tűzifa
        if (wd.enabled) {
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">🪵 Tűzifa / Biomassza</strong>
                        <span class="badge">${esc(wd.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(wd.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        Összesen: <strong>${fmtNum(wd.total_q, 2, " q")}</strong> (${fmtNum(wd.total_kg, 0, " kg")})
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;">
                        Becsült hasznos hő: ${fmtNum(wd.useful_heat_kwh, 0, " kWh")} • Fajlagos: ${fmtNum(wd.ft_per_kwh, 1, " Ft/kWh")}
                    </div>
                </div>
            `);
        }

        // 4. Víz
        if (wt.enabled) {
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">💧 Víz (bejövő)</strong>
                        <span class="badge">${esc(wt.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(wt.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        Összesen: <strong>${fmtNum(wt.total_m3, 2, " m³")}</strong> • Díj: ${fmtNum(wt.water_price_ft_per_m3, 0, " Ft/m³")}
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        Előzetes: ${fmtNum(wt.pre_used_m3, 1)} • Kézi: ${fmtNum(wt.manual_part_m3, 1)} • HA: ${fmtNum(wt.ha_part_m3, 1)} m³
                    </div>
                </div>
            `);
        }

        // 5. Szennyvíz (önálló vagy vízóra alapján)
        if (sw.enabled) {
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">🚰 Szennyvíz</strong>
                        <span class="badge badge-central">${esc(sw.mode_label || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(sw.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        Összesen: <strong>${fmtNum(sw.total_m3, 2, " m³")}</strong> • Díj: ${fmtNum(sw.price_ft_per_m3, 0, " Ft/m³")}
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        Forrás: ${esc(sw.active_source || "—")} • Előzetes: ${fmtNum(sw.pre_used_m3, 1)} • Kézi: ${fmtNum(sw.manual_part_m3, 1)} • HA: ${fmtNum(sw.ha_part_m3, 1)} m³
                    </div>
                </div>
            `);
        }

        container.innerHTML = cards.length > 0
            ? cards.join("")
            : `<div class="card">Nincs bekapcsolt közmű — kapcsold be a használt közműveket a <strong>Beállítások</strong> fülön!</div>`;
    }

    function renderReadingsTable(readings) {
        const tbody = document.getElementById("ec-readings-tbody");
        if (!tbody) return;
        const list = (readings || []).filter((r) => readingsFilter === "all" || r.utility_type === readingsFilter);
        if (list.length === 0) {
            tbody.innerHTML = `<tr><td colspan="5" style="padding:10px; color:var(--muted);">Nincs rögzített óraállás.</td></tr>`;
            return;
        }
        tbody.innerHTML = list.map((r) => {
            const meta = UTILITY_LABELS[r.utility_type] || { icon: "📟", label: r.utility_type, unit: r.unit || "" };
            const srcBadge = r.source === "ha_auto"
                ? `<span class="badge badge-central" style="font-size:0.68rem;">HA auto</span>`
                : `<span class="badge" style="font-size:0.68rem;">Kézi</span>`;
            const resetBadge = r.is_meter_reset ? `<span class="badge badge-win" style="font-size:0.68rem;">Óracsere</span>` : "";
            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.14);">
                    <td style="padding:6px 5px; white-space:nowrap;">${esc(r.reading_date)}</td>
                    <td style="padding:6px 5px; white-space:nowrap;">${meta.icon} ${esc(meta.label)}</td>
                    <td style="padding:6px 5px; font-weight:600; white-space:nowrap;">${fmtNum(r.reading_value, 2)} ${esc(r.unit || meta.unit)}</td>
                    <td style="padding:6px 5px;">${srcBadge}${resetBadge}<span style="font-size:0.74rem; color:var(--muted);">${esc(r.note || "")}</span></td>
                    <td style="padding:6px 5px; text-align:right;">
                        <button type="button" class="btn btn-danger" style="padding:2px 7px; font-size:0.72rem;" onclick="EnergyCostsViewModule.deleteReading(${r.id})">✕</button>
                    </td>
                </tr>
            `;
        }).join("");
    }

    function renderWoodLogsTable(logs) {
        const tbody = document.getElementById("ec-wood-tbody");
        if (!tbody) return;
        if (!logs || logs.length === 0) {
            tbody.innerHTML = `<tr><td colspan="5" style="padding:10px; color:var(--muted);">Még nincs rögzített tűzifa tétel.</td></tr>`;
            return;
        }
        tbody.innerHTML = logs.map((w) => `
            <tr style="border-bottom:1px solid rgba(148,163,184,0.14);">
                <td style="padding:6px 5px; white-space:nowrap;">${esc(w.log_date)}</td>
                <td style="padding:6px 5px; font-weight:600; white-space:nowrap;">${fmtNum(w.amount, 2)} ${esc(w.unit)} <span style="color:var(--muted); font-weight:400;">(${fmtNum(w.equivalent_kg, 0, " kg")})</span></td>
                <td style="padding:6px 5px; white-space:nowrap;">${fmtFt(w.cost_ft)}</td>
                <td style="padding:6px 5px; font-size:0.75rem; color:var(--muted);">${esc(w.note || "")}</td>
                <td style="padding:6px 5px; text-align:right;">
                    <button type="button" class="btn btn-danger" style="padding:2px 7px; font-size:0.72rem;" onclick="EnergyCostsViewModule.deleteWoodLog(${w.id})">✕</button>
                </td>
            </tr>
        `).join("");
    }

    function fillSettingsForm(cfg) {
        if (!cfg) return;
        const setVal = (id, v) => { const el = document.getElementById(id); if (el && v !== undefined && v !== null) el.value = v; };
        const setChk = (id, v) => { const el = document.getElementById(id); if (el) el.checked = Boolean(v); };

        setVal("ec-set-bp-month", cfg.billing_period_start_month);
        setVal("ec-set-bp-day", cfg.billing_period_start_day);
        setChk("ec-set-tiered", cfg.tiered_pricing_enabled);

        setChk("ec-set-gas-en", cfg.gas_enabled);
        setVal("ec-set-gas-src", cfg.gas_source_mode === "auto" ? "hybrid" : cfg.gas_source_mode);
        setVal("ec-set-gas-p1", cfg.gas_price_tier1_ft_per_m3);
        setVal("ec-set-gas-p2", cfg.gas_price_tier2_ft_per_m3);
        setVal("ec-set-gas-fixed", cfg.gas_fixed_fee_ft_per_month);
        setVal("ec-set-gas-limit", cfg.gas_tier1_limit_mj);
        setVal("ec-set-gas-children", cfg.gas_family_children);
        setVal("ec-set-gas-pre", cfg.gas_pre_used_value);
        setVal("ec-set-gas-pre-unit", cfg.gas_pre_used_unit);
        setVal("ec-set-gas-mj", cfg.gas_mj_per_m3);
        setVal("ec-set-gas-eff", cfg.gas_boiler_eff_pct);
        setVal("ec-set-gas-nonheat", cfg.gas_non_heating_m3_per_day);
        setChk("ec-set-gas-tier", cfg.gas_tier_enabled);

        setChk("ec-set-elec-en", cfg.elec_enabled);
        setVal("ec-set-elec-src", cfg.elec_source_mode === "auto" ? "hybrid" : cfg.elec_source_mode);
        setVal("ec-set-elec-p1", cfg.elec_price_tier1_ft_per_kwh);
        setVal("ec-set-elec-p2", cfg.elec_price_tier2_ft_per_kwh);
        setVal("ec-set-elec-limit", cfg.elec_tier1_limit_kwh);
        setVal("ec-set-elec-fixed", cfg.elec_fixed_fee_ft_per_month);
        setVal("ec-set-elec-pre", cfg.elec_pre_used_kwh);
        setVal("ec-set-elec-pvmode", cfg.elec_pv_billing_mode || "gross");
        setChk("ec-set-elec-tier", cfg.elec_tier_enabled);

        setChk("ec-set-exp-en", cfg.elec_export_enabled);
        setVal("ec-set-exp-src", cfg.elec_export_source_mode === "auto" ? "hybrid" : cfg.elec_export_source_mode);
        setVal("ec-set-exp-price", cfg.elec_export_price_ft_per_kwh);
        setVal("ec-set-exp-pre", cfg.elec_export_pre_used_kwh);

        setChk("ec-set-wood-en", cfg.wood_enabled);
        setVal("ec-set-wood-src", cfg.wood_source_mode);
        setVal("ec-set-wood-price", cfg.wood_price_ft_per_q);
        setVal("ec-set-wood-eff", cfg.wood_boiler_eff_pct);
        setVal("ec-set-wood-pre", cfg.wood_pre_used_q);

        setChk("ec-set-water-en", cfg.water_enabled);
        setVal("ec-set-water-src", cfg.water_source_mode === "auto" ? "hybrid" : cfg.water_source_mode);
        setVal("ec-set-water-price", cfg.water_price_ft_per_m3);
        setVal("ec-set-water-fixed", cfg.water_fixed_fee_ft_per_month);
        setVal("ec-set-water-pre", cfg.water_pre_used_m3);

        setChk("ec-set-sew-en", cfg.sewage_enabled);
        setVal("ec-set-sew-mode", cfg.sewage_mode || "water_mirror");
        setVal("ec-set-sew-src", cfg.sewage_source_mode === "auto" ? "hybrid" : cfg.sewage_source_mode);
        setVal("ec-set-sew-price", cfg.sewage_price_ft_per_m3);
        setVal("ec-set-sew-fixed", cfg.sewage_fixed_fee_ft_per_month);
        setVal("ec-set-sew-pre", cfg.sewage_pre_used_m3);
    }

    function renderSummary(d) {
        if (!d) return;
        lastSummary = d;
        const p = d.period || {};
        const t = d.totals || {};
        const dict = d.dictation || {};

        const kpiP = document.getElementById("ec-kpi-period");
        const kpiPSub = document.getElementById("ec-kpi-period-sub");
        if (kpiP) kpiP.textContent = p.label || "—";
        if (kpiPSub) kpiPSub.textContent = `${p.elapsed_days || 0} / ${p.total_days || 365} nap (${fmtNum(p.elapsed_pct, 1, "%")})`;

        const kpiTot = document.getElementById("ec-kpi-grand-total");
        const kpiAvg = document.getElementById("ec-kpi-monthly-avg");
        if (kpiTot) kpiTot.textContent = fmtFt(t.grand_total_ft);
        if (kpiAvg) kpiAvg.textContent = `Havi átlag: ${fmtFt(t.monthly_avg_ft)}`;

        const heatCost = (t.gas_cost_ft || 0) + (t.wood_cost_ft || 0);
        const kpiHeat = document.getElementById("ec-kpi-heating-cost");
        const kpiHeatSub = document.getElementById("ec-kpi-heating-sub");
        if (kpiHeat) kpiHeat.textContent = fmtFt(heatCost);
        if (kpiHeatSub) kpiHeatSub.textContent = `Gáz: ${fmtFt(t.gas_cost_ft)} • Fa: ${fmtFt(t.wood_cost_ft)}`;

        const otherCost = (t.elec_cost_ft || 0) + (t.water_cost_ft || 0) + (t.sewage_cost_ft || 0);
        const kpiOth = document.getElementById("ec-kpi-other-cost");
        const kpiOthSub = document.getElementById("ec-kpi-other-sub");
        if (kpiOth) kpiOth.textContent = fmtFt(otherCost);
        if (kpiOthSub) kpiOthSub.textContent = `Villany: ${fmtFt(t.elec_cost_ft)} • Víz: ${fmtFt(t.water_cost_ft)} • Szennyvíz: ${fmtFt(t.sewage_cost_ft)}`;

        const alertBox = document.getElementById("ec-dictation-alert-box");
        if (alertBox) {
            const dueItems = dict.due_items || [];
            if (dueItems.length > 0) {
                const names = dueItems.map((it) => `<strong>${esc(it.icon || "")} ${esc(it.label)}</strong>`).join(", ");
                alertBox.innerHTML = `🔔 <strong>Esedékes havi kézi diktálás:</strong> ${names} — rögzítsd alul a mérőóra-állást!`;
                alertBox.style.display = "block";
            } else {
                alertBox.style.display = "none";
            }
        }

        renderUtilityCards(d);
        renderReadingsTable(d.readings || []);
        renderWoodLogsTable(d.wood_logs || []);
        fillSettingsForm(d.settings || null);

        if (window.HaLayout && typeof window.HaLayout.applyDictationBadge === "function" && dict.meters_status) {
            window.HaLayout.applyDictationBadge(dict);
        }
    }

    function renderSvgStackedBars(containerId, series, stackDefs, unit = "Ft") {
        const el = document.getElementById(containerId);
        if (!el) return;
        if (!series || series.length === 0) {
            el.innerHTML = `<div style="padding:32px 10px; text-align:center; color:var(--muted); font-size:0.84rem;">Nincs adat az időszakra.</div>`;
            return;
        }
        const W = 620, H = 215;
        const padL = 52, padR = 14, padT = 14, padB = 30;
        const plotW = W - padL - padR;
        const plotH = H - padT - padB;

        const totals = series.map((p) => stackDefs.reduce((acc, s) => acc + Math.max(0, Number(p[s.key]) || 0), 0));
        const maxTot = Math.max(10, ...totals) * 1.15;

        const n = series.length;
        const grpW = plotW / Math.max(1, n);
        const barW = Math.max(6, Math.min(34, grpW * 0.62));
        const labelStep = n <= 12 ? 1 : (n <= 24 ? 2 : 4);

        let gridSvg = "";
        for (let i = 0; i <= 4; i++) {
            const y = padT + (plotH * i) / 4;
            const v = maxTot * (1 - i / 4);
            const vLbl = v >= 1000 ? `${Math.round(v / 1000)}k` : Math.round(v);
            gridSvg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="3,3"/>`;
            gridSvg += `<text x="${padL - 6}" y="${y + 3}" text-anchor="end" fill="#94a3b8" font-size="9.5">${vLbl}</text>`;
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
                const tip = `${p.label} • ${s.label}: ${Math.round(val).toLocaleString("hu-HU")} ${unit}`;
                barsSvg += `<rect x="${x.toFixed(1)}" y="${curY.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1, bh).toFixed(1)}" fill="${s.color}" opacity="0.92"><title>${esc(tip)}</title></rect>`;
            });

            if (idx % labelStep === 0 || idx === n - 1) {
                labelsSvg += `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="#94a3b8" font-size="9.2">${esc(p.label)}</text>`;
            }
        });

        el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%; height:auto; display:block;">${gridSvg}${barsSvg}${labelsSvg}</svg>`;
    }

    function renderSvgGroupedBars(containerId, series, barDefs, unit = "kWh") {
        const el = document.getElementById(containerId);
        if (!el) return;
        if (!series || series.length === 0 || !barDefs || barDefs.length === 0) {
            el.innerHTML = `<div style="padding:32px 10px; text-align:center; color:var(--muted); font-size:0.84rem;">Nincs megjeleníthető adat.</div>`;
            return;
        }
        const W = 620, H = 215;
        const padL = 46, padR = 14, padT = 14, padB = 30;
        const plotW = W - padL - padR;
        const plotH = H - padT - padB;

        const vals = [];
        series.forEach((p) => barDefs.forEach((b) => vals.push(Math.max(0, Number(p[b.key]) || 0))));
        const maxVal = Math.max(1, ...vals) * 1.15;

        const n = series.length;
        const grpW = plotW / Math.max(1, n);
        const innerPad = Math.min(7, grpW * 0.16);
        const usableW = Math.max(4, grpW - innerPad * 2);
        const barW = Math.max(3, (usableW / barDefs.length) - 1.5);
        const labelStep = n <= 12 ? 1 : (n <= 24 ? 2 : 4);

        let gridSvg = "";
        for (let i = 0; i <= 4; i++) {
            const y = padT + (plotH * i) / 4;
            const v = maxVal * (1 - i / 4);
            gridSvg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="3,3"/>`;
            gridSvg += `<text x="${padL - 6}" y="${y + 3}" text-anchor="end" fill="#94a3b8" font-size="9.5">${v >= 100 ? Math.round(v) : v.toFixed(1)}</text>`;
        }

        let barsSvg = "";
        let labelsSvg = "";
        series.forEach((p, idx) => {
            const gx = padL + idx * grpW + innerPad;
            const cx = padL + idx * grpW + grpW / 2;
            barDefs.forEach((b, bi) => {
                const val = Math.max(0, Number(p[b.key]) || 0);
                const bh = (val / maxVal) * plotH;
                const x = gx + bi * (barW + 1.5);
                const y = padT + plotH - bh;
                const tip = `${p.label} • ${b.label}: ${val.toFixed(1)} ${unit}`;
                barsSvg += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(0.5, bh).toFixed(1)}" rx="2" fill="${b.color}" opacity="0.92"><title>${esc(tip)}</title></rect>`;
            });
            if (idx % labelStep === 0 || idx === n - 1) {
                labelsSvg += `<text x="${cx.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="#94a3b8" font-size="9.2">${esc(p.label)}</text>`;
            }
        });

        el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%; height:auto; display:block;">${gridSvg}${barsSvg}${labelsSvg}</svg>`;
    }

    function renderReport(rep) {
        if (!rep) return;
        lastReport = rep;
        const tot = rep.totals || {};
        const series = rep.series || [];
        const nar = rep.narrative || {};
        const snap = rep.settings_snapshot || {};

        const subEl = document.getElementById("ec-rep-subtitle");
        if (subEl) subEl.textContent = `${rep.granularity_label || ""} • Időszak: ${rep.window_label || ""}`;

        document.getElementById("ec-rep-kpi-total").textContent = fmtFt(tot.grand_total_ft);
        document.getElementById("ec-rep-kpi-avg").textContent = `Átlag / aktív egység: ${fmtFt(tot.avg_per_bucket_ft)}`;

        document.getElementById("ec-rep-kpi-heat").textContent = fmtFt((tot.gas_cost_ft || 0) + (tot.wood_cost_ft || 0));
        document.getElementById("ec-rep-kpi-heat-sub").textContent = `Gáz: ${fmtNum(tot.gas_m3, 1, " m³")} • Fa: ${fmtNum(tot.wood_q, 1, " q")}`;

        document.getElementById("ec-rep-kpi-elec").textContent = fmtFt(tot.elec_cost_ft);
        document.getElementById("ec-rep-kpi-elec-sub").textContent = snap.elec_export_enabled
            ? `Be: ${fmtNum(tot.elec_import_kwh, 1)} • Ki: ${fmtNum(tot.elec_export_kwh, 1, " kWh")} (jóváírás: ${fmtFt(tot.elec_export_credit_ft)})`
            : `Vételezett: ${fmtNum(tot.elec_import_kwh, 1, " kWh")}`;

        document.getElementById("ec-rep-kpi-water").textContent = fmtFt((tot.water_cost_ft || 0) + (tot.sewage_cost_ft || 0));
        document.getElementById("ec-rep-kpi-water-sub").textContent = `Víz: ${fmtNum(tot.water_m3, 1, " m³")} • Szennyvíz: ${fmtNum(tot.sewage_m3, 1, " m³")}`;

        const narEl = document.getElementById("ec-rep-narrative");
        if (narEl) {
            const ps = (nar.paragraphs || []).map((p) => `<p style="margin:0 0 7px 0;">${esc(p)}</p>`).join("");
            narEl.innerHTML = ps || "Nincs szöveges összefoglaló.";
        }
        const hlEl = document.getElementById("ec-rep-highlights");
        if (hlEl) {
            hlEl.innerHTML = (nar.highlights || []).map((h) => `<span class="badge" style="padding:4px 9px;">${esc(h)}</span>`).join("");
        }

        renderSvgStackedBars("ec-rep-svg-costs", series, [
            { key: "gas_cost_ft", label: "Földgáz", color: "#f97316" },
            { key: "elec_cost_ft", label: "Villamos energia", color: "#38bdf8" },
            { key: "wood_cost_ft", label: "Tűzifa", color: "#22c55e" },
            { key: "water_cost_ft", label: "Víz", color: "#60a5fa" },
            { key: "sewage_cost_ft", label: "Szennyvíz", color: "#14b8a6" },
        ], "Ft");

        const elecBars = [{ key: "elec_import_kwh", label: "Bejövő (vételezett)", color: "#38bdf8" }];
        if (snap.elec_export_enabled) {
            elecBars.push({ key: "elec_export_kwh", label: "Kimenő (PV export)", color: "#22c55e" });
        }
        renderSvgGroupedBars("ec-rep-svg-elec", series, elecBars, "kWh");

        renderSvgGroupedBars("ec-rep-svg-vol", series, [
            { key: "gas_m3", label: "Földgáz", color: "#f97316" },
            { key: "water_m3", label: "Víz", color: "#60a5fa" },
            { key: "sewage_m3", label: "Szennyvíz", color: "#14b8a6" },
        ], "m³");

        const tbody = document.getElementById("ec-rep-table-tbody");
        if (tbody) {
            tbody.innerHTML = series.map((p) => `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.14);">
                    <td style="padding:6px 7px; font-weight:600; white-space:nowrap;">${esc(p.label)}</td>
                    <td style="padding:6px 7px;">${snap.gas_enabled ? `${fmtNum(p.gas_m3, 1, " m³")} (${fmtFt(p.gas_cost_ft)})` : "—"}</td>
                    <td style="padding:6px 7px;">${snap.elec_enabled ? (snap.elec_export_enabled ? `${fmtNum(p.elec_import_kwh, 1)} / ${fmtNum(p.elec_export_kwh, 1)} kWh` : fmtNum(p.elec_import_kwh, 1, " kWh")) : "—"}</td>
                    <td style="padding:6px 7px;">${snap.elec_enabled ? fmtFt(p.elec_cost_ft) : "—"}</td>
                    <td style="padding:6px 7px;">${snap.wood_enabled ? `${fmtNum(p.wood_q, 1, " q")} (${fmtFt(p.wood_cost_ft)})` : "—"}</td>
                    <td style="padding:6px 7px;">${snap.water_enabled ? `${fmtNum(p.water_m3, 1, " m³")} (${fmtFt(p.water_cost_ft)})` : "—"}</td>
                    <td style="padding:6px 7px;">${snap.sewage_enabled ? `${fmtNum(p.sewage_m3, 1, " m³")} (${fmtFt(p.sewage_cost_ft)})` : "—"}</td>
                    <td style="padding:6px 7px; font-weight:700;">${fmtFt(p.total_cost_ft)}</td>
                    <td style="padding:6px 7px;"><span class="badge" style="font-size:0.7rem;">${esc(p.source_tag || "—")}</span></td>
                </tr>
            `).join("");
        }
    }

    function setReportGranularity(gran) {
        reportGranularity = ["daily", "weekly", "monthly", "yearly"].includes(gran) ? gran : "monthly";
        document.querySelectorAll("button[data-ec-gran]").forEach((b) => {
            const active = b.getAttribute("data-ec-gran") === reportGranularity;
            b.classList.toggle("btn-secondary", !active);
        });
        refreshReport(reportGranularity);
    }

    async function refreshReport(gran = reportGranularity) {
        reportGranularity = gran || reportGranularity;
        try {
            const res = await fetch(`/api/energy-costs/report?granularity=${encodeURIComponent(reportGranularity)}&_t=${Date.now()}`, {
                cache: "no-store",
            });
            if (!res.ok) return;
            const rep = await res.json();
            renderReport(rep);
        } catch (err) {
            console.error("Kimutatás betöltési hiba:", err);
        }
    }

    function downloadReportPdf() {
        window.open(`/api/reports/energy-costs.pdf?granularity=${encodeURIComponent(reportGranularity)}`, "_blank");
    }

    function onReadingTypeChange() {
        const sel = document.getElementById("ec-read-type");
        const lbl = document.getElementById("ec-read-val-label");
        if (!sel || !lbl) return;
        const meta = UTILITY_LABELS[sel.value] || { unit: "m³" };
        lbl.textContent = `Óraállás (${meta.unit})`;
    }

    function setReadingsFilter(val) {
        readingsFilter = val || "all";
        if (lastSummary) {
            renderReadingsTable(lastSummary.readings || []);
        }
    }

    async function submitMeterReading() {
        const utype = document.getElementById("ec-read-type").value;
        const rDate = document.getElementById("ec-read-date").value;
        const val = parseFloat(document.getElementById("ec-read-value").value);
        const note = document.getElementById("ec-read-note").value.trim();
        const isReset = Boolean(document.getElementById("ec-read-reset").checked);

        if (!Number.isFinite(val) || val < 0) {
            if (typeof showToast === "function") showToast("⚠️ Adj meg érvényes, nem negatív óraállást!");
            return;
        }
        const meta = UTILITY_LABELS[utype] || { unit: "m³" };
        const res = await fetch("/api/energy-costs/readings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                utility_type: utype,
                reading_date: rDate,
                reading_value: val,
                unit: meta.unit,
                is_meter_reset: isReset,
                note,
            }),
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            if (typeof showToast === "function") showToast(`❌ ${err.detail || "Mentési hiba."}`);
            return;
        }
        document.getElementById("ec-read-value").value = "";
        document.getElementById("ec-read-note").value = "";
        document.getElementById("ec-read-reset").checked = false;
        if (typeof showToast === "function") showToast("✅ Óraállás sikeresen rögzítve!");
        window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
        await refresh();
    }

    async function deleteReading(id) {
        if (!confirm("Törlöd ezt a rögzített óraállást?")) return;
        const res = await fetch(`/api/energy-costs/readings/${id}`, { method: "DELETE" });
        if (res.ok) {
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
            await refresh();
        }
    }

    async function submitWoodLog() {
        const logDate = document.getElementById("ec-wood-date").value;
        const amount = parseFloat(document.getElementById("ec-wood-amount").value);
        const unit = document.getElementById("ec-wood-unit").value;
        const rawCost = document.getElementById("ec-wood-cost").value.trim();
        const costFt = rawCost !== "" ? parseFloat(rawCost) : null;
        const note = document.getElementById("ec-wood-note").value.trim();

        if (!Number.isFinite(amount) || amount <= 0) {
            if (typeof showToast === "function") showToast("⚠️ Adj meg pozitív tűzifa mennyiséget!");
            return;
        }
        const res = await fetch("/api/energy-costs/wood-logs", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                log_date: logDate,
                amount,
                unit,
                cost_ft: Number.isFinite(costFt) ? costFt : null,
                note,
            }),
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            if (typeof showToast === "function") showToast(`❌ ${err.detail || "Mentési hiba."}`);
            return;
        }
        document.getElementById("ec-wood-amount").value = "";
        document.getElementById("ec-wood-cost").value = "";
        document.getElementById("ec-wood-note").value = "";
        if (typeof showToast === "function") showToast("✅ Tűzifa tétel rögzítve!");
        await refresh();
    }

    async function deleteWoodLog(id) {
        if (!confirm("Törlöd ezt a tűzifa bejegyzést?")) return;
        const res = await fetch(`/api/energy-costs/wood-logs/${id}`, { method: "DELETE" });
        if (res.ok) await refresh();
    }

    async function saveSettings() {
        const btn = document.getElementById("ec-save-settings-btn");
        if (btn) btn.disabled = true;

        const gNum = (id, fb = 0) => {
            const v = parseFloat(document.getElementById(id)?.value);
            return Number.isFinite(v) ? v : fb;
        };
        const gInt = (id, fb = 0) => {
            const v = parseInt(document.getElementById(id)?.value, 10);
            return Number.isFinite(v) ? v : fb;
        };
        const gChk = (id) => Boolean(document.getElementById(id)?.checked);
        const gStr = (id, fb = "") => String(document.getElementById(id)?.value ?? fb);

        const mjVal = gNum("ec-set-gas-mj", 34.0);
        const payload = {
            billing_period_start_month: gInt("ec-set-bp-month", 8),
            billing_period_start_day: gInt("ec-set-bp-day", 1),
            tiered_pricing_enabled: gChk("ec-set-tiered"),

            gas_enabled: gChk("ec-set-gas-en"),
            gas_source_mode: gStr("ec-set-gas-src", "hybrid"),
            gas_tier_enabled: gChk("ec-set-gas-tier"),
            gas_tier1_limit_mj: gNum("ec-set-gas-limit", 63645),
            gas_family_children: gInt("ec-set-gas-children", 0),
            gas_mj_per_m3: mjVal,
            gas_calorific_basis: "lhv",
            gas_calorific_kwh_per_m3: Number((mjVal / 3.6).toFixed(3)),
            gas_boiler_eff_pct: gNum("ec-set-gas-eff", 92),
            gas_non_heating_m3_per_day: gNum("ec-set-gas-nonheat", 0),
            gas_price_tier1_ft_per_m3: gNum("ec-set-gas-p1", 102),
            gas_price_tier2_ft_per_m3: gNum("ec-set-gas-p2", 747),
            gas_fixed_fee_ft_per_month: gNum("ec-set-gas-fixed", 975),
            gas_primary_factor: 1.0,
            gas_pre_used_value: gNum("ec-set-gas-pre", 0),
            gas_pre_used_unit: gStr("ec-set-gas-pre-unit", "m3"),

            elec_enabled: gChk("ec-set-elec-en"),
            elec_source_mode: gStr("ec-set-elec-src", "hybrid"),
            elec_pv_billing_mode: gStr("ec-set-elec-pvmode", "gross"),
            elec_tier_enabled: gChk("ec-set-elec-tier"),
            elec_tier1_limit_kwh: gNum("ec-set-elec-limit", 2523),
            elec_price_tier1_ft_per_kwh: gNum("ec-set-elec-p1", 36.9),
            elec_price_tier2_ft_per_kwh: gNum("ec-set-elec-p2", 70.1),
            elec_fixed_fee_ft_per_month: gNum("ec-set-elec-fixed", 0),
            elec_h_tariff_enabled: false,
            elec_h_tariff_ft_per_kwh: 23.5,
            elec_pre_used_kwh: gNum("ec-set-elec-pre", 0),

            elec_export_enabled: gChk("ec-set-exp-en"),
            elec_export_source_mode: gStr("ec-set-exp-src", "hybrid"),
            elec_export_price_ft_per_kwh: gNum("ec-set-exp-price", 5.0),
            elec_export_pre_used_kwh: gNum("ec-set-exp-pre", 0),

            wood_enabled: gChk("ec-set-wood-en"),
            wood_source_mode: gStr("ec-set-wood-src", "manual"),
            wood_price_ft_per_q: gNum("ec-set-wood-price", 5500),
            wood_lhv_kwh_per_kg: 4.0,
            wood_boiler_eff_pct: gNum("ec-set-wood-eff", 75),
            wood_kg_per_m3: 650,
            wood_pre_used_q: gNum("ec-set-wood-pre", 0),

            water_enabled: gChk("ec-set-water-en"),
            water_source_mode: gStr("ec-set-water-src", "hybrid"),
            water_price_ft_per_m3: gNum("ec-set-water-price", 450),
            water_fixed_fee_ft_per_month: gNum("ec-set-water-fixed", 0),
            water_pre_used_m3: gNum("ec-set-water-pre", 0),

            sewage_enabled: gChk("ec-set-sew-en"),
            sewage_mode: gStr("ec-set-sew-mode", "water_mirror"),
            sewage_source_mode: gStr("ec-set-sew-src", "hybrid"),
            sewage_price_ft_per_m3: gNum("ec-set-sew-price", 550),
            sewage_fixed_fee_ft_per_month: gNum("ec-set-sew-fixed", 0),
            sewage_pre_used_m3: gNum("ec-set-sew-pre", 0),
        };

        try {
            const res = await fetch("/api/energy-costs/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                if (typeof showToast === "function") showToast(`❌ ${err.detail || "Mentési hiba."}`);
                return;
            }
            if (typeof showToast === "function") showToast("✅ Energiaköltség beállítások elmentve!");
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
            await refresh();
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function refresh() {
        ensureMounted();
        if (!viewEl) return;
        const btn = document.getElementById("ec-refresh-btn");
        if (btn) btn.disabled = true;
        try {
            const res = await fetch(`/api/energy-costs/summary?_t=${Date.now()}`, { cache: "no-store" });
            if (res.ok) {
                const data = await res.json();
                renderSummary(data);
            }
            if (activeSubTab === "report") {
                await refreshReport(reportGranularity);
            }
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

        viewEl = document.getElementById("view-energy-costs");
        if (!viewEl) {
            viewEl = document.createElement("div");
            viewEl.id = "view-energy-costs";
            viewEl.style.display = "none";
            viewEl.innerHTML = buildSkeletonHtml();
            workspace.appendChild(viewEl);
        }

        navBtnEl = document.getElementById("nav-btn-energy-costs");
        if (!navBtnEl) {
            navBtnEl = document.createElement("button");
            navBtnEl.type = "button";
            navBtnEl.id = "nav-btn-energy-costs";
            navBtnEl.className = "btn btn-secondary";
            navBtnEl.dataset.haViewKey = "energy-costs";
            navBtnEl.innerHTML = `<span class="ha-nav-icon">${ICON_COSTS}</span><span>Energiaköltségek</span>`;
            navBtnEl.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                showEnergyCostsView();
            });

            const roiBtn = document.getElementById("nav-btn-roi");
            const chartsBtn = document.getElementById("nav-btn-charts");
            const analysisBtn = document.getElementById("nav-btn-analysis");
            const entitiesBtn = Array.from(sidebarNav.children).find((b) => (b.dataset.haViewKey || "") === "entities");

            if (roiBtn && roiBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, roiBtn.nextSibling);
            } else if (chartsBtn) {
                sidebarNav.insertBefore(navBtnEl, chartsBtn);
            } else if (analysisBtn && analysisBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, analysisBtn.nextSibling);
            } else if (entitiesBtn) {
                sidebarNav.insertBefore(navBtnEl, entitiesBtn);
            } else {
                sidebarNav.appendChild(navBtnEl);
            }

            sidebarNav.addEventListener("click", (e) => {
                const clicked = e.target.closest("button, a");
                if (clicked && clicked !== navBtnEl) hideEnergyCostsView();
            });
        }
    }

    function init() {
        ensureMounted();
        if (!navBtnEl) setTimeout(ensureMounted, 240);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => setTimeout(init, 110));
    } else {
        setTimeout(init, 150);
    }

    return {
        showEnergyCostsView,
        hideEnergyCostsView,
        switchSubTab,
        refresh,
        refreshReport,
        setReportGranularity,
        downloadReportPdf,
        onReadingTypeChange,
        setReadingsFilter,
        submitMeterReading,
        deleteReading,
        submitWoodLog,
        deleteWoodLog,
        saveSettings,
    };
})();
