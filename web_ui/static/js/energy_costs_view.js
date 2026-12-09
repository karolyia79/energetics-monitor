window.EnergyCostsViewModule = (() => {
    let initialized = false;
    let navBtnEl = null;
    let viewEl = null;
    let activeSubTab = "monitor"; // monitor | report | meters | settings
    let reportGranularity = "monthly"; // daily | weekly | monthly | yearly
    let reportAnchorDate = "";
    let reportCustomStart = "";
    let reportCustomEnd = "";
    let dailyAnchorDate = "";
    let dailyCustomStart = "";
    let dailyCustomEnd = "";
    let lastSummary = null;
    let lastReport = null;
    let lastDailyReport = null;
    let readingsFilter = "all";
    let syncBackupsCache = [];
    let currentEditorDate = "";

    const ICON_COSTS = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/><line x1="6" y1="15" x2="10" y2="15"/></svg>`;

    function tr(key, params = null, fallback = "") {
        if (window.I18n && typeof window.I18n.t === "function") {
            return window.I18n.t(key, params, fallback);
        }
        return fallback || key;
    }

    function getUiLocale() {
        if (window.I18n && typeof window.I18n.getLocale === "function") {
            return window.I18n.getLocale();
        }
        return "hu-HU";
    }

    const UTILITY_LABELS = {
        gas: { label: "Földgáz", icon: "🔥", unit: "m³" },
        elec: { label: "Villany (bejövő)", icon: "⚡", unit: "kWh" },
        elec_export: { label: "Villany (kimenő / PV)", icon: "☀️", unit: "kWh" },
        water: { label: "Víz", icon: "💧", unit: "m³" },
        sewage: { label: "Szennyvíz", icon: "🚰", unit: "m³" },
    };

    function getUtilMeta(k) {
        const base = UTILITY_LABELS[k] || { label: k, icon: "📟", unit: "" };
        return {
            icon: base.icon,
            unit: base.unit,
            label: tr(`ec.util.${k}`, null, base.label),
        };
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
        const n = Number(val);
        return `${n.toLocaleString(getUiLocale(), { minimumFractionDigits: digits, maximumFractionDigits: digits })}${suffix}`;
    }

    function getUiCur() {
        return (window.I18n && typeof window.I18n.getCurrency === "function")
            ? window.I18n.getCurrency()
            : "Ft";
    }

    function curUnitDigits(defaultForFt = 0) {
        const c = getUiCur().toLowerCase();
        return (c === "ft" || c === "huf" || c === "jpy" || c === "krw") ? defaultForFt : 2;
    }

    function fmtFt(val) {
        if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
        return `${Math.round(Number(val)).toLocaleString(getUiLocale())} ${getUiCur()}`;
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
                btn.classList.remove("ha-nav-active", "active");
                btn.classList.add("btn-secondary");
            });
        }
        if (navBtnEl) {
            navBtnEl.classList.add("ha-nav-active");
            navBtnEl.classList.remove("btn-secondary");
        }

        viewEl.style.display = "block";
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(viewEl);

        if (focusMode === "dictation") {
            switchSubTab("monitor", false);
        } else if (focusMode === "report") {
            switchSubTab("report", false);
        } else if (focusMode === "meters") {
            switchSubTab("meters", false);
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
        activeSubTab = ["monitor", "report", "meters", "settings"].includes(tab) ? tab : "monitor";
        ["monitor", "report", "meters", "settings"].forEach((t) => {
            const panel = document.getElementById(`ec-subtab-${t}`);
            const btn = document.getElementById(`ec-subbtn-${t}`);
            if (panel) panel.style.display = (t === activeSubTab) ? "block" : "none";
            if (btn) btn.classList.toggle("active", t === activeSubTab);
        });
        if (triggerLoad && activeSubTab === "report") {
            refreshReport(reportGranularity);
        }
        if (triggerLoad && activeSubTab === "meters") {
            refreshMetersTab(false);
            refreshSyncBackups(false);
        }
    }

    function buildSkeletonHtml() {
        return `
            <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; margin-bottom:14px;">
                <div>
                    <h1 style="margin:0; font-size:1.35rem; font-weight:600;" data-i18n="ec.title">🧾 Energiaköltségek & Rezsi Monitor</h1>
                    <div id="ec-subtitle" style="font-size:0.84rem; color:var(--muted); margin-top:3px;" data-i18n="ec.subtitle">
                        Hibrid mérőóra-követés (kézi + HA), napelemes kimenő óra, önálló szennyvíz és magyar sávos rezsikeretek.
                    </div>
                </div>
                <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                    <button type="button" class="btn btn-secondary" onclick="EnergyCostsViewModule.openAnomalyModal()" data-i18n="ec.btn.anomalies">🔍 Kiugró adatok & Napi szerkesztő</button>
                    <button type="button" class="btn btn-secondary" onclick="EnergyCostsViewModule.downloadReportPdf()" data-i18n="ec.btn.pdf">📄 Kimutatás PDF</button>
                    <button type="button" id="ec-refresh-btn" class="btn" onclick="EnergyCostsViewModule.refresh()" data-i18n="ec.btn.refresh">🔄 Frissítés</button>
                </div>
            </div>

            <div class="sub-tabs" style="margin-bottom:16px;">
                <button type="button" id="ec-subbtn-monitor" class="sub-tab-btn active" onclick="EnergyCostsViewModule.switchSubTab('monitor')" data-i18n="ec.tab.monitor">📊 Rezsi Monitor & Óraállások</button>
                <button type="button" id="ec-subbtn-report" class="sub-tab-btn" onclick="EnergyCostsViewModule.switchSubTab('report')" data-i18n="ec.tab.report">📈 Kimutatás (Szöveg, Diagram, PDF)</button>
                <button type="button" id="ec-subbtn-meters" class="sub-tab-btn" onclick="EnergyCostsViewModule.switchSubTab('meters')" data-i18n="ec.tab.meters">🔌 Közműórák & Diktálás</button>
                <button type="button" id="ec-subbtn-settings" class="sub-tab-btn" onclick="EnergyCostsViewModule.switchSubTab('settings')" data-i18n="ec.tab.settings">⚙️ Díjak & Keretek Beállítása</button>
            </div>

            <!-- ==================== 1. FÜL: REZSI MONITOR ==================== -->
            <div id="ec-subtab-monitor">
                <div id="ec-dictation-alert-box" style="display:none; margin-bottom:14px; padding:11px 14px; border-radius:8px; background:rgba(249,115,22,0.14); border:1px solid rgba(249,115,22,0.48); color:#fb923c; font-size:0.85rem;"></div>

                <!-- Összesítő KPI sáv -->
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap:12px; margin-bottom:16px;">
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.kpi.period">📅 Elszámolási év</div>
                        <div id="ec-kpi-period" style="font-size:1.05rem; font-weight:700; margin:5px 0 3px 0;">—</div>
                        <div id="ec-kpi-period-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.kpi.grand">💰 Összesített rezsi (eddig)</div>
                        <div id="ec-kpi-grand-total" style="font-size:1.35rem; font-weight:700; color:var(--accent); margin:4px 0 2px 0;">—</div>
                        <div id="ec-kpi-monthly-avg" style="font-size:0.76rem; color:var(--muted);">Havi átlag: —</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.kpi.heating">🔥 Fűtés (Gáz + Tűzifa)</div>
                        <div id="ec-kpi-heating-cost" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-kpi-heating-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.kpi.other">⚡ Villany & 💧 Víz/Szennyvíz</div>
                        <div id="ec-kpi-other-cost" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-kpi-other-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                </div>

                <!-- Közmű kártyák -->
                <div id="ec-utility-cards" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap:14px; margin-bottom:16px;"></div>

                <!-- Hibrid óraállás rögzítő + Tűzifa napló -->
                <div class="grid-2" style="gap:14px; align-items:start;">
                    <div class="card" id="ec-reading-card" style="margin:0;">
                        <h2 style="margin-top:0;" data-i18n="ec.read.title">📝 Hibrid Mérőóra-állás Rögzítése</h2>
                        <p style="font-size:0.8rem; color:var(--muted); margin:-4px 0 12px 0;" data-i18n-html="ec.read.desc_html">
                            Rögzítsd a havi diktálást vagy <strong>korábbi hónapok óraállásait</strong> is (akkor is, ha most már HA entitással mérsz). A rendszer a HA indulása előtti kézi állásokat automatikusan összefűzi a HA méréssel.
                        </p>
                        <div class="form-row" style="margin-bottom:10px;">
                            <div class="field" style="min-width:170px;">
                                <label for="ec-read-type" data-i18n="ec.read.meter_lbl">Közmű / Mérőóra</label>
                                <select id="ec-read-type" onchange="EnergyCostsViewModule.onReadingTypeChange()">
                                    <option value="gas" data-i18n="ec.read.type_gas">🔥 Földgáz (m³)</option>
                                    <option value="elec" data-i18n="ec.read.type_elec">⚡ Villany – Bejövő (kWh)</option>
                                    <option value="elec_export" data-i18n="ec.read.type_export">☀️ Villany – Kimenő / PV (kWh)</option>
                                    <option value="water" data-i18n="ec.read.type_water">💧 Víz (m³)</option>
                                    <option value="sewage" data-i18n="ec.read.type_sewage">🚰 Szennyvíz (m³)</option>
                                </select>
                            </div>
                            <div class="field" style="max-width:150px;">
                                <label for="ec-read-date" data-i18n="ec.read.date_lbl">Leolvasás dátuma</label>
                                <input type="date" id="ec-read-date" value="${todayIso()}">
                            </div>
                            <div class="field" style="max-width:140px;">
                                <label for="ec-read-value" id="ec-read-val-label">Óraállás (m³)</label>
                                <input type="number" step="0.001" min="0" id="ec-read-value" placeholder="pl. 12450.5" data-i18n-placeholder="ec.read.val_ph">
                            </div>
                        </div>
                        <div class="form-row" style="margin-bottom:12px;">
                            <div class="field">
                                <label for="ec-read-note" data-i18n="ec.read.note_lbl">Megjegyzés (opcionális)</label>
                                <input type="text" id="ec-read-note" placeholder="pl. Havi diktálás / Induló állás" data-i18n-placeholder="ec.read.note_ph">
                            </div>
                            <label style="display:inline-flex; align-items:center; gap:6px; font-size:0.8rem; cursor:pointer; padding-bottom:8px;">
                                <input type="checkbox" id="ec-read-reset" style="width:auto;">
                                <span data-i18n="ec.read.reset_chk">Óracsere (új bázis)</span>
                            </label>
                            <label id="ec-read-claimed-wrap" style="display:none; align-items:center; gap:6px; font-size:0.8rem; cursor:pointer; padding-bottom:8px; color:#34d399; font-weight:600;">
                                <input type="checkbox" id="ec-read-export-claimed" style="width:auto;">
                                <span data-i18n="ec.read.claimed_chk">✅ Visszaigényelve (hónap)</span>
                            </label>
                            <button type="button" class="btn" onclick="EnergyCostsViewModule.submitMeterReading()" data-i18n="ec.read.btn_save">+ Óraállás mentése</button>
                        </div>

                        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin:12px 0 8px 0; border-top:1px solid var(--border); padding-top:10px;">
                            <strong style="font-size:0.84rem;" data-i18n="ec.read.list_title">Rögzített óraállások</strong>
                            <select id="ec-read-filter" onchange="EnergyCostsViewModule.setReadingsFilter(this.value)" style="padding:4px 8px; font-size:0.78rem;">
                                <option value="all" data-i18n="ec.read.filter_all">Összes mérőóra</option>
                                <option value="gas" data-i18n="ec.read.filter_gas">🔥 Földgáz</option>
                                <option value="elec" data-i18n="ec.read.filter_elec">⚡ Villany (bejövő)</option>
                                <option value="elec_export" data-i18n="ec.read.filter_export">☀️ Villany (kimenő PV)</option>
                                <option value="water" data-i18n="ec.read.filter_water">💧 Víz</option>
                                <option value="sewage" data-i18n="ec.read.filter_sewage">🚰 Szennyvíz</option>
                            </select>
                        </div>
                        <div style="max-height:300px; overflow-y:auto;">
                            <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                                <thead>
                                    <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                        <th style="padding:5px;" data-i18n="ec.read.col_date">Dátum</th>
                                        <th style="padding:5px;" data-i18n="ec.read.col_meter">Mérő</th>
                                        <th style="padding:5px;" data-i18n="ec.read.col_val">Állás</th>
                                        <th style="padding:5px;" data-i18n="ec.read.col_src">Forrás / Megj.</th>
                                        <th style="padding:5px;"></th>
                                    </tr>
                                </thead>
                                <tbody id="ec-readings-tbody"></tbody>
                            </table>
                        </div>
                    </div>

                    <div class="card" style="margin:0;">
                        <h2 style="margin-top:0;" data-i18n="ec.wood.title">🪵 Tűzifa Felhasználás / Vásárlás Napló</h2>
                        <p style="font-size:0.8rem; color:var(--muted); margin:-4px 0 12px 0;" data-i18n="ec.wood.desc">
                            Rögzítsd a felhasznált vagy betárolt tűzifát mázsában (q), kg-ban, ömlesztett m³-ben vagy erdei m³-ben.
                        </p>
                        <div class="form-row" style="margin-bottom:10px;">
                            <div class="field" style="max-width:145px;">
                                <label for="ec-wood-date" data-i18n="ec.read.col_date">Dátum</label>
                                <input type="date" id="ec-wood-date" value="${todayIso()}">
                            </div>
                            <div class="field" style="max-width:110px;">
                                <label for="ec-wood-amount" data-i18n="ec.wood.amount">Mennyiség</label>
                                <input type="number" step="0.1" min="0.01" id="ec-wood-amount" placeholder="pl. 10" data-i18n-placeholder="ec.wood.amount_ph">
                            </div>
                            <div class="field" style="max-width:130px;">
                                <label for="ec-wood-unit" data-i18n="ec.wood.unit">Egység</label>
                                <select id="ec-wood-unit">
                                    <option value="q" data-i18n="ec.wood.u_q">Mázsa (q)</option>
                                    <option value="kg" data-i18n="ec.wood.u_kg">Kilogramm (kg)</option>
                                    <option value="m3" data-i18n="ec.wood.u_m3">Ömlesztett m³</option>
                                    <option value="erdei_m3" data-i18n="ec.wood.u_erdei">Erdei m³</option>
                                </select>
                            </div>
                            <div class="field" style="max-width:130px;">
                                <label for="ec-wood-cost" data-i18n="ec.wood.cost_opt">Összeg Ft (opc.)</label>
                                <input type="number" step="100" min="0" id="ec-wood-cost" placeholder="auto">
                            </div>
                        </div>
                        <div class="form-row" style="margin-bottom:12px;">
                            <div class="field">
                                <label for="ec-wood-note" data-i18n="settings.slabs.note">Megjegyzés</label>
                                <input type="text" id="ec-wood-note" placeholder="pl. Száraz akác / tölgy" data-i18n-placeholder="ec.wood.note_ph">
                            </div>
                            <button type="button" class="btn" onclick="EnergyCostsViewModule.submitWoodLog()" data-i18n="ec.wood.btn_add">+ Tűzifa rögzítése</button>
                        </div>

                        <div style="max-height:300px; overflow-y:auto; border-top:1px solid var(--border); padding-top:10px;">
                            <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                                <thead>
                                    <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                        <th style="padding:5px;" data-i18n="ec.read.col_date">Dátum</th>
                                        <th style="padding:5px;" data-i18n="ec.wood.amount">Mennyiség</th>
                                        <th style="padding:5px;" data-i18n="ec.wood.col_cost">Költség</th>
                                        <th style="padding:5px;" data-i18n="settings.slabs.note">Megjegyzés</th>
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
                            <h2 style="margin:0; border:none; padding:0;" data-i18n="ec.rep.title">📈 Részletes Rezsi Kimutatás</h2>
                            <div id="ec-rep-subtitle" style="font-size:0.82rem; color:var(--muted); margin-top:3px;" data-i18n="ec.rep.sub_init">
                                Válaszd ki a bontást (napi, heti, havi, éves) vagy lapozz az időszakok között.
                            </div>
                        </div>
                        <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                            <div style="display:inline-flex; gap:4px; background:var(--ha-bg-subpanel); border:1px solid var(--border); padding:3px; border-radius:8px;">
                                <button type="button" class="btn btn-secondary" data-ec-gran="daily" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('daily')" data-i18n="charts.period.daily">Napi</button>
                                <button type="button" class="btn btn-secondary" data-ec-gran="weekly" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('weekly')" data-i18n="charts.period.weekly">Heti</button>
                                <button type="button" class="btn" data-ec-gran="monthly" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('monthly')" data-i18n="charts.period.monthly">Havi</button>
                                <button type="button" class="btn btn-secondary" data-ec-gran="yearly" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.setReportGranularity('yearly')" data-i18n="charts.period.yearly">Éves</button>
                            </div>
                            <div style="display:inline-flex; gap:4px; align-items:center;">
                                <button type="button" id="ec-rep-prev-btn" class="btn btn-secondary" style="padding:5px 9px; font-size:0.8rem;" data-i18n-title="ec.rep.prev_title" title="Előző időszak" onclick="EnergyCostsViewModule.pageReport(-1)">◀</button>
                                <button type="button" id="ec-rep-today-btn" class="btn btn-secondary" style="padding:5px 9px; font-size:0.78rem;" onclick="EnergyCostsViewModule.resetReportRange()" data-i18n="ec.rep.btn_today">Ma</button>
                                <button type="button" id="ec-rep-next-btn" class="btn btn-secondary" style="padding:5px 9px; font-size:0.8rem;" data-i18n-title="ec.rep.next_title" title="Következő időszak" onclick="EnergyCostsViewModule.pageReport(1)">▶</button>
                            </div>
                            <button type="button" class="btn btn-secondary" style="padding:5px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.openAnomalyModal()" data-i18n="ec.rep.btn_anom_short">🔍 Kiugró adatok</button>
                            <button type="button" class="btn" style="padding:5px 11px; font-size:0.8rem;" onclick="EnergyCostsViewModule.downloadReportPdf()">📄 PDF</button>
                        </div>
                    </div>

                    <div style="display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin-top:10px; padding-top:10px; border-top:1px solid var(--border); font-size:0.78rem;">
                        <span style="color:var(--muted); font-weight:600;" data-i18n="ec.rep.custom_range">📆 Egyéni időszak:</span>
                        <input type="date" id="ec-rep-start" style="padding:4px 7px; font-size:0.78rem; width:auto;">
                        <span style="color:var(--muted);">–</span>
                        <input type="date" id="ec-rep-end" style="padding:4px 7px; font-size:0.78rem; width:auto;">
                        <button type="button" class="btn btn-secondary" style="padding:4px 10px; font-size:0.76rem;" onclick="EnergyCostsViewModule.applyReportCustomRange()" data-i18n="ec.rep.btn_filter">Szűrés</button>
                        <button type="button" id="ec-rep-clear-range-btn" class="btn btn-secondary" style="display:none; padding:4px 9px; font-size:0.76rem;" onclick="EnergyCostsViewModule.resetReportRange()" data-i18n="ec.rep.btn_clear_filter">✕ Szűrő törlése</button>
                        <span id="ec-rep-window-badge" class="badge" style="margin-left:auto; font-size:0.74rem;">—</span>
                    </div>
                </div>

                <!-- 4 Kimutatás KPI -->
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap:12px; margin-bottom:14px;">
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.rep.kpi_total">💰 Teljes rezsi</div>
                        <div id="ec-rep-kpi-total" style="font-size:1.35rem; font-weight:700; color:var(--accent); margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-avg" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.rep.kpi_hvac">🔥❄️ Fűtés–Hűtés ára</div>
                        <div id="ec-rep-kpi-heat" style="font-size:1.25rem; font-weight:700; color:#f59e0b; margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-heat-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.rep.kpi_elec">⚡ Villamos energia</div>
                        <div id="ec-rep-kpi-elec" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-elec-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                    <div class="card" style="margin:0;">
                        <div style="font-size:0.78rem; color:var(--muted);" data-i18n="ec.rep.kpi_water">💧 Víz & 🚰 Szennyvíz</div>
                        <div id="ec-rep-kpi-water" style="font-size:1.25rem; font-weight:700; margin:4px 0 2px 0;">—</div>
                        <div id="ec-rep-kpi-water-sub" style="font-size:0.76rem; color:var(--muted);">—</div>
                    </div>
                </div>

                <!-- Szöveges kiértékelés -->
                <div class="card" style="margin-bottom:14px; border-left:3px solid var(--accent);">
                    <h2 style="margin-top:0;" data-i18n="ec.rep.narrative_title">📝 Szöveges kiértékelés</h2>
                    <div id="ec-rep-narrative" style="font-size:0.86rem; line-height:1.58; color:var(--text);" data-i18n="ec.rep.loading">Betöltés...</div>
                    <div id="ec-rep-highlights" style="display:flex; flex-wrap:wrap; gap:6px; margin-top:10px;"></div>
                </div>

                <!-- SVG Diagramok -->
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap:14px; margin-bottom:14px;">
                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:0.98rem;" data-i18n="ec.rep.chart_costs">💰 Költségek alakulása közművenként (Ft)</h2>
                            <div id="ec-rep-costs-legend" style="font-size:0.73rem; color:var(--muted);"></div>
                        </div>
                        <div id="ec-rep-svg-costs" style="width:100%; min-height:220px;"></div>
                    </div>

                    <div class="card" id="ec-rep-elec-chart-card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:0.98rem;" data-i18n="ec.rep.chart_elec">⚡ Villamos energia: Összes, Fűtés & Hűtés (kWh)</h2>
                            <div id="ec-rep-elec-legend" style="font-size:0.73rem; color:var(--muted);"></div>
                        </div>
                        <div id="ec-rep-svg-elec" style="width:100%; min-height:220px;"></div>
                    </div>
                </div>

                <div class="card" id="ec-rep-vol-chart-card" style="margin-bottom:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:8px;">
                        <h2 style="margin:0; border:none; padding:0; font-size:0.98rem;" data-i18n="ec.rep.chart_vol">💧 Térfogat alapú közművek (m³)</h2>
                        <div id="ec-rep-vol-legend" style="font-size:0.73rem; color:var(--muted);"></div>
                    </div>
                    <div id="ec-rep-svg-vol" style="width:100%; min-height:210px;"></div>
                </div>

                <!-- Napi energiafelhasználás elemzés (7 napos lapozó + kézi Mettől–Meddig, fix 7 napos görgős box) -->
                <div class="card" id="ec-rep-daily-analysis-card" style="margin-bottom:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; border-bottom:1px solid var(--border); padding-bottom:8px; margin-bottom:10px;">
                        <div>
                            <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="ec.rep.daily_title">⚡ Napi energiafelhasználás elemzés (fűtés, hűtés, HVAC)</h2>
                            <div id="ec-rep-daily-window-lbl" style="font-size:0.75rem; color:var(--muted); margin-top:2px;" data-i18n="ec.rep.daily_sub_init">Utolsó 7 nap</div>
                        </div>
                        <div style="display:flex; flex-wrap:wrap; gap:6px; align-items:center;">
                            <div style="display:inline-flex; gap:3px; align-items:center;">
                                <button type="button" id="ec-daily-prev-btn" class="btn btn-secondary" style="padding:3px 8px; font-size:0.76rem;" title="Előző 7 nap" onclick="EnergyCostsViewModule.pageDaily(-1)" data-i18n="ec.rep.daily_prev">◀ 7 nap</button>
                                <button type="button" id="ec-daily-today-btn" class="btn btn-secondary" style="padding:3px 8px; font-size:0.75rem;" onclick="EnergyCostsViewModule.resetDailyRange()" data-i18n="ec.rep.btn_today">Ma</button>
                                <button type="button" id="ec-daily-next-btn" class="btn btn-secondary" style="padding:3px 8px; font-size:0.76rem;" title="Következő 7 nap" onclick="EnergyCostsViewModule.pageDaily(1)" data-i18n="ec.rep.daily_next">7 nap ▶</button>
                            </div>
                            <div style="display:inline-flex; gap:4px; align-items:center;">
                                <input type="date" id="ec-daily-start" style="padding:3px 6px; font-size:0.75rem; width:auto;" title="Mettől">
                                <span style="font-size:0.75rem; color:var(--muted);">–</span>
                                <input type="date" id="ec-daily-end" style="padding:3px 6px; font-size:0.75rem; width:auto;" title="Meddig">
                                <button type="button" class="btn btn-secondary" style="padding:3px 9px; font-size:0.75rem;" onclick="EnergyCostsViewModule.applyDailyCustomRange()" data-i18n="ec.rep.btn_filter">Szűrés</button>
                            </div>
                        </div>
                    </div>
                    <div id="ec-rep-daily-summary" style="font-size:0.82rem; color:var(--muted); margin-bottom:10px;" data-i18n="ec.rep.daily_loading">Napi bontású adatok betöltése...</div>
                    <div id="ec-rep-daily-scrollbox" style="overflow:auto; max-height:325px; border:1px solid var(--border); border-radius:8px;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.79rem;">
                            <thead id="ec-rep-daily-thead" style="position:sticky; top:0; z-index:2; background:var(--ha-bg-card, var(--card));">
                                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_day">Nap</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_elec_in_out">Áram össz. (be / ki)</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_elec_heat">Fűtési áram</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_elec_cool">Hűtési áram</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_hvac_mech">HVAC gépészet</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_other_utils">Egyéb közművek</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_hvac_cost">Fűtés–Hűtés</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.rep.col_total">Összesen</th>
                                    <th style="padding:7px 6px; text-align:right;"></th>
                                </tr>
                            </thead>
                            <tbody id="ec-rep-daily-tbody"></tbody>
                        </table>
                    </div>
                </div>

                <!-- Részletes Kimutatás táblázat -->
                <div class="card">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">
                        <h2 style="margin:0; border:none; padding:0;" data-i18n="ec.rep.table_title">📋 Részletes Idősor Táblázat</h2>
                        <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                            <div id="ec-rep-claims-summary" style="display:none; gap:6px; align-items:center; flex-wrap:wrap;"></div>
                            <button type="button" class="btn btn-secondary" style="padding:5px 11px; font-size:0.78rem;" onclick="EnergyCostsViewModule.downloadReportPdf()" data-i18n="ec.rep.btn_pdf_cur">📄 Aktuális bontás PDF-be</button>
                        </div>
                    </div>
                    <div style="overflow-x:auto;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                            <thead id="ec-rep-table-thead"></thead>
                            <tbody id="ec-rep-table-tbody"></tbody>
                        </table>
                    </div>
                </div>
            </div>

            <!-- ==================== 3. FÜL: KÖZMŰÓRÁK & DIKTÁLÁS ==================== -->
            <div id="ec-subtab-meters" style="display:none;">
                <div class="card">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:12px;">
                        <div>
                            <h2 style="margin:0; border:none; padding:0;" data-i18n="ec.meters.title">🔌 Közmű mérőórák, HA Entitások & Havi Diktálás</h2>
                            <p style="margin:4px 0 0 0; font-size:0.84rem; color:var(--muted);" data-i18n="ec.meters.desc">
                                Állítsd be közművenként a mérőentitást és a havi rögzítési / diktálási napot (1–28). HA entitás esetén automatikusan ment a havi állás; nélküle az oldalsáv alján szól a diktálási infobox.
                            </p>
                        </div>
                        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                            <span id="ec-meters-summary-badge" class="badge" style="padding:5px 10px;" data-i18n="dash.shell.loading">⏳ Betöltés...</span>
                            <button type="button" class="btn btn-secondary" style="padding:6px 11px; font-size:0.8rem;" onclick="EnergyCostsViewModule.refreshMetersTab(true)" data-i18n="ec.btn.refresh">🔄 Frissítés</button>
                        </div>
                    </div>

                    <div style="overflow-x:auto;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.83rem;">
                            <thead>
                                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.meters.col_util">Közmű / Aktív</th>
                                    <th style="padding:7px 6px; min-width:165px;" data-i18n="ec.meters.col_src">Forrásmód</th>
                                    <th style="padding:7px 6px; min-width:225px;" data-i18n="ec.meters.col_entity">Home Assistant mérőentitás</th>
                                    <th style="padding:7px 6px; white-space:nowrap;" data-i18n="ec.meters.col_day">Havi nap (1–28)</th>
                                    <th style="padding:7px 6px; min-width:155px;" data-i18n="ec.meters.col_status">Állapot / Utolsó állás</th>
                                </tr>
                            </thead>
                            <tbody id="ec-meters-tbody">
                                <tr><td colspan="5" style="padding:12px; color:var(--muted);" data-i18n="ec.meters.loading">Közmű mérőbeállítások betöltése...</td></tr>
                            </tbody>
                        </table>
                    </div>

                    <div id="ec-meters-msg" style="display:none; margin-top:10px; padding:8px 11px; border-radius:6px; font-size:0.82rem; font-weight:600;"></div>

                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-top:14px; padding-top:10px; border-top:1px solid var(--border);">
                        <div style="font-size:0.77rem; color:var(--muted); max-width:680px;" data-i18n-html="ec.meters.tip_html">
                            💡 <strong>Hibrid</strong> módban korábbi hónapokra is felvihetsz kézi óraállást a HA indulása elé. Saját kút esetén kapcsold ki a <strong>Vizet</strong>, a <strong>Szennyvíznél</strong> pedig válaszd a <strong>Külön szennyvízmérő</strong> módot!
                        </div>
                        <button type="button" id="ec-meters-save-btn" class="btn" onclick="EnergyCostsViewModule.saveMetersTab()" data-i18n="ec.meters.btn_save">
                            💾 Mérő- és diktálási beállítások mentése
                        </button>
                    </div>
                </div>

                <!-- HA Történeti Adatszinkronizálás (LTS) & Visszaállítás -->
                <div class="card" id="ec-lts-sync-card" style="margin-top:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:12px;">
                        <div>
                            <h2 style="margin:0; border:none; padding:0;" data-i18n="ec.lts.title">🔄 Home Assistant Történeti Adatszinkronizálás (LTS) & Visszaállítás</h2>
                            <p style="margin:4px 0 0 0; font-size:0.83rem; color:var(--muted);" data-i18n="ec.lts.desc">
                                Húzd át a HA Long-Term Statistics (akár 1–2 évnyi) napi mérőóra-adatait a WebSocket API-n keresztül. Minden szinkron előtt automatikus biztonsági mentés készül, amely egy kattintással visszaállítható.
                            </p>
                        </div>
                        <button type="button" class="btn btn-secondary" style="padding:6px 11px; font-size:0.8rem;" onclick="EnergyCostsViewModule.openAnomalyModal()" data-i18n="ec.btn.anomalies">
                            🔍 Kiugró adatok & Napi szerkesztő
                        </button>
                    </div>

                    <div class="grid-3-eq" style="gap:10px; margin-bottom:12px;">
                        <div class="field">
                            <label for="ec-sync-days" data-i18n="ec.lts.days_lbl">Szinkronizálandó időtáv</label>
                            <select id="ec-sync-days">
                                <option value="30" data-i18n="ec.lts.days_30">Elmúlt 30 nap</option>
                                <option value="90" data-i18n="ec.lts.days_90">Elmúlt 90 nap</option>
                                <option value="365" selected data-i18n="ec.lts.days_365">Elmúlt 1 év (365 nap)</option>
                                <option value="730" data-i18n="ec.lts.days_730">Elmúlt 2 év (730 nap)</option>
                            </select>
                        </div>
                        <div class="field">
                            <label for="ec-sync-mode" data-i18n="ec.lts.mode_lbl">Ütközéskezelés</label>
                            <select id="ec-sync-mode">
                                <option value="fill_missing" selected data-i18n="ec.lts.mode_fill">Csak hiányzó / 0-s napok pótlása (ajánlott)</option>
                                <option value="overwrite" data-i18n="ec.lts.mode_overwrite">Napi adatok felülírása HA-ból (kiugrások javítása)</option>
                            </select>
                        </div>
                        <div class="field" style="justify-content:flex-end;">
                            <button type="button" id="ec-sync-run-btn" class="btn" style="width:100%;" onclick="EnergyCostsViewModule.runHaLtsSync()" data-i18n="ec.lts.btn_run">
                                🔄 Adatszinkronizálás HA-ból
                            </button>
                        </div>
                    </div>

                    <div id="ec-sync-result-box" style="display:none; margin-bottom:12px; padding:10px 12px; border-radius:8px; font-size:0.81rem; line-height:1.5;"></div>

                    <div style="padding-top:12px; border-top:1px solid var(--border); display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; justify-content:space-between;">
                        <div class="field" style="flex:1 1 320px; margin:0;">
                            <label for="ec-sync-backup-select" data-i18n="ec.lts.backups_lbl">↩️ Elérhető visszaállítási pontok (szinkron / kézi módosítás előtti állapot)</label>
                            <select id="ec-sync-backup-select">
                                <option value="" data-i18n="ec.lts.no_backups">Még nincs mentett visszaállítási pont</option>
                            </select>
                        </div>
                        <div style="display:flex; gap:8px; align-items:center;">
                            <button type="button" class="btn btn-secondary" style="padding:7px 10px; font-size:0.8rem;" onclick="EnergyCostsViewModule.refreshSyncBackups(true)">🔄</button>
                            <button type="button" id="ec-sync-restore-btn" class="btn btn-danger" style="padding:7px 13px; font-size:0.82rem;" onclick="EnergyCostsViewModule.restoreSyncBackup()" data-i18n="ec.lts.btn_restore">
                                ↩️ Adatok visszaállítása
                            </button>
                        </div>
                    </div>
                </div>
            </div>

            <!-- ==================== 4. FÜL: BEÁLLÍTÁSOK ==================== -->
            <div id="ec-subtab-settings" style="display:none;">
                <div class="card">
                    <h2 data-i18n="ec.set.bp_title">📅 Elszámolási év & Sávos árazás</h2>
                    <div class="grid-3-eq">
                        <div class="field">
                            <label for="ec-set-bp-month" data-i18n="ec.set.bp_month">Elszámolási év kezdő hónapja</label>
                            <input type="number" id="ec-set-bp-month" min="1" max="12" value="8">
                        </div>
                        <div class="field">
                            <label for="ec-set-bp-day" data-i18n="ec.set.bp_day">Kezdő napja</label>
                            <input type="number" id="ec-set-bp-day" min="1" max="31" value="1">
                        </div>
                        <div class="field" style="justify-content:flex-end;">
                            <label style="display:inline-flex; align-items:center; gap:8px; cursor:pointer; font-size:0.88rem; color:var(--text); padding:8px 0;">
                                <input type="checkbox" id="ec-set-tiered" checked style="width:auto;">
                                <span data-i18n="ec.set.tiered_chk">Magyar sávos (rezsicsökkentett) árazás aktív</span>
                            </label>
                        </div>
                    </div>
                </div>

                <!-- Földgáz beállítások -->
                <div class="card">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;" data-i18n="ec.set.gas_title">🔥 Földgáz díjak, keret & fűtőérték</h2>
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600;">
                            <input type="checkbox" id="ec-set-gas-en" checked style="width:auto;"> <span data-i18n="ec.set.active">Aktív</span>
                        </label>
                    </div>
                    <div class="grid-4" style="margin-bottom:10px;">
                        <div class="field">
                            <label for="ec-set-gas-src" data-i18n="ec.set.src_mode">Forrásmód</label>
                            <select id="ec-set-gas-src">
                                <option value="hybrid" data-i18n="ec.set.opt_hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha" data-i18n="ec.set.opt_ha">Csak HA</option>
                                <option value="manual" data-i18n="ec.set.opt_manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-p1" data-i18n="ec.set.p1_m3">1. sáv / alap ár (Ft/m³)</label>
                            <input type="number" step="0.1" id="ec-set-gas-p1" value="102">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-p2" data-i18n="ec.set.p2_m3">2. sáv / piaci ár (Ft/m³)</label>
                            <input type="number" step="0.1" id="ec-set-gas-p2" value="747">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-fixed" data-i18n="ec.set.fixed_fee">Havi alapdíj (Ft/hó)</label>
                            <input type="number" step="1" id="ec-set-gas-fixed" value="975">
                        </div>
                    </div>
                    <div class="grid-4" style="margin-bottom:10px;">
                        <div class="field">
                            <label for="ec-set-gas-limit" data-i18n="ec.set.gas_limit">Éves keret (MJ)</label>
                            <input type="number" step="1" id="ec-set-gas-limit" value="63645">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-children" data-i18n="ec.set.gas_children">Nagycsaládos gyermekek (db)</label>
                            <input type="number" min="0" max="15" id="ec-set-gas-children" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-pre" data-i18n="ec.set.pre_used">Mérés előtti felhasználás</label>
                            <input type="number" step="0.1" min="0" id="ec-set-gas-pre" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-pre-unit" data-i18n="ec.set.pre_unit">Előzetes egység</label>
                            <select id="ec-set-gas-pre-unit">
                                <option value="m3">m³</option>
                                <option value="mj">MJ</option>
                            </select>
                        </div>
                    </div>
                    <div class="grid-4">
                        <div class="field">
                            <label for="ec-set-gas-mj" data-i18n="ec.set.gas_mj">Fűtőérték (MJ/m³)</label>
                            <input type="number" step="0.1" id="ec-set-gas-mj" value="34.0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-eff" data-i18n="ec.set.gas_eff">Gázkazán hatásfok (%)</label>
                            <input type="number" step="0.5" id="ec-set-gas-eff" value="92.0">
                        </div>
                        <div class="field">
                            <label for="ec-set-gas-nonheat" data-i18n="ec.set.gas_nonheat">Nem fűtési gáz (m³/nap)</label>
                            <input type="number" step="0.05" min="0" id="ec-set-gas-nonheat" value="0">
                        </div>
                        <div class="field" style="justify-content:flex-end;">
                            <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; padding:8px 0;">
                                <input type="checkbox" id="ec-set-gas-tier" checked style="width:auto;"> <span data-i18n="ec.set.gas_tier_chk">Gáz sávos keret aktív</span>
                            </label>
                        </div>
                    </div>
                </div>

                <!-- Villamos energia + Kimenő PV beállítások -->
                <div class="card">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;" data-i18n="ec.set.elec_title">⚡ Villamos energia & ☀️ Kimenő PV óra</h2>
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600;">
                            <input type="checkbox" id="ec-set-elec-en" checked style="width:auto;"> <span data-i18n="ec.set.active">Aktív</span>
                        </label>
                    </div>
                    <div class="grid-4" style="margin-bottom:10px;">
                        <div class="field">
                            <label for="ec-set-elec-src" data-i18n="ec.set.elec_src">Bejövő forrásmód</label>
                            <select id="ec-set-elec-src">
                                <option value="hybrid" data-i18n="ec.set.opt_hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha" data-i18n="ec.set.opt_ha">Csak HA</option>
                                <option value="manual" data-i18n="ec.set.opt_manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-p1" data-i18n="ec.set.p1_kwh">1. sáv / alap ár (Ft/kWh)</label>
                            <input type="number" step="0.1" id="ec-set-elec-p1" value="36.9">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-p2" data-i18n="ec.set.p2_kwh">2. sáv / piaci ár (Ft/kWh)</label>
                            <input type="number" step="0.1" id="ec-set-elec-p2" value="70.1">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-limit" data-i18n="ec.set.elec_limit">Éves keret (kWh)</label>
                            <input type="number" step="1" id="ec-set-elec-limit" value="2523">
                        </div>
                    </div>
                    <div class="grid-4" style="margin-bottom:12px;">
                        <div class="field">
                            <label for="ec-set-elec-fixed" data-i18n="ec.set.fixed_fee">Havi alapdíj (Ft/hó)</label>
                            <input type="number" step="1" id="ec-set-elec-fixed" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-pre" data-i18n="ec.set.elec_pre">Bejövő előzetes (kWh)</label>
                            <input type="number" step="1" min="0" id="ec-set-elec-pre" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-elec-pvmode" data-i18n="ec.set.elec_pvmode">Napelem elszámolás</label>
                            <select id="ec-set-elec-pvmode">
                                <option value="gross" data-i18n="ec.set.pv_gross">Bruttó elszámolás</option>
                                <option value="net" data-i18n="ec.set.pv_net">Szaldó (nettó) elszámolás</option>
                            </select>
                        </div>
                        <div class="field" style="justify-content:flex-end;">
                            <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; padding:8px 0;">
                                <input type="checkbox" id="ec-set-elec-tier" checked style="width:auto;"> <span data-i18n="ec.set.elec_tier_chk">Áram sávos keret aktív</span>
                            </label>
                        </div>
                    </div>
                    <div class="sub-form-panel" style="margin-top:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                            <strong style="font-size:0.84rem; color:var(--accent);" data-i18n="ec.set.exp_title">☀️ Kimenő (visszatáplált) villanyóra</strong>
                            <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-exp-en" style="width:auto;"> <span data-i18n="ec.set.exp_chk">Visszatáplálás mérése aktív</span>
                            </label>
                        </div>
                        <div class="grid-3-eq">
                            <div class="field">
                                <label for="ec-set-exp-src" data-i18n="ec.set.exp_src">Kimenő forrásmód</label>
                                <select id="ec-set-exp-src">
                                    <option value="hybrid" data-i18n="ec.set.opt_hybrid">Hibrid (Kézi + HA)</option>
                                    <option value="ha" data-i18n="ec.set.opt_ha">Csak HA</option>
                                    <option value="manual" data-i18n="ec.set.opt_manual">Csak kézi</option>
                                </select>
                            </div>
                            <div class="field">
                                <label for="ec-set-exp-price" data-i18n="ec.set.exp_price">Visszatáplálási ár (Ft/kWh)</label>
                                <input type="number" step="0.1" min="0" id="ec-set-exp-price" value="5.0">
                            </div>
                            <div class="field">
                                <label for="ec-set-exp-pre" data-i18n="ec.set.exp_pre">Kimenő előzetes (kWh)</label>
                                <input type="number" step="1" min="0" id="ec-set-exp-pre" value="0">
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Tűzifa + Víz + Szennyvíz beállítások -->
                <div class="grid-3-eq" style="gap:14px; margin-bottom:14px;">
                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="ec.set.card_wood">🪵 Tűzifa</h2>
                            <label style="display:inline-flex; align-items:center; gap:6px; cursor:pointer; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-wood-en" checked style="width:auto;"> <span data-i18n="ec.set.active">Aktív</span>
                            </label>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-wood-src" data-i18n="ec.set.src_mode">Forrásmód</label>
                            <select id="ec-set-wood-src">
                                <option value="manual" data-i18n="ec.set.opt_wood_man">Manuális napló</option>
                                <option value="auto" data-i18n="ec.set.opt_wood_auto">Automatikus (Napló / HA)</option>
                                <option value="ha" data-i18n="ec.set.opt_wood_ha">HA hőből becsülve</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-wood-price" data-i18n="ec.set.wood_price">Tűzifa ár (Ft/q)</label>
                            <input type="number" step="50" id="ec-set-wood-price" value="5500">
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-wood-eff" data-i18n="ec.set.wood_eff">Kazán hatásfok (%)</label>
                            <input type="number" step="1" id="ec-set-wood-eff" value="75">
                        </div>
                        <div class="field">
                            <label for="ec-set-wood-pre" data-i18n="ec.set.wood_pre">Előzetes felhasználás (q)</label>
                            <input type="number" step="0.1" min="0" id="ec-set-wood-pre" value="0">
                        </div>
                    </div>

                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="ec.set.card_water">💧 Víz (bejövő)</h2>
                            <label style="display:inline-flex; align-items:center; gap:6px; cursor:pointer; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-water-en" checked style="width:auto;"> <span data-i18n="ec.set.active">Aktív</span>
                            </label>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-water-src" data-i18n="ec.set.src_mode">Forrásmód</label>
                            <select id="ec-set-water-src">
                                <option value="hybrid" data-i18n="ec.set.opt_hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha" data-i18n="ec.set.opt_ha">Csak HA</option>
                                <option value="manual" data-i18n="ec.set.opt_manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-water-price" data-i18n="ec.set.water_price">Vízdíj (Ft/m³)</label>
                            <input type="number" step="1" id="ec-set-water-price" value="450">
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-water-fixed" data-i18n="ec.set.fixed_fee">Havi alapdíj (Ft/hó)</label>
                            <input type="number" step="1" id="ec-set-water-fixed" value="0">
                        </div>
                        <div class="field">
                            <label for="ec-set-water-pre" data-i18n="ec.set.water_pre">Előzetes fogyasztás (m³)</label>
                            <input type="number" step="0.1" min="0" id="ec-set-water-pre" value="0">
                        </div>
                    </div>

                    <div class="card" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                            <h2 style="margin:0; border:none; padding:0; font-size:1rem;" data-i18n="ec.set.card_sewage">🚰 Szennyvíz</h2>
                            <label style="display:inline-flex; align-items:center; gap:6px; cursor:pointer; font-size:0.84rem;">
                                <input type="checkbox" id="ec-set-sew-en" checked style="width:auto;"> <span data-i18n="ec.set.active">Aktív</span>
                            </label>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-sew-mode" data-i18n="ec.set.sew_mode">Mérési mód</label>
                            <select id="ec-set-sew-mode">
                                <option value="water_mirror" data-i18n="ec.set.sew_mirror">💧 Bejövő vízmérő alapján</option>
                                <option value="separate_meter" data-i18n="ec.set.sew_separate">🚰 Külön szennyvízmérő (pl. kút)</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-sew-src" data-i18n="ec.set.sew_src">Forrásmód (külön mérőnél)</label>
                            <select id="ec-set-sew-src">
                                <option value="hybrid" data-i18n="ec.set.opt_hybrid">Hibrid (Kézi + HA)</option>
                                <option value="ha" data-i18n="ec.set.opt_ha">Csak HA</option>
                                <option value="manual" data-i18n="ec.set.opt_manual">Csak kézi</option>
                            </select>
                        </div>
                        <div class="field" style="margin-bottom:8px;">
                            <label for="ec-set-sew-price" data-i18n="ec.set.sew_price">Szennyvízdíj (Ft/m³)</label>
                            <input type="number" step="1" id="ec-set-sew-price" value="550">
                        </div>
                        <div class="grid-2" style="gap:8px;">
                            <div class="field">
                                <label for="ec-set-sew-fixed" data-i18n="ec.set.sew_fixed">Alapdíj (Ft/hó)</label>
                                <input type="number" step="1" id="ec-set-sew-fixed" value="0">
                            </div>
                            <div class="field">
                                <label for="ec-set-sew-pre" data-i18n="ec.set.sew_pre">Előzetes (m³)</label>
                                <input type="number" step="0.1" min="0" id="ec-set-sew-pre" value="0">
                            </div>
                        </div>
                    </div>
                </div>

                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
                    <span style="font-size:0.78rem; color:var(--muted);" data-i18n-html="ec.set.meters_hint_html">
                        💡 A HA mérőentitásokat és a havi diktálási napokat a <a href="#" onclick="event.preventDefault(); EnergyCostsViewModule.switchSubTab('meters');" style="color:var(--accent); font-weight:600; text-decoration:none;">🔌 Közműórák & Diktálás</a> fülön tudod beállítani.
                    </span>
                    <button type="button" id="ec-save-settings-btn" class="btn" onclick="EnergyCostsViewModule.saveSettings()" data-i18n="ec.set.btn_save">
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

        const lblTot = esc(tr("ec.card.total_lbl", null, "Összesen:"));
        const lblQuota = esc(tr("ec.card.quota_lbl", null, "Keret:"));
        const lblRem = esc(tr("ec.card.remaining_lbl", null, "Maradék:"));

        // 1. Földgáz
        if (g.enabled) {
            const quotaHtml = g.tier_active
                ? `
                    ${renderProgressBar(g.quota_used_pct, g.over_quota)}
                    <div style="display:flex; justify-content:space-between; font-size:0.75rem; color:var(--muted);">
                        <span>${lblQuota} <strong>${fmtNum(g.quota_used_pct, 1, "%")}</strong> (${fmtNum(g.total_m3, 1)} / ${fmtNum(g.limit_m3, 0, " m³")})</span>
                        <span>${lblRem} ${fmtNum(g.remaining_m3, 1, " m³")}</span>
                    </div>
                `
                : `<div style="font-size:0.76rem; color:var(--muted); margin-top:4px;">${esc(tr("ec.card.flat_price", { price: fmtNum(g.price_tier1_ft_per_m3, curUnitDigits(0), ` ${getUiCur()}/m³`) }))}</div>`;
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">🔥 ${esc(tr("ec.util.gas", null, "Földgáz"))}</strong>
                        <span class="badge">${esc(g.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(g.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        ${lblTot} <strong>${fmtNum(g.total_m3, 2, " m³")}</strong> (${fmtNum(g.total_mj, 0, " MJ")})
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        ${esc(tr("ec.card.parts_line", { pre: fmtNum(g.pre_used_m3, 1), man: fmtNum(g.manual_part_m3, 1), ha: fmtNum(g.ha_part_m3, 1), unit: "m³" }))}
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
                        <span>${lblQuota} <strong>${fmtNum(e.quota_used_pct, 1, "%")}</strong> (${fmtNum(e.billable_kwh, 0)} / ${fmtNum(e.limit_kwh, 0, " kWh")})</span>
                        <span>${lblRem} ${fmtNum(e.remaining_kwh, 0, " kWh")}</span>
                    </div>
                `
                : `<div style="font-size:0.76rem; color:var(--muted); margin-top:4px;">${esc(tr("ec.card.flat_price", { price: fmtNum(e.price_tier1_ft_per_kwh, curUnitDigits(1), ` ${getUiCur()}/kWh`) }))}</div>`;
            const exportHtml = exp.enabled
                ? `
                    <div style="margin-top:8px; padding-top:7px; border-top:1px dashed var(--border); font-size:0.77rem;">
                        ☀️ <strong>${esc(tr("ec.card.pv_export_lbl", { mode: e.pv_billing_label || tr("pdf.ec.pv_gross", null, "Bruttó") }))}</strong> ${fmtNum(exp.total_kwh, 1, " kWh")}
                        <span style="color:#34d399;">${esc(tr("ec.card.pv_credit", { val: fmtFt(e.export_credit_ft) }))}</span>
                        ${(e.pv_billing_mode === "gross") ? `
                            <div style="font-size:0.73rem; margin-top:2px;">
                                <span style="color:#34d399;">${esc(tr("ec.card.pv_claimed", { kwh: fmtNum(e.export_claimed_kwh || 0, 1, " kWh"), ft: fmtFt(e.export_claimed_ft || 0) }))}</span> •
                                <span style="color:#f59e0b;">${esc(tr("ec.card.pv_unclaimed", { kwh: fmtNum(e.export_unclaimed_kwh || 0, 1, " kWh"), ft: fmtFt(e.export_unclaimed_ft || 0) }))}</span>
                            </div>
                        ` : ""}
                        <div style="font-size:0.73rem; color:var(--muted); margin-top:2px;">
                            ${esc(tr("ec.card.parts_line", { pre: fmtNum(exp.pre_used_kwh, 0), man: fmtNum(exp.manual_part_kwh, 0), ha: fmtNum(exp.ha_part_kwh, 0), unit: "kWh" }))}
                        </div>
                    </div>
                `
                : "";
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">${esc(tr("ec.rep.kpi_elec", null, "⚡ Villamos energia"))}</strong>
                        <span class="badge">${esc(e.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(e.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        ${tr("ec.card.elec_in_bill", { imp: fmtNum(e.import_total_kwh, 1, " kWh"), bill: fmtNum(e.billable_kwh, 1, " kWh") })}
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        ${esc(tr("ec.card.parts_line", { pre: fmtNum(e.pre_used_kwh, 0), man: fmtNum(e.manual_part_kwh, 0), ha: fmtNum(e.ha_part_kwh, 0), unit: "kWh" }))}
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
                        <strong style="font-size:0.98rem;">${esc(tr("ec.card.wood_title", null, "🪵 Tűzifa / Biomassza"))}</strong>
                        <span class="badge">${esc(wd.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(wd.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        ${lblTot} <strong>${fmtNum(wd.total_q, 2, " q")}</strong> (${fmtNum(wd.total_kg, 0, " kg")})
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;">
                        ${esc(tr("ec.card.wood_sub", { kwh: fmtNum(wd.useful_heat_kwh, 0, " kWh"), ft: fmtNum(wd.ft_per_kwh, curUnitDigits(1), ` ${getUiCur()}/kWh`) }))}
                    </div>
                </div>
            `);
        }

        // 4. Víz
        if (wt.enabled) {
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">${esc(tr("ec.card.water_title", null, "💧 Víz (bejövő)"))}</strong>
                        <span class="badge">${esc(wt.active_source || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(wt.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        ${lblTot} <strong>${fmtNum(wt.total_m3, 2, " m³")}</strong> • ${esc(tr("ec.card.water_fee", { val: fmtNum(wt.water_price_ft_per_m3, curUnitDigits(0), ` ${getUiCur()}/m³`) }))}
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        ${esc(tr("ec.card.parts_line", { pre: fmtNum(wt.pre_used_m3, 1), man: fmtNum(wt.manual_part_m3, 1), ha: fmtNum(wt.ha_part_m3, 1), unit: "m³" }))}
                    </div>
                </div>
            `);
        }

        // 5. Szennyvíz (önálló vagy vízóra alapján)
        if (sw.enabled) {
            cards.push(`
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                        <strong style="font-size:0.98rem;">🚰 ${esc(tr("ec.util.sewage", null, "Szennyvíz"))}</strong>
                        <span class="badge badge-central">${esc(sw.mode_label || "—")}</span>
                    </div>
                    <div style="font-size:1.35rem; font-weight:700; margin:6px 0 2px 0;">${fmtFt(sw.total_cost_ft)}</div>
                    <div style="font-size:0.8rem; color:var(--muted);">
                        ${lblTot} <strong>${fmtNum(sw.total_m3, 2, " m³")}</strong> • ${esc(tr("ec.card.water_fee", { val: fmtNum(sw.price_ft_per_m3, curUnitDigits(0), ` ${getUiCur()}/m³`) }))}
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">
                        ${esc(tr("ec.card.source_lbl", { src: sw.active_source || "—" }))} • ${esc(tr("ec.card.parts_line", { pre: fmtNum(sw.pre_used_m3, 1), man: fmtNum(sw.manual_part_m3, 1), ha: fmtNum(sw.ha_part_m3, 1), unit: "m³" }))}
                    </div>
                </div>
            `);
        }

        container.innerHTML = cards.length > 0
            ? cards.join("")
            : `<div class="card">${tr("ec.card.no_utilities_html")}</div>`;
    }

    function renderReadingsTable(readings) {
        const tbody = document.getElementById("ec-readings-tbody");
        if (!tbody) return;
        const list = (readings || []).filter((r) => readingsFilter === "all" || r.utility_type === readingsFilter);
        if (list.length === 0) {
            tbody.innerHTML = `<tr><td colspan="5" style="padding:10px; color:var(--muted);">${esc(tr("ec.read.empty", null, "Nincs rögzített óraállás."))}</td></tr>`;
            return;
        }
        tbody.innerHTML = list.map((r) => {
            const meta = getUtilMeta(r.utility_type);
            const srcBadge = r.source === "ha_auto"
                ? `<span class="badge badge-central" style="font-size:0.68rem;">${esc(tr("ec.read.badge_ha", null, "HA auto"))}</span>`
                : `<span class="badge" style="font-size:0.68rem;">${esc(tr("ec.read.badge_manual", null, "Kézi"))}</span>`;
            const resetBadge = r.is_meter_reset ? `<span class="badge badge-win" style="font-size:0.68rem;">${esc(tr("ec.read.badge_reset", null, "Óracsere"))}</span>` : "";
            const claimBadge = (r.utility_type === "elec_export" && r.export_claimed)
                ? `<span class="badge badge-central" style="font-size:0.68rem;">${esc(tr("ec.read.badge_claimed", null, "✅ Igényelve"))}</span>`
                : "";
            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.14);">
                    <td style="padding:6px 5px; white-space:nowrap;">${esc(r.reading_date)}</td>
                    <td style="padding:6px 5px; white-space:nowrap;">${meta.icon} ${esc(meta.label)}</td>
                    <td style="padding:6px 5px; font-weight:600; white-space:nowrap;">${fmtNum(r.reading_value, 2)} ${esc(r.unit || meta.unit)}</td>
                    <td style="padding:6px 5px;">${srcBadge}${resetBadge}${claimBadge}<span style="font-size:0.74rem; color:var(--muted);">${esc(r.note || "")}</span></td>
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
            tbody.innerHTML = `<tr><td colspan="5" style="padding:10px; color:var(--muted);">${esc(tr("ec.wood.empty", null, "Még nincs rögzített tűzifa tétel."))}</td></tr>`;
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
        if (kpiPSub) kpiPSub.textContent = tr("ec.kpi.period_sub", { elapsed: p.elapsed_days || 0, total: p.total_days || 365, pct: fmtNum(p.elapsed_pct, 1, "%") }, `${p.elapsed_days || 0} / ${p.total_days || 365} nap (${fmtNum(p.elapsed_pct, 1, "%")})`);

        const kpiTot = document.getElementById("ec-kpi-grand-total");
        const kpiAvg = document.getElementById("ec-kpi-monthly-avg");
        if (kpiTot) kpiTot.textContent = fmtFt(t.grand_total_ft);
        if (kpiAvg) kpiAvg.textContent = tr("ec.kpi.monthly_avg", { val: fmtFt(t.monthly_avg_ft) }, `Havi átlag: ${fmtFt(t.monthly_avg_ft)}`);

        const heatCost = (t.gas_cost_ft || 0) + (t.wood_cost_ft || 0);
        const kpiHeat = document.getElementById("ec-kpi-heating-cost");
        const kpiHeatSub = document.getElementById("ec-kpi-heating-sub");
        if (kpiHeat) kpiHeat.textContent = fmtFt(heatCost);
        if (kpiHeatSub) kpiHeatSub.textContent = tr("ec.kpi.heating_sub", { gas: fmtFt(t.gas_cost_ft), wood: fmtFt(t.wood_cost_ft) }, `Gáz: ${fmtFt(t.gas_cost_ft)} • Fa: ${fmtFt(t.wood_cost_ft)}`);

        const otherCost = (t.elec_cost_ft || 0) + (t.water_cost_ft || 0) + (t.sewage_cost_ft || 0);
        const kpiOth = document.getElementById("ec-kpi-other-cost");
        const kpiOthSub = document.getElementById("ec-kpi-other-sub");
        if (kpiOth) kpiOth.textContent = fmtFt(otherCost);
        if (kpiOthSub) kpiOthSub.textContent = tr("ec.kpi.other_sub", { elec: fmtFt(t.elec_cost_ft), water: fmtFt(t.water_cost_ft), sew: fmtFt(t.sewage_cost_ft) }, `Villany: ${fmtFt(t.elec_cost_ft)} • Víz: ${fmtFt(t.water_cost_ft)} • Szennyvíz: ${fmtFt(t.sewage_cost_ft)}`);

        const alertBox = document.getElementById("ec-dictation-alert-box");
        if (alertBox) {
            const dueItems = dict.due_items || [];
            if (dueItems.length > 0) {
                const names = dueItems.map((it) => `<strong>${esc(it.icon || "")} ${esc(it.label)}</strong>`).join(", ");
                alertBox.innerHTML = tr("ec.dictation.due_html", { names }, `🔔 <strong>Esedékes havi kézi diktálás:</strong> ${names}`);
                alertBox.style.display = "block";
            } else {
                alertBox.style.display = "none";
            }
        }

        renderUtilityCards(d);
        renderReadingsTable(d.readings || []);
        renderWoodLogsTable(d.wood_logs || []);
        fillSettingsForm(d.settings || null);

        if (Array.isArray(d.sync_backups)) {
            syncBackupsCache = d.sync_backups;
            renderSyncBackupsDropdown();
        }
        if (window.HaLayout && typeof window.HaLayout.applyDictationBadge === "function" && dict.meters_status) {
            window.HaLayout.applyDictationBadge(dict);
        }
    }

    function renderSvgStackedBars(containerId, series, stackDefs, unit = getUiCur()) {
        const el = document.getElementById(containerId);
        if (!el) return;
        if (!series || series.length === 0) {
            el.innerHTML = `<div style="padding:32px 10px; text-align:center; color:var(--muted); font-size:0.84rem;">${esc(tr("ec.rep.chart_no_data", null, "Nincs adat az időszakra."))}</div>`;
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
                const tip = `${p.label} • ${s.label}: ${Math.round(val).toLocaleString(getUiLocale())} ${unit}`;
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
            el.innerHTML = `<div style="padding:32px 10px; text-align:center; color:var(--muted); font-size:0.84rem;">${esc(tr("ec.rep.chart_no_disp", null, "Nincs megjeleníthető adat."))}</div>`;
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
        const nav = rep.navigation || {};
        const claimsSum = rep.export_claims_summary || {};
        const isGrossExport = Boolean(snap.elec_enabled && snap.elec_export_enabled && snap.elec_pv_billing_mode === "gross");

        const subEl = document.getElementById("ec-rep-subtitle");
        if (subEl) subEl.textContent = tr("ec.rep.sub_fmt", { gran: rep.granularity_label || "", win: rep.window_label || "" }, `${rep.granularity_label || ""} • Időszak: ${rep.window_label || ""}`);

        const winBadge = document.getElementById("ec-rep-window-badge");
        if (winBadge) winBadge.textContent = rep.window_label || "—";

        const nextBtn = document.getElementById("ec-rep-next-btn");
        if (nextBtn) {
            nextBtn.disabled = !nav.can_go_next;
            nextBtn.style.opacity = nav.can_go_next ? "1" : "0.45";
        }
        const clrRangeBtn = document.getElementById("ec-rep-clear-range-btn");
        if (clrRangeBtn) clrRangeBtn.style.display = nav.is_custom_range ? "inline-flex" : "none";

        const sInp = document.getElementById("ec-rep-start");
        const eInp = document.getElementById("ec-rep-end");
        if (sInp && !reportCustomStart && rep.window_start) sInp.value = rep.window_start;
        if (eInp && !reportCustomEnd && rep.window_end) eInp.value = rep.window_end;

        // 4 KPI kártya
        document.getElementById("ec-rep-kpi-total").textContent = fmtFt(tot.grand_total_ft);
        document.getElementById("ec-rep-kpi-avg").textContent = tr("ec.rep.kpi_avg", { val: fmtFt(tot.avg_per_bucket_ft) }, `Átlag / aktív egység: ${fmtFt(tot.avg_per_bucket_ft)}`);

        const hvacSubParts = [];
        if (snap.elec_enabled) hvacSubParts.push(tr("ec.rep.hvac_elec_sub", { val: fmtFt(tot.hvac_elec_cost_ft || 0) }));
        if (snap.wood_enabled) hvacSubParts.push(tr("ec.rep.hvac_wood_sub", { q: fmtNum(tot.wood_q, 1, " q"), ft: fmtFt(tot.wood_cost_ft) }));
        if (snap.gas_enabled) hvacSubParts.push(tr("ec.rep.hvac_gas_sub", { val: fmtFt(tot.gas_heating_cost_ft || 0) }));
        document.getElementById("ec-rep-kpi-heat").textContent = fmtFt(tot.hvac_total_cost_ft || 0);
        document.getElementById("ec-rep-kpi-heat-sub").textContent = hvacSubParts.join(" • ") || tr("ec.rep.kpi_hvac_none", null, "Nincs aktív fűtés–hűtés");

        const eTotKwh = Number(tot.elec_total_kwh ?? tot.elec_import_kwh ?? 0);
        const eHeatKwh = Number(tot.elec_heating_kwh ?? 0);
        const eCoolKwh = Number(tot.elec_cooling_kwh ?? 0);
        const eHeatPct = Number(tot.elec_heating_share_pct ?? (eTotKwh > 0.1 ? (eHeatKwh / eTotKwh) * 100 : 0));
        document.getElementById("ec-rep-kpi-elec").textContent = fmtFt(tot.elec_cost_ft);
        document.getElementById("ec-rep-kpi-elec-sub").textContent = snap.elec_export_enabled
            ? tr("ec.rep.elec_sub_exp", { tot: fmtNum(eTotKwh, 1), heat: fmtNum(eHeatKwh, 1), cool: fmtNum(eCoolKwh, 1), imp: fmtNum(tot.elec_import_kwh, 0), exp: fmtNum(tot.elec_export_kwh, 0) })
            : tr("ec.rep.elec_sub_noexp", { tot: fmtNum(eTotKwh, 1, " kWh"), heat: fmtNum(eHeatKwh, 1, " kWh"), pct: fmtNum(eHeatPct, 0, "%"), cool: fmtNum(eCoolKwh, 1, " kWh") });

        const wsSubParts = [];
        if (snap.water_enabled) wsSubParts.push(tr("ec.rep.ws_water", { val: fmtNum(tot.water_m3, 1, " m³") }));
        if (snap.sewage_enabled) wsSubParts.push(tr("ec.rep.ws_sew", { val: fmtNum(tot.sewage_m3, 1, " m³") }));
        document.getElementById("ec-rep-kpi-water").textContent = fmtFt((tot.water_cost_ft || 0) + (tot.sewage_cost_ft || 0));
        document.getElementById("ec-rep-kpi-water-sub").textContent = wsSubParts.join(" • ") || tr("ec.rep.kpi_water_none", null, "Nincs aktív víz/szennyvíz");

        const narEl = document.getElementById("ec-rep-narrative");
        if (narEl) {
            const ps = (nar.paragraphs || []).map((p) => `<p style="margin:0 0 7px 0;">${esc(p)}</p>`).join("");
            narEl.innerHTML = ps || esc(tr("ec.rep.narrative_empty", null, "Nincs szöveges összefoglaló."));
        }
        const hlEl = document.getElementById("ec-rep-highlights");
        if (hlEl) {
            hlEl.innerHTML = (nar.highlights || []).map((h) => `<span class="badge" style="padding:4px 9px;">${esc(h)}</span>`).join("");
        }

        // 1. Költségek halmozott diagram (csak az aktív közművekkel)
        const costDefs = [];
        if (snap.gas_enabled) costDefs.push({ key: "gas_cost_ft", label: tr("roi.lbl.gas", null, "Gáz"), color: "#f97316" });
        if (snap.elec_enabled) costDefs.push({ key: "elec_cost_ft", label: tr("roi.lbl.elec", null, "Villany"), color: "#38bdf8" });
        if (snap.wood_enabled) costDefs.push({ key: "wood_cost_ft", label: tr("ec.util.wood", null, "Tűzifa"), color: "#22c55e" });
        if (snap.water_enabled) costDefs.push({ key: "water_cost_ft", label: tr("ec.util.water", null, "Víz"), color: "#60a5fa" });
        if (snap.sewage_enabled) costDefs.push({ key: "sewage_cost_ft", label: tr("ec.util.sewage", null, "Szennyvíz"), color: "#14b8a6" });
        const costsLeg = document.getElementById("ec-rep-costs-legend");
        if (costsLeg) {
            costsLeg.innerHTML = costDefs.map((d) => `<span style="color:${d.color};">■</span> ${esc(d.label)}`).join(" &nbsp; ");
        }
        renderSvgStackedBars("ec-rep-svg-costs", series, costDefs.length ? costDefs : [{ key: "total_cost_ft", label: tr("ec.rep.leg_total", null, "Összes"), color: "#38bdf8" }], getUiCur());

        // 2. Villamos energia diagram: Összes + Fűtés + Hűtés (+ Kimenő PV ha aktív)
        const elecCard = document.getElementById("ec-rep-elec-chart-card");
        if (elecCard) elecCard.style.display = snap.elec_enabled ? "block" : "none";
        if (snap.elec_enabled) {
            const hasCoolSeries = series.some((p) => Number(p.elec_cooling_kwh || 0) > 0.05);
            const elecBars = [
                { key: "elec_total_kwh", label: tr("ec.rep.leg_all_elec", null, "Összes áram"), color: "#38bdf8" },
                { key: "elec_heating_kwh", label: tr("ec.rep.leg_heat_elec", null, "Fűtési áram"), color: "#f59e0b" },
            ];
            if (hasCoolSeries) {
                elecBars.push({ key: "elec_cooling_kwh", label: tr("ec.rep.leg_cool_elec", null, "Hűtési áram"), color: "#a855f7" });
            }
            if (snap.elec_export_enabled) {
                elecBars.push({ key: "elec_export_kwh", label: tr("ec.rep.leg_pv_out", null, "Kimenő PV"), color: "#22c55e" });
            }
            const elecLeg = document.getElementById("ec-rep-elec-legend");
            if (elecLeg) {
                elecLeg.innerHTML = elecBars.map((b) => `<span style="color:${b.color};">■</span> ${esc(b.label)}`).join(" &nbsp; ");
            }
            const elecSeriesNorm = series.map((p) => Object.assign({}, p, {
                elec_total_kwh: p.elec_total_kwh !== undefined ? p.elec_total_kwh : (p.elec_import_kwh || 0),
                elec_heating_kwh: p.elec_heating_kwh || 0,
                elec_cooling_kwh: p.elec_cooling_kwh || 0,
            }));
            renderSvgGroupedBars("ec-rep-svg-elec", elecSeriesNorm, elecBars, "kWh");
        }

        // 3. Térfogat alapú közművek diagram
        const volDefs = [];
        if (snap.gas_enabled) volDefs.push({ key: "gas_m3", label: tr("ec.util.gas", null, "Földgáz"), color: "#f97316" });
        if (snap.water_enabled) volDefs.push({ key: "water_m3", label: tr("ec.util.water", null, "Víz"), color: "#60a5fa" });
        if (snap.sewage_enabled) volDefs.push({ key: "sewage_m3", label: tr("ec.util.sewage", null, "Szennyvíz"), color: "#14b8a6" });
        const volCard = document.getElementById("ec-rep-vol-chart-card");
        if (volCard) volCard.style.display = volDefs.length ? "block" : "none";
        if (volDefs.length) {
            const volLeg = document.getElementById("ec-rep-vol-legend");
            if (volLeg) {
                volLeg.innerHTML = volDefs.map((v) => `<span style="color:${v.color};">■</span> ${esc(v.label)}`).join(" &nbsp; ");
            }
            renderSvgGroupedBars("ec-rep-svg-vol", series, volDefs, "m³");
        }

        // 4. PV Visszaigénylés összesítő a táblázat fejlécében (havi bruttó esetén)
        const claimSumEl = document.getElementById("ec-rep-claims-summary");
        if (claimSumEl) {
            if (isGrossExport) {
                claimSumEl.style.display = "inline-flex";
                claimSumEl.innerHTML = `
                    <span class="badge" style="background:rgba(16,185,129,0.16); border-color:rgba(16,185,129,0.45); color:#34d399; font-size:0.74rem; padding:4px 8px;" title="${esc(tr("ec.rep.claims_claimed_title"))}">
                        ${tr("ec.rep.claims_claimed_html", { kwh: fmtNum(claimsSum.claimed_kwh || 0, 1, " kWh"), ft: fmtFt(claimsSum.claimed_ft || 0) })}
                    </span>
                    <span class="badge" style="background:rgba(245,158,11,0.14); border-color:rgba(245,158,11,0.45); color:#fbbf24; font-size:0.74rem; padding:4px 8px;" title="${esc(tr("ec.rep.claims_unclaimed_title"))}">
                        ${tr("ec.rep.claims_unclaimed_html", { kwh: fmtNum(claimsSum.unclaimed_kwh || 0, 1, " kWh"), ft: fmtFt(claimsSum.unclaimed_ft || 0) })}
                    </span>
                `;
            } else {
                claimSumEl.style.display = "none";
                claimSumEl.innerHTML = "";
            }
        }

        // 5. Dinamikus idősor táblázat
        const showClaimedCol = Boolean(isGrossExport && rep.granularity === "monthly");
        const thead = document.getElementById("ec-rep-table-thead");
        const tbody = document.getElementById("ec-rep-table-tbody");
        if (thead && tbody) {
            const cols = [{ key: "label", label: tr("charts.table.col_period", null, "Időszak") }];
            if (snap.gas_enabled) cols.push({ key: "gas", label: tr("ec.util.gas", null, "Földgáz") });
            if (snap.elec_enabled) {
                cols.push({ key: "elec_total", label: snap.elec_export_enabled ? tr("ec.rep.col_elec_in_out", null, "Áram össz. (be / ki)") : tr("ec.rep.col_elec_all", null, "Áram összesen") });
                cols.push({ key: "elec_heat", label: tr("ec.rep.col_elec_heat", null, "Fűtési áram") });
                cols.push({ key: "elec_cool", label: tr("ec.rep.col_elec_cool", null, "Hűtési áram") });
                cols.push({ key: "hvac_mech", label: tr("ec.rep.col_hvac_mech", null, "HVAC gépészet") });
                if (showClaimedCol) cols.push({ key: "claimed", label: tr("ec.rep.col_claimed", null, "Visszaigényelve") });
            }
            if (snap.wood_enabled) cols.push({ key: "wood", label: tr("ec.util.wood", null, "Tűzifa") });
            if (snap.water_enabled) cols.push({ key: "water", label: tr("ec.util.water", null, "Víz") });
            if (snap.sewage_enabled) cols.push({ key: "sewage", label: tr("ec.util.sewage", null, "Szennyvíz") });
            cols.push({ key: "hvac_total", label: tr("ec.rep.col_hvac_price", null, "Fűtés–Hűtés ára") });
            cols.push({ key: "total", label: tr("ec.rep.col_total", null, "Összesen") });
            cols.push({ key: "source", label: tr("ec.rep.col_source", null, "Forrás") });

            thead.innerHTML = `
                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                    ${cols.map((c) => `<th style="padding:7px 6px; white-space:nowrap;">${esc(c.label)}</th>`).join("")}
                </tr>
            `;

            const bodyRowsHtml = series.map((p) => {
                const pTotE = Number(p.elec_total_kwh ?? p.elec_import_kwh ?? 0);
                const pHeatE = Number(p.elec_heating_kwh ?? 0);
                const pCoolE = Number(p.elec_cooling_kwh ?? 0);
                const pMechE = Number(p.elec_mech_kwh ?? 0);
                const pHeatPct = Number(p.elec_heating_share_pct ?? (pTotE > 0.1 ? (pHeatE / pTotE) * 100 : 0));
                const pCoolPct = Number(p.elec_cooling_share_pct ?? (pTotE > 0.1 ? (pCoolE / pTotE) * 100 : 0));
                const pExpKwh = Number(p.elec_export_kwh ?? 0);

                const cells = cols.map((c) => {
                    switch (c.key) {
                        case "label":
                            return `<td style="padding:6px; font-weight:600; white-space:nowrap;">${esc(p.label)}</td>`;
                        case "gas":
                            return `<td style="padding:6px; white-space:nowrap;">${fmtNum(p.gas_m3, 1, " m³")} <span style="color:var(--muted);">(${fmtFt(p.gas_cost_ft)})</span></td>`;
                        case "elec_total": {
                            const beKiTxt = snap.elec_export_enabled
                                ? ` <span style="color:var(--muted); font-size:0.74rem;">(${fmtNum(p.elec_import_kwh, 1)} / <span style="color:#34d399;">${fmtNum(pExpKwh, 1)}</span>)</span>`
                                : "";
                            const elecBillLine = `<div style="font-size:0.73rem; color:var(--muted);">${esc(tr("ec.rep.elec_bill_lbl", null, "Villany:"))} <strong>${fmtFt(p.elec_cost_ft)}</strong>${p.elec_export_credit_ft > 0 ? ` <span style="color:#34d399;">${esc(tr("ec.card.pv_credit", { val: fmtFt(p.elec_export_credit_ft) }))}</span>` : ""}</div>`;
                            return `<td style="padding:6px; white-space:nowrap;"><div><strong>${fmtNum(pTotE, 1, " kWh")}</strong>${beKiTxt}</div>${elecBillLine}</td>`;
                        }
                        case "elec_heat":
                            return `<td style="padding:6px; color:#f59e0b; font-weight:600; white-space:nowrap;">${fmtNum(pHeatE, 1, " kWh")}${pHeatE > 0.05 ? ` <span style="opacity:0.8; font-size:0.73rem;">(${fmtNum(pHeatPct, 0, "%")})</span>` : ""}</td>`;
                        case "elec_cool":
                            return `<td style="padding:6px; color:#a855f7; font-weight:600; white-space:nowrap;">${fmtNum(pCoolE, 1, " kWh")}${pCoolE > 0.05 ? ` <span style="opacity:0.8; font-size:0.73rem;">(${fmtNum(pCoolPct, 0, "%")})</span>` : ""}</td>`;
                        case "hvac_mech": {
                            const pMechFt = Number(p.mech_elec_cost_ft ?? 0);
                            const mechHint = ` title="${esc(tr("ec.rep.mech_hint", { mech: fmtNum(pMechE, 2, " kWh"), hvac: fmtFt(p.hvac_elec_cost_ft || 0) }))}"`;
                            return `<td style="padding:6px; white-space:nowrap;"${mechHint}><strong>${fmtNum(pMechE, 1, " kWh")}</strong> <span style="color:var(--muted);">(${fmtFt(pMechFt)})</span></td>`;
                        }
                        case "claimed": {
                            if (pExpKwh <= 0.05) {
                                return `<td style="padding:6px; text-align:center; color:var(--muted);">—</td>`;
                            }
                            const mk = String(p.month_key || p.key || "");
                            const chk = p.export_claimed ? " checked" : "";
                            const potFt = Math.round(pExpKwh * Number(snap.elec_export_price_ft_per_kwh || 5));
                            return `
                                <td style="padding:6px; white-space:nowrap;">
                                    <label style="display:inline-flex; align-items:center; gap:5px; cursor:pointer; font-size:0.75rem;" title="${fmtNum(pExpKwh, 1, " kWh")} ≈ ${fmtFt(potFt)}">
                                        <input type="checkbox"${chk} style="width:auto;" onchange="EnergyCostsViewModule.toggleMonthlyExportClaim('${esc(mk)}', this.checked)">
                                        <span style="color:${p.export_claimed ? "#34d399" : "var(--muted)"};">${p.export_claimed ? fmtFt(p.elec_export_claimed_ft || potFt) : fmtFt(potFt)}</span>
                                    </label>
                                </td>
                            `;
                        }
                        case "wood":
                            return `<td style="padding:6px; white-space:nowrap;">${fmtNum(p.wood_q, 1, " q")} <span style="color:var(--muted);">(${fmtFt(p.wood_cost_ft)})</span></td>`;
                        case "water":
                            return `<td style="padding:6px; white-space:nowrap;">${fmtNum(p.water_m3, 1, " m³")} <span style="color:var(--muted);">(${fmtFt(p.water_cost_ft)})</span></td>`;
                        case "sewage":
                            return `<td style="padding:6px; white-space:nowrap;">${fmtNum(p.sewage_m3, 1, " m³")} <span style="color:var(--muted);">(${fmtFt(p.sewage_cost_ft)})</span></td>`;
                        case "hvac_total":
                            return `<td style="padding:6px; font-weight:700; color:#f59e0b; white-space:nowrap;">${fmtFt(p.hvac_total_cost_ft || 0)}</td>`;
                        case "total":
                            return `<td style="padding:6px; font-weight:700; white-space:nowrap;">${fmtFt(p.total_cost_ft)}</td>`;
                        case "source":
                            return `<td style="padding:6px;"><span class="badge" style="font-size:0.7rem;">${esc(p.source_tag || "—")}</span></td>`;
                        default:
                            return `<td style="padding:6px;">—</td>`;
                    }
                });
                return `<tr style="border-bottom:1px solid rgba(148,163,184,0.14);">${cells.join("")}</tr>`;
            }).join("");

            const eCoolPct = Number(tot.elec_cooling_share_pct ?? (eTotKwh > 0.1 ? (eCoolKwh / eTotKwh) * 100 : 0));
            const sumCells = cols.map((c) => {
                switch (c.key) {
                    case "label": return `<td style="padding:7px 6px; font-weight:700;">${esc(tr("ec.rep.sum_row", null, "ÖSSZESEN"))}</td>`;
                    case "gas": return `<td style="padding:7px 6px; font-weight:700;">${fmtNum(tot.gas_m3, 1, " m³")} (${fmtFt(tot.gas_cost_ft)})</td>`;
                    case "elec_total":
                        return snap.elec_export_enabled
                            ? `<td style="padding:7px 6px; font-weight:700;"><div>${fmtNum(eTotKwh, 1, " kWh")} <span style="font-weight:500; color:var(--muted);">(${fmtNum(tot.elec_import_kwh, 1)} / <span style="color:#34d399;">${fmtNum(tot.elec_export_kwh, 1)}</span>)</span></div><div style="font-size:0.74rem; color:var(--muted);">Villany: ${fmtFt(tot.elec_cost_ft)}</div></td>`
                            : `<td style="padding:7px 6px; font-weight:700;"><div>${fmtNum(eTotKwh, 1, " kWh")}</div><div style="font-size:0.74rem; color:var(--muted);">Villany: ${fmtFt(tot.elec_cost_ft)}</div></td>`;
                    case "elec_heat": return `<td style="padding:7px 6px; font-weight:700; color:#f59e0b;">${fmtNum(eHeatKwh, 1, " kWh")}${eHeatKwh > 0.05 ? ` (${fmtNum(eHeatPct, 0, "%")})` : ""}</td>`;
                    case "elec_cool": return `<td style="padding:7px 6px; font-weight:700; color:#a855f7;">${fmtNum(eCoolKwh, 1, " kWh")}${eCoolKwh > 0.05 ? ` (${fmtNum(eCoolPct, 0, "%")})` : ""}</td>`;
                    case "hvac_mech": return `<td style="padding:7px 6px; font-weight:700;">${fmtNum(tot.elec_mech_kwh || 0, 1, " kWh")} (${fmtFt(tot.mech_elec_cost_ft || 0)})</td>`;
                    case "claimed": {
                        const cc = Number(claimsSum.claimed_months_count || 0);
                        const uc = Number(claimsSum.unclaimed_months_count || 0);
                        return `<td style="padding:7px 6px; font-weight:700; font-size:0.76rem; color:#34d399;">${esc(tr("ec.rep.months_unit", { c: cc, t: cc + uc }))}</td>`;
                    }
                    case "wood": return `<td style="padding:7px 6px; font-weight:700;">${fmtNum(tot.wood_q, 1, " q")} (${fmtFt(tot.wood_cost_ft)})</td>`;
                    case "water": return `<td style="padding:7px 6px; font-weight:700;">${fmtNum(tot.water_m3, 1, " m³")} (${fmtFt(tot.water_cost_ft)})</td>`;
                    case "sewage": return `<td style="padding:7px 6px; font-weight:700;">${fmtNum(tot.sewage_m3, 1, " m³")} (${fmtFt(tot.sewage_cost_ft)})</td>`;
                    case "hvac_total": return `<td style="padding:7px 6px; font-weight:700; color:#f59e0b;">${fmtFt(tot.hvac_total_cost_ft || 0)}</td>`;
                    case "total": return `<td style="padding:7px 6px; font-weight:700; color:var(--accent);">${fmtFt(tot.grand_total_ft)}</td>`;
                    default: return `<td style="padding:7px 6px;"></td>`;
                }
            }).join("");

            tbody.innerHTML = bodyRowsHtml + `<tr style="border-top:2px solid var(--border); background:var(--ha-bg-subpanel);">${sumCells}</tr>`;
        }
    }

    function setReportGranularity(gran) {
        reportGranularity = ["daily", "weekly", "monthly", "yearly"].includes(gran) ? gran : "monthly";
        reportAnchorDate = "";
        reportCustomStart = "";
        reportCustomEnd = "";
        document.querySelectorAll("button[data-ec-gran]").forEach((b) => {
            const active = b.getAttribute("data-ec-gran") === reportGranularity;
            b.classList.toggle("btn-secondary", !active);
        });
        refreshReport(reportGranularity);
    }

    function pageReport(dir) {
        const nav = (lastReport && lastReport.navigation) || {};
        reportCustomStart = "";
        reportCustomEnd = "";
        if (dir < 0 && nav.prev_anchor) {
            reportAnchorDate = nav.prev_anchor;
        } else if (dir > 0 && nav.can_go_next && nav.next_anchor) {
            reportAnchorDate = nav.next_anchor;
        } else {
            return;
        }
        refreshReport(reportGranularity);
    }

    function applyReportCustomRange() {
        const sVal = String(document.getElementById("ec-rep-start")?.value || "").trim();
        const eVal = String(document.getElementById("ec-rep-end")?.value || "").trim();
        if (!sVal || !eVal) {
            if (typeof showToast === "function") showToast(tr("ec.rep.toast_need_dates", null, "⚠️ Add meg a kezdő és a záró dátumot is!"));
            return;
        }
        reportCustomStart = sVal;
        reportCustomEnd = eVal;
        reportAnchorDate = "";
        refreshReport(reportGranularity);
    }

    function resetReportRange() {
        reportAnchorDate = "";
        reportCustomStart = "";
        reportCustomEnd = "";
        refreshReport(reportGranularity);
    }

    function buildReportQueryParams() {
        const qs = new URLSearchParams();
        qs.set("granularity", reportGranularity);
        if (reportCustomStart && reportCustomEnd) {
            qs.set("start_date", reportCustomStart);
            qs.set("end_date", reportCustomEnd);
        } else if (reportAnchorDate) {
            qs.set("anchor_date", reportAnchorDate);
        }
        return qs;
    }

    async function refreshReport(gran = reportGranularity) {
        reportGranularity = gran || reportGranularity;
        try {
            const qs = buildReportQueryParams();
            qs.set("_t", String(Date.now()));
            const res = await fetch(`/api/energy-costs/report?${qs.toString()}`, { cache: "no-store" });
            if (!res.ok) return;
            const rep = await res.json();
            renderReport(rep);
            await refreshDailyAnalysis();
        } catch (err) {
            console.error("Kimutatás betöltési hiba:", err);
        }
    }

    async function toggleMonthlyExportClaim(monthKey, claimed) {
        try {
            const res = await fetch("/api/energy-costs/export-claims", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ month_key: monthKey, claimed: Boolean(claimed) }),
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                if (typeof showToast === "function") showToast(`❌ ${err.detail || "Mentési hiba."}`);
                return;
            }
            if (typeof showToast === "function") {
                showToast(claimed
                    ? tr("ec.rep.toast_claimed", { mk: monthKey })
                    : tr("ec.rep.toast_unclaimed", { mk: monthKey })
                );
            }
            await refresh();
        } catch (err) {
            console.error("Visszaigénylés mentési hiba:", err);
        }
    }

    function downloadReportPdf() {
        const qs = buildReportQueryParams();
        window.open(`/api/reports/energy-costs.pdf?${qs.toString()}`, "_blank");
    }

    function onReadingTypeChange() {
        const sel = document.getElementById("ec-read-type");
        const lbl = document.getElementById("ec-read-val-label");
        const claimedWrap = document.getElementById("ec-read-claimed-wrap");
        if (!sel || !lbl) return;
        const meta = UTILITY_LABELS[sel.value] || { unit: "m³" };
        lbl.textContent = tr("ec.read.val_lbl", { unit: meta.unit }, `Óraállás (${meta.unit})`);
        if (claimedWrap) {
            const isExport = sel.value === "elec_export";
            const isGross = !(lastSummary && lastSummary.settings && lastSummary.settings.elec_pv_billing_mode === "net");
            claimedWrap.style.display = (isExport && isGross) ? "inline-flex" : "none";
        }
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
        const expClaimed = Boolean(utype === "elec_export" && document.getElementById("ec-read-export-claimed")?.checked);

        if (!Number.isFinite(val) || val < 0) {
            if (typeof showToast === "function") showToast(tr("ec.read.toast_invalid", null, "⚠️ Adj meg érvényes, nem negatív óraállást!"));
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
                export_claimed: expClaimed,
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
        const clEl = document.getElementById("ec-read-export-claimed");
        if (clEl) clEl.checked = false;
        if (typeof showToast === "function") showToast(tr("ec.read.toast_saved", null, "✅ Óraállás sikeresen rögzítve!"));
        window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
        await refresh();
    }

    async function deleteReading(id) {
        if (!confirm(tr("ec.read.confirm_del", null, "Törlöd ezt a rögzített óraállást?"))) return;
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
            if (typeof showToast === "function") showToast(tr("ec.wood.toast_invalid", null, "⚠️ Adj meg pozitív tűzifa mennyiséget!"));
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
        if (typeof showToast === "function") showToast(tr("ec.wood.toast_saved", null, "✅ Tűzifa tétel rögzítve!"));
        await refresh();
    }

    async function deleteWoodLog(id) {
        if (!confirm(tr("ec.wood.confirm_del", null, "Törlöd ezt a tűzifa bejegyzést?"))) return;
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
            if (typeof showToast === "function") showToast(tr("ec.set.toast_saved", null, "✅ Energiaköltség beállítások elmentve!"));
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
                window.__eaEnergyCostsSummary = data;
                renderSummary(data);
                window.dispatchEvent(new CustomEvent("ea-energy-summary-updated", { detail: data }));
            }
            if (activeSubTab === "report") {
                await refreshReport(reportGranularity);
            }
        } finally {
            if (btn) btn.disabled = false;
        }
    }


    const METERS_ROWS_SPEC = [
        { key: "gas", icon: "🔥", label: "Földgáz", unit: "m³", kind: "volume", role: "gas_meter" },
        { key: "elec", icon: "⚡", label: "Villany (bejövő)", unit: "kWh", kind: "energy", role: "elec_meter" },
        { key: "elec_export", icon: "☀️", label: "Villany (kimenő / PV)", unit: "kWh", kind: "energy", role: "elec_export_meter" },
        { key: "water", icon: "💧", label: "Víz", unit: "m³", kind: "volume", role: "water_meter" },
        { key: "sewage", icon: "🚰", label: "Szennyvíz", unit: "m³", kind: "volume", role: "sewage_meter" },
    ];
    let metersMetaCache = { settings: null, meters_status: [], available_ha_entities: [], due_count: 0 };

    async function refreshDailyAnalysis() {
        try {
            const qs = new URLSearchParams();
            qs.set("granularity", "daily");
            if (dailyCustomStart && dailyCustomEnd) {
                qs.set("start_date", dailyCustomStart);
                qs.set("end_date", dailyCustomEnd);
            } else {
                qs.set("days", "7");
                if (dailyAnchorDate) qs.set("anchor_date", dailyAnchorDate);
            }
            qs.set("_t", String(Date.now()));
            const res = await fetch(`/api/energy-costs/report?${qs.toString()}`, { cache: "no-store" });
            if (!res.ok) return;
            const dRep = await res.json();
            renderDailyAnalysis(dRep, dRep.settings_snapshot || (lastReport && lastReport.settings_snapshot) || {});
        } catch (err) {
            console.error("Napi elemzés betöltési hiba:", err);
        }
    }

    function pageDaily(dir) {
        const nav = (lastDailyReport && lastDailyReport.navigation) || {};
        dailyCustomStart = "";
        dailyCustomEnd = "";
        if (dir < 0 && nav.prev_anchor) {
            dailyAnchorDate = nav.prev_anchor;
        } else if (dir > 0 && nav.can_go_next && nav.next_anchor) {
            dailyAnchorDate = nav.next_anchor;
        } else {
            return;
        }
        refreshDailyAnalysis();
    }

    function applyDailyCustomRange() {
        const sVal = String(document.getElementById("ec-daily-start")?.value || "").trim();
        const eVal = String(document.getElementById("ec-daily-end")?.value || "").trim();
        if (!sVal || !eVal) {
            if (typeof showToast === "function") showToast(tr("ec.rep.toast_need_daily_dates", null, "⚠️ Add meg a Mettől és Meddig dátumot!"));
            return;
        }
        dailyCustomStart = sVal;
        dailyCustomEnd = eVal;
        dailyAnchorDate = "";
        refreshDailyAnalysis();
    }

    function resetDailyRange() {
        dailyAnchorDate = "";
        dailyCustomStart = "";
        dailyCustomEnd = "";
        refreshDailyAnalysis();
    }

    function renderDailyAnalysis(rep, snap) {
        if (rep && rep.granularity === "daily") {
            lastDailyReport = rep;
        }
        const dailySrc = lastDailyReport;
        const tbody = document.getElementById("ec-rep-daily-tbody");
        const sumEl = document.getElementById("ec-rep-daily-summary");
        const winLbl = document.getElementById("ec-rep-daily-window-lbl");
        if (!tbody) return;

        const nav = (dailySrc && dailySrc.navigation) || {};
        const nextBtn = document.getElementById("ec-daily-next-btn");
        if (nextBtn) {
            nextBtn.disabled = !nav.can_go_next;
            nextBtn.style.opacity = nav.can_go_next ? "1" : "0.45";
        }
        const dsInp = document.getElementById("ec-daily-start");
        const deInp = document.getElementById("ec-daily-end");
        if (dsInp && dailySrc && dailySrc.window_start) dsInp.value = dailySrc.window_start;
        if (deInp && dailySrc && dailySrc.window_end) deInp.value = dailySrc.window_end;
        if (winLbl && dailySrc) {
            winLbl.textContent = tr("ec.rep.daily_win_fmt", { win: dailySrc.window_label || "", n: (dailySrc.series || []).length, custom: nav.is_custom_range ? tr("ec.rep.daily_custom_tag") : "" });
        }

        const srcSeries = (dailySrc && Array.isArray(dailySrc.series))
            ? dailySrc.series.slice().reverse()
            : [];

        if (!srcSeries.length) {
            const emptyDaily = tr("ec.rep.daily_empty", null, "Nincs napi adat a kiválasztott időszakra.");
            tbody.innerHTML = `<tr><td colspan="9" style="padding:12px; color:var(--muted);">${esc(emptyDaily)}</td></tr>`;
            if (sumEl) sumEl.textContent = emptyDaily;
            return;
        }

        let totAllKwh = 0, totHeatKwh = 0, totCoolKwh = 0, totMechKwh = 0, totMechFt = 0, totHvacAllFt = 0, totCost = 0;
        tbody.innerHTML = srcSeries.map((d) => {
            const ds = String(d.start_date || d.key || d.label || "");
            const allKwh = Number(d.elec_total_kwh ?? d.elec_import_kwh ?? 0);
            const heatKwh = Number(d.elec_heating_kwh ?? 0);
            const coolKwh = Number(d.elec_cooling_kwh ?? 0);
            const mechKwh = Number(d.elec_mech_kwh ?? 0);
            const hPct = Number(d.elec_heating_share_pct ?? (allKwh > 0.1 ? Math.min(100, (heatKwh / allKwh) * 100) : 0));
            const cPct = Number(d.elec_cooling_share_pct ?? (allKwh > 0.1 ? Math.min(100, (coolKwh / allKwh) * 100) : 0));
            const impKwh = Number(d.elec_import_kwh ?? 0);
            const expKwh = Number(d.elec_export_kwh ?? 0);
            const mechFt = Number(d.mech_elec_cost_ft ?? 0);
            const hvacTotFt = Number(d.hvac_total_cost_ft ?? 0);
            const cFt = Number(d.total_cost_ft ?? 0);

            totAllKwh += allKwh;
            totHeatKwh += heatKwh;
            totCoolKwh += coolKwh;
            totMechKwh += mechKwh;
            totMechFt += mechFt;
            totHvacAllFt += hvacTotFt;
            totCost += cFt;

            const mixParts = [];
            if (snap.gas_enabled && Number(d.gas_m3 || 0) > 0) mixParts.push(`🔥 ${fmtNum(d.gas_m3, 2, " m³")}`);
            if (snap.wood_enabled && Number(d.wood_q || 0) > 0) mixParts.push(`🪵 ${fmtNum(d.wood_q, 2, " q")}`);
            if (snap.water_enabled && Number(d.water_m3 || 0) > 0) mixParts.push(`💧 ${fmtNum(d.water_m3, 2, " m³")}`);
            if (snap.sewage_enabled && Number(d.sewage_m3 || 0) > 0) mixParts.push(`🚰 ${fmtNum(d.sewage_m3, 2, " m³")}`);

            const heatBar = (snap.elec_enabled && allKwh > 0.1 && heatKwh > 0.05)
                ? `<div style="width:62px; height:4px; border-radius:999px; background:rgba(148,163,184,0.22); overflow:hidden; margin-top:2px;"><div style="width:${Math.min(100, hPct).toFixed(0)}%; height:100%; background:#f59e0b;"></div></div>`
                : "";
            const coolBar = (snap.elec_enabled && allKwh > 0.1 && coolKwh > 0.05)
                ? `<div style="width:62px; height:4px; border-radius:999px; background:rgba(148,163,184,0.22); overflow:hidden; margin-top:2px;"><div style="width:${Math.min(100, cPct).toFixed(0)}%; height:100%; background:#a855f7;"></div></div>`
                : "";

            const elecCell = !snap.elec_enabled
                ? "—"
                : `<div><strong>${fmtNum(allKwh, 1, " kWh")}</strong>${snap.elec_export_enabled ? ` <span style="font-size:0.73rem; color:var(--muted);">(${fmtNum(impKwh, 1)} / <span style="color:#34d399;">${fmtNum(expKwh, 1)}</span>)</span>` : ""}</div><div style="font-size:0.72rem; color:var(--muted);">Villany: ${fmtFt(d.elec_cost_ft || 0)}</div>`;

            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.14);">
                    <td style="padding:6px; font-weight:600; white-space:nowrap;">${esc(ds)}</td>
                    <td style="padding:6px; white-space:nowrap;">${elecCell}</td>
                    <td style="padding:6px; color:#f59e0b; font-weight:600; white-space:nowrap;">
                        ${snap.elec_enabled ? `${fmtNum(heatKwh, 1, " kWh")}${heatKwh > 0.05 ? ` <span style="opacity:0.8; font-size:0.72rem;">(${fmtNum(hPct, 0, "%")})</span>` : ""}` : "—"}
                        ${heatBar}
                    </td>
                    <td style="padding:6px; color:#a855f7; font-weight:600; white-space:nowrap;">
                        ${snap.elec_enabled ? `${fmtNum(coolKwh, 1, " kWh")}${coolKwh > 0.05 ? ` <span style="opacity:0.8; font-size:0.72rem;">(${fmtNum(cPct, 0, "%")})</span>` : ""}` : "—"}
                        ${coolBar}
                    </td>
                    <td style="padding:6px; white-space:nowrap;">${snap.elec_enabled ? `<strong>${fmtNum(mechKwh, 1, " kWh")}</strong> <span style="color:var(--muted);">(${fmtFt(mechFt)})</span>` : "—"}</td>
                    <td style="padding:6px; font-size:0.75rem; color:var(--muted);">${mixParts.length ? mixParts.join(" • ") : "—"}</td>
                    <td style="padding:6px; font-weight:700; color:#f59e0b; white-space:nowrap;">${fmtFt(hvacTotFt)}</td>
                    <td style="padding:6px; font-weight:700; white-space:nowrap;">${fmtFt(cFt)}</td>
                    <td style="padding:6px; text-align:right; white-space:nowrap;">
                        <button type="button" class="btn btn-secondary" style="padding:2px 6px; font-size:0.72rem;" title="Nap szerkesztése / javítása" onclick="EnergyCostsViewModule.openAnomalyModal('${esc(ds)}')">✏️</button>
                    </td>
                </tr>
            `;
        }).join("");

        if (sumEl) {
            const hRatio = totAllKwh > 0.1 ? ((totHeatKwh / totAllKwh) * 100).toFixed(1) : "0.0";
            const avgDayKwh = (totAllKwh / Math.max(1, srcSeries.length)).toFixed(1);
            sumEl.innerHTML = tr("ec.rep.daily_sum_html", { n: srcSeries.length, all: fmtNum(totAllKwh, 1, " kWh"), avg: avgDayKwh, heat: fmtNum(totHeatKwh, 1, " kWh"), ratio: hRatio, cool: fmtNum(totCoolKwh, 1, " kWh"), mech: fmtNum(totMechKwh, 1, " kWh"), mechFt: fmtFt(totMechFt), hvacFt: fmtFt(totHvacAllFt), totFt: fmtFt(totCost) });
        }
    }

    // ==================== HA LTS SZINKRON & VISSZAÁLLÍTÁS ====================

    function renderSyncBackupsDropdown() {
        const sel = document.getElementById("ec-sync-backup-select");
        const restoreBtn = document.getElementById("ec-sync-restore-btn");
        if (!sel) return;
        if (!Array.isArray(syncBackupsCache) || syncBackupsCache.length === 0) {
            sel.innerHTML = `<option value="">${esc(tr("ec.lts.no_backups", null, "Még nincs mentett visszaállítási pont"))}</option>`;
            if (restoreBtn) {
                restoreBtn.disabled = true;
                restoreBtn.style.opacity = "0.5";
            }
            return;
        }
        sel.innerHTML = syncBackupsCache.map((b) =>
            `<option value="${b.id}">${esc(tr("ec.lts.backup_opt", { id: b.id, at: b.created_at, reason: b.reason || tr("ec.lts.backup_default_reason"), days: b.days_count }))}</option>`
        ).join("");
        if (restoreBtn) {
            restoreBtn.disabled = false;
            restoreBtn.style.opacity = "1";
        }
    }

    async function refreshSyncBackups(showNotify = false) {
        try {
            const res = await fetch(`/api/energy-costs/sync/backups?limit=15&_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            if (!res.ok) return;
            const data = await res.json();
            syncBackupsCache = Array.isArray(data.backups) ? data.backups : [];
            renderSyncBackupsDropdown();
            if (showNotify && typeof showToast === "function") {
                showToast(tr("ec.lts.toast_backups_cnt", { n: syncBackupsCache.length }));
            }
        } catch (err) {
            console.error("Mentések betöltési hiba:", err);
        }
    }

    async function runHaLtsSync() {
        const daysBack = parseInt(document.getElementById("ec-sync-days")?.value || "365", 10) || 365;
        const mode = String(document.getElementById("ec-sync-mode")?.value || "fill_missing");
        const btn = document.getElementById("ec-sync-run-btn");
        const resBox = document.getElementById("ec-sync-result-box");

        const modeDesc = mode === "overwrite"
            ? tr("ec.lts.confirm_overwrite")
            : tr("ec.lts.confirm_fill");

        if (!confirm(tr("ec.lts.confirm_prompt", { days: daysBack, desc: modeDesc }))) {
            return;
        }

        if (btn) {
            btn.disabled = true;
            btn.textContent = tr("ec.lts.btn_running", null, "⏳ Szinkronizálás HA-ból...");
        }
        if (resBox) {
            resBox.style.display = "block";
            resBox.style.background = "rgba(14,165,233,0.12)";
            resBox.style.border = "1px solid rgba(14,165,233,0.4)";
            resBox.style.color = "var(--text)";
            resBox.textContent = tr("ec.lts.running_msg");
        }

        try {
            const res = await fetch("/api/energy-costs/sync/ha-lts", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ days_back: daysBack, mode }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                if (resBox) {
                    resBox.style.background = "rgba(239,68,68,0.14)";
                    resBox.style.border = "1px solid rgba(239,68,68,0.45)";
                    resBox.style.color = "#f87171";
                    resBox.textContent = tr("ec.lts.err_prefix", { err: data.detail || tr("ec.lts.err_unknown") });
                }
                return;
            }

            const lines = (data.utilities || []).map((u) =>
                tr("ec.lts.util_line_html", { label: esc(u.label), eid: esc(u.entity_id), upd: u.updated_days, skip: u.skipped_existing, spikes: u.filtered_spikes })
            );
            const bkInfo = data.backup ? tr("ec.lts.backup_created_html", { id: data.backup.id, at: esc(data.backup.created_at) }) : "";
            if (resBox) {
                resBox.style.background = "rgba(16,185,129,0.14)";
                resBox.style.border = "1px solid rgba(16,185,129,0.45)";
                resBox.style.color = "#34d399";
                resBox.innerHTML = `
                    ${tr("ec.lts.done_html", { start: esc(data.start_date), end: esc(data.end_date), days: data.touched_days, spikes: data.filtered_spikes })}
                    <div style="font-size:0.77rem; margin-top:4px; color:var(--text);">${lines.join("<br>")}</div>
                    ${bkInfo ? `<div style="font-size:0.76rem; margin-top:5px; color:var(--muted);">🛡️ ${bkInfo}</div>` : ""}
                `;
            }
            if (typeof showToast === "function") showToast(tr("ec.lts.toast_done", { days: data.touched_days }));
            await refreshSyncBackups(false);
            await refresh();
            if (activeSubTab === "report") await refreshReport(reportGranularity);
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
        } catch (err) {
            if (resBox) {
                resBox.style.background = "rgba(239,68,68,0.14)";
                resBox.style.border = "1px solid rgba(239,68,68,0.45)";
                resBox.style.color = "#f87171";
                resBox.textContent = tr("ec.lts.err_net", { err: err.message });
            }
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = tr("ec.lts.btn_run", null, "🔄 Adatszinkronizálás HA-ból");
            }
        }
    }

    async function restoreSyncBackup() {
        const sel = document.getElementById("ec-sync-backup-select");
        const bkIdRaw = sel ? sel.value : "";
        const bkId = bkIdRaw ? parseInt(bkIdRaw, 10) : null;
        if (!bkId) {
            if (typeof showToast === "function") showToast(tr("ec.lts.toast_no_backup_sel"));
            return;
        }
        const bkLabel = sel.options[sel.selectedIndex]?.textContent || `#${bkId}`;
        if (!confirm(tr("ec.lts.restore_confirm", { label: bkLabel }))) {
            return;
        }

        const btn = document.getElementById("ec-sync-restore-btn");
        if (btn) btn.disabled = true;
        try {
            const res = await fetch("/api/energy-costs/sync/restore", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ backup_id: bkId }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                if (typeof showToast === "function") showToast(`❌ ${data.detail || "Visszaállítási hiba."}`);
                return;
            }
            if (Array.isArray(data.backups)) {
                syncBackupsCache = data.backups;
                renderSyncBackupsDropdown();
            }
            const resBox = document.getElementById("ec-sync-result-box");
            if (resBox) {
                resBox.style.display = "block";
                resBox.style.background = "rgba(245,158,11,0.14)";
                resBox.style.border = "1px solid rgba(245,158,11,0.45)";
                resBox.style.color = "#fbbf24";
                resBox.innerHTML = tr("ec.lts.restore_done_html", { id: data.backup_id, at: esc(data.backup_created_at), days: data.restored_days });
            }
            if (typeof showToast === "function") showToast(tr("ec.lts.toast_restored", { days: data.restored_days }));
            await refresh();
            if (activeSubTab === "report") await refreshReport(reportGranularity);
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    // ==================== KIUGRÓ ADATOK & NAPI SZERKESZTŐ ABLAK ====================

    const DAILY_EDITOR_FIELDS = [
        { key: "elec_meter_kwh", label: "⚡ Villany bejövő (kWh)", group: "elec" },
        { key: "house_consumed_kwh", label: "🏠 Ház összes áram (kWh)", group: "elec" },
        { key: "elec_export_meter_kwh", label: "☀️ Kimenő PV óra (kWh)", group: "elec" },
        { key: "grid_import_kwh", label: "🔌 Hálózati import (kWh)", group: "elec" },
        { key: "grid_export_kwh", label: "↗️ Hálózati export (kWh)", group: "elec" },
        { key: "pv_generated_kwh", label: "🔆 PV termelés (kWh)", group: "elec" },
        { key: "ac_elec_kwh", label: "🔥 Klíma fűtési áram (kWh)", group: "hvac" },
        { key: "direct_elec_kwh", label: "⚡ Direkt fűtési áram (kWh)", group: "hvac" },
        { key: "cooling_elec_kwh", label: "❄️ Hűtési áram (kWh)", group: "hvac" },
        { key: "mech_elec_kwh", label: "⚙️ Gépészet / Fancoil (kWh)", group: "hvac" },
        { key: "heating_delivered_kwh", label: "🌡️ Vízköri hő (kWh)", group: "hvac" },
        { key: "gas_consumed_m3", label: "🔥 Földgáz (m³)", group: "other" },
        { key: "water_consumed_m3", label: "💧 Víz (m³)", group: "other" },
        { key: "sewage_consumed_m3", label: "🚰 Szennyvíz (m³)", group: "other" },
    ];

    function ensureAnomalyModalDom() {
        let modal = document.getElementById("ec-anomaly-modal");
        if (modal) return modal;

        modal = document.createElement("div");
        modal.id = "ec-anomaly-modal";
        modal.setAttribute("role", "dialog");
        modal.setAttribute("aria-modal", "true");
        modal.style.cssText =
            "position:fixed; inset:0; z-index:2600; display:none; align-items:center; justify-content:center; padding:16px; background:rgba(0,0,0,0.66); backdrop-filter:blur(4px); -webkit-backdrop-filter:blur(4px); box-sizing:border-box;";

        modal.innerHTML = `
            <div class="card" style="width:100%; max-width:860px; max-height:90vh; display:flex; flex-direction:column; margin:0; padding:18px; overflow:hidden; box-sizing:border-box;">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; padding-bottom:10px; margin-bottom:12px; border-bottom:1px solid var(--border);">
                    <div>
                        <h2 style="margin:0; border:none; padding:0; font-size:1.08rem;" data-i18n="ec.anom.title">🔍 Kiugró adatok figyelő & Napi adatszerkesztő</h2>
                        <div style="font-size:0.78rem; color:var(--muted); margin-top:2px;" data-i18n="ec.anom.sub">
                            Azonosítsd a hibás/kiugró napokat, keress rá bármely dátumra, javítsd kézzel vagy húzd újra HA-ból egyetlen kattintással.
                        </div>
                    </div>
                    <div style="display:flex; gap:6px; align-items:center;">
                        <button type="button" class="btn btn-secondary" style="padding:5px 10px; font-size:0.78rem;" onclick="EnergyCostsViewModule.loadAnomaliesList()" data-i18n="ec.anom.btn_rescan">🔄 Újraellenőrzés</button>
                        <button type="button" class="btn btn-secondary" style="padding:5px 10px;" onclick="EnergyCostsViewModule.closeAnomalyModal()" aria-label="Close">✕</button>
                    </div>
                </div>

                <div style="overflow-y:auto; padding-right:2px; display:flex; flex-direction:column; gap:12px;">
                    <!-- Kereső bármely napra -->
                    <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center; padding:10px 12px; border-radius:8px; background:var(--ha-bg-subpanel); border:1px solid var(--border);">
                        <strong style="font-size:0.83rem;" data-i18n="ec.anom.search_lbl">🔎 Napra keresés:</strong>
                        <input type="date" id="ec-anom-search-date" value="${todayIso()}" style="padding:5px 8px; font-size:0.82rem; width:auto;">
                        <button type="button" class="btn" style="padding:5px 12px; font-size:0.8rem;" onclick="EnergyCostsViewModule.searchDailyRecord()" data-i18n="ec.anom.btn_load_day">Nap betöltése</button>
                        <span id="ec-anom-count-badge" class="badge" style="margin-left:auto; padding:4px 9px;" data-i18n="ec.anom.scanning">⏳ Vizsgálat...</span>
                    </div>

                    <!-- Kiugró értékeket tartalmazó napok listája -->
                    <div style="border:1px solid var(--border); border-radius:8px; overflow:hidden;">
                        <div style="padding:8px 12px; background:var(--ha-bg-subpanel); border-bottom:1px solid var(--border); font-weight:700; font-size:0.83rem;" data-i18n="ec.anom.list_title">
                            ⚠️ Gyanús / kiugró értékeket tartalmazó napok
                        </div>
                        <div id="ec-anom-list-wrap" style="max-height:210px; overflow-y:auto; padding:8px 10px; font-size:0.8rem;" data-i18n="ec.rep.loading">
                            Betöltés...
                        </div>
                    </div>

                    <!-- Korábban jóváhagyott kiugró napok (visszavonható) -->
                    <div id="ec-anom-approved-box" style="display:none; border:1px solid var(--border); border-radius:8px; overflow:hidden;">
                        <div style="padding:7px 12px; background:var(--ha-bg-subpanel); border-bottom:1px solid var(--border); font-weight:600; font-size:0.79rem; color:#34d399;" data-i18n="ec.anom.approved_title">
                            ✅ Jóváhagyott kiugró napok (EV töltés, hegesztés, medencetöltés stb.)
                        </div>
                        <div id="ec-anom-approved-wrap" style="max-height:130px; overflow-y:auto; padding:6px 10px; font-size:0.77rem;"></div>
                    </div>

                    <!-- Kiválasztott nap szerkesztő -->
                    <div id="ec-anom-editor-card" style="display:none; border:1px solid var(--border); border-radius:8px; padding:12px; background:var(--ha-bg-subpanel);">
                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px; padding-bottom:8px; border-bottom:1px solid var(--border);">
                            <div>
                                <strong id="ec-anom-ed-title" style="font-size:0.92rem;" data-i18n="ec.anom.ed_title_init">✏️ Nap szerkesztése</strong>
                                <span id="ec-anom-ed-meta" style="font-size:0.76rem; color:var(--muted); margin-left:8px;"></span>
                            </div>
                            <button type="button" id="ec-anom-ed-sync-btn" class="btn btn-secondary" style="padding:4px 10px; font-size:0.78rem;" onclick="EnergyCostsViewModule.syncSelectedDayFromHa()" data-i18n="ec.anom.btn_sync_day">
                                🔄 Csak ezt a napot újrahúzom HA-ból
                            </button>
                        </div>

                        <div id="ec-anom-ed-fields" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap:8px; margin-bottom:10px;"></div>

                        <div id="ec-anom-ed-msg" style="display:none; margin-bottom:10px; padding:7px 10px; border-radius:6px; font-size:0.8rem; font-weight:600;"></div>

                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                            <span style="font-size:0.75rem; color:var(--muted);" data-i18n="ec.anom.backup_note">
                                🛡️ Mentés előtt automatikus visszaállítási pont készül (visszavonható a Közműórák fülön).
                            </span>
                            <button type="button" id="ec-anom-ed-save-btn" class="btn" onclick="EnergyCostsViewModule.saveDailyRecordEdit()" data-i18n="ec.anom.btn_save_day">
                                💾 Napi adatok mentése
                            </button>
                        </div>
                    </div>
                </div>
            </div>
        `;

        modal.addEventListener("click", (e) => {
            if (e.target === modal) closeAnomalyModal();
        });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && modal.style.display === "flex") {
                closeAnomalyModal();
            }
        });
        document.body.appendChild(modal);
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(modal);
        return modal;
    }

    async function openAnomalyModal(preselectDate = "") {
        const modal = ensureAnomalyModalDom();
        if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(modal);
        modal.style.display = "flex";
        await loadAnomaliesList();
        if (preselectDate) {
            const inp = document.getElementById("ec-anom-search-date");
            if (inp) inp.value = preselectDate;
            await loadDailyRecordForEdit(preselectDate);
        }
    }

    function closeAnomalyModal() {
        const modal = document.getElementById("ec-anomaly-modal");
        if (modal) modal.style.display = "none";
    }

    async function loadAnomaliesList() {
        const wrap = document.getElementById("ec-anom-list-wrap");
        const badge = document.getElementById("ec-anom-count-badge");
        if (!wrap) return;
        wrap.innerHTML = `<div style="color:var(--muted); padding:6px;">${esc(tr("ec.anom.scanning_list"))}</div>`;
        try {
            const res = await fetch(`/api/energy-costs/anomalies?limit=100&_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            if (!res.ok) {
                wrap.innerHTML = `<div style="color:#f87171;">${esc(tr("ec.anom.load_err"))}</div>`;
                return;
            }
            const data = await res.json();
            const list = Array.isArray(data.anomalies) ? data.anomalies : [];
            if (badge) {
                if (list.length > 0) {
                    badge.className = "badge";
                    badge.style.background = "rgba(239,68,68,0.18)";
                    badge.style.color = "#f87171";
                    badge.textContent = tr("ec.anom.badge_found", { n: list.length, tot: data.total_days_scanned || 0 });
                } else {
                    badge.className = "badge badge-central";
                    badge.style.background = "";
                    badge.style.color = "";
                    badge.textContent = tr("ec.anom.badge_ok", { tot: data.total_days_scanned || 0 });
                }
            }

            const appBox = document.getElementById("ec-anom-approved-box");
            const appWrap = document.getElementById("ec-anom-approved-wrap");
            const appList = Array.isArray(data.approved_items) ? data.approved_items : [];
            if (appBox && appWrap) {
                if (appList.length > 0) {
                    appBox.style.display = "block";
                    appWrap.innerHTML = appList.map((a) => `
                        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; padding:4px 2px; border-bottom:1px solid rgba(148,163,184,0.12);">
                            <div>
                                <strong>${esc(a.date_str)}</strong> • ${esc(a.label)}: <strong>${fmtNum(a.approved_value, 2)} ${esc(a.unit)}</strong>
                                ${a.note ? `<span style="color:var(--muted);"> — ${esc(a.note)}</span>` : ""}
                            </div>
                            <button type="button" class="btn btn-secondary" style="padding:2px 7px; font-size:0.72rem;" onclick="EnergyCostsViewModule.unapproveAnomalyDay('${esc(a.date_str)}', '${esc(a.col)}')">${esc(tr("ec.anom.btn_unapprove"))}</button>
                        </div>
                    `).join("");
                } else {
                    appBox.style.display = "none";
                    appWrap.innerHTML = "";
                }
            }

            if (list.length === 0) {
                wrap.innerHTML = `<div style="color:#34d399; padding:8px 4px;">${esc(tr("ec.anom.all_ok"))}</div>`;
                return;
            }

            wrap.innerHTML = list.map((item) => {
                const tags = (item.issues || []).map((iss) => {
                    const isHigh = iss.severity === "high";
                    const bg = isHigh ? "rgba(239,68,68,0.16)" : "rgba(245,158,11,0.16)";
                    const col = isHigh ? "#f87171" : "#fbbf24";
                    return `<span class="badge" style="background:${bg}; color:${col}; font-size:0.72rem; margin-right:4px;" title="${esc(iss.reason)}">${esc(iss.label)}: <strong>${fmtNum(iss.value, 2)} ${esc(iss.unit)}</strong> (${esc(iss.reason)})</span>`;
                }).join("");
                return `
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; padding:7px 4px; border-bottom:1px solid rgba(148,163,184,0.16);">
                        <div style="display:flex; flex-direction:column; gap:4px; min-width:200px; flex:1;">
                            <strong style="font-size:0.84rem;">📅 ${esc(item.date_str)}</strong>
                            <div style="display:flex; flex-wrap:wrap; gap:4px;">${tags}</div>
                        </div>
                        <div style="display:flex; gap:6px; flex-shrink:0; flex-wrap:wrap;">
                            <button type="button" class="btn btn-secondary" style="padding:4px 9px; font-size:0.76rem; border-color:rgba(16,185,129,0.5); color:#34d399;" title="${esc(tr("ec.anom.approve_title"))}" onclick="EnergyCostsViewModule.approveAnomalyDay('${esc(item.date_str)}')">${esc(tr("ec.anom.btn_approve"))}</button>
                            <button type="button" class="btn btn-secondary" style="padding:4px 9px; font-size:0.76rem;" onclick="EnergyCostsViewModule.loadDailyRecordForEdit('${esc(item.date_str)}')">${esc(tr("ec.anom.btn_edit"))}</button>
                            <button type="button" class="btn" style="padding:4px 9px; font-size:0.76rem;" onclick="EnergyCostsViewModule.syncDayDirectlyFromAnomalies('${esc(item.date_str)}')">${esc(tr("ec.anom.btn_ha_sync"))}</button>
                        </div>
                    </div>
                `;
            }).join("");
        } catch (err) {
            wrap.innerHTML = `<div style="color:#f87171;">Hálózati hiba: ${esc(err.message)}</div>`;
        }
    }

    function searchDailyRecord() {
        const dStr = String(document.getElementById("ec-anom-search-date")?.value || "").trim();
        if (!dStr) {
            if (typeof showToast === "function") showToast("⚠️ Válassz ki egy dátumot!");
            return;
        }
        loadDailyRecordForEdit(dStr);
    }

    async function loadDailyRecordForEdit(dateStr) {
        const card = document.getElementById("ec-anom-editor-card");
        const titleEl = document.getElementById("ec-anom-ed-title");
        const metaEl = document.getElementById("ec-anom-ed-meta");
        const fieldsEl = document.getElementById("ec-anom-ed-fields");
        const msgEl = document.getElementById("ec-anom-ed-msg");
        if (!card || !fieldsEl) return;

        currentEditorDate = String(dateStr || "").slice(0, 10);
        const searchInp = document.getElementById("ec-anom-search-date");
        if (searchInp) searchInp.value = currentEditorDate;

        card.style.display = "block";
        if (msgEl) msgEl.style.display = "none";
        if (titleEl) titleEl.textContent = tr("ec.anom.ed_title", { date: currentEditorDate });
        if (metaEl) metaEl.textContent = "Betöltés...";

        try {
            const res = await fetch(`/api/energy-costs/daily-record?date_str=${encodeURIComponent(currentEditorDate)}&_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                if (metaEl) metaEl.textContent = data.detail || "Betöltési hiba";
                return;
            }
            const vals = data.values || {};
            if (metaEl) {
                metaEl.textContent = data.exists
                    ? tr("ec.anom.ed_exists", { n: data.samples_count || 0 })
                    : tr("ec.anom.ed_new");
            }

            fieldsEl.innerHTML = DAILY_EDITOR_FIELDS
                .filter((f) => Object.prototype.hasOwnProperty.call(vals, f.key))
                .map((f) => `
                    <div class="field" style="margin:0;">
                        <label for="ec-ed-f-${f.key}" style="font-size:0.75rem;">${esc(tr(`ec.anom.f.${f.key}`, null, f.label))}</label>
                        <input type="number" step="0.01" min="0" id="ec-ed-f-${f.key}" value="${Number(vals[f.key] || 0)}" style="padding:5px 7px; font-size:0.82rem;">
                    </div>
                `).join("");
        } catch (err) {
            if (metaEl) metaEl.textContent = `Hiba: ${err.message}`;
        }
    }

    async function saveDailyRecordEdit() {
        if (!currentEditorDate) return;
        const btn = document.getElementById("ec-anom-ed-save-btn");
        const msgEl = document.getElementById("ec-anom-ed-msg");
        if (btn) btn.disabled = true;

        const values = {};
        DAILY_EDITOR_FIELDS.forEach((f) => {
            const inp = document.getElementById(`ec-ed-f-${f.key}`);
            if (!inp) return;
            const n = parseFloat(inp.value);
            if (Number.isFinite(n) && n >= 0) {
                values[f.key] = n;
            }
        });

        try {
            const res = await fetch("/api/energy-costs/daily-record", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ date_str: currentEditorDate, values }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                if (msgEl) {
                    msgEl.style.display = "block";
                    msgEl.style.background = "rgba(239,68,68,0.14)";
                    msgEl.style.color = "#f87171";
                    msgEl.textContent = `❌ ${data.detail || "Mentési hiba."}`;
                }
                return;
            }
            if (msgEl) {
                msgEl.style.display = "block";
                msgEl.style.background = "rgba(16,185,129,0.14)";
                msgEl.style.color = "#34d399";
                msgEl.textContent = tr("ec.anom.ed_saved", { date: currentEditorDate, bk: data.backup ? tr("ec.anom.ed_saved_bk", { id: data.backup.id }) : "" });
            }
            if (typeof showToast === "function") showToast(tr("ec.anom.ed_saved_toast", { date: currentEditorDate }));
            await loadAnomaliesList();
            await refreshSyncBackups(false);
            await refresh();
            if (activeSubTab === "report") await refreshReport(reportGranularity);
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function approveAnomalyDay(dateStr, col = null, value = null) {
        const reason = prompt(tr("ec.anom.approve_prompt", { date: dateStr }), "");
        if (reason === null) return;
        const cleanNote = String(reason || "").trim() || tr("ec.anom.approve_default_note");
        try {
            const res = await fetch("/api/energy-costs/anomalies/approve", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({
                    date_str: dateStr,
                    col,
                    value,
                    note: cleanNote,
                }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                if (typeof showToast === "function") showToast(`❌ ${data.detail || "Jóváhagyási hiba."}`);
                return;
            }
            if (typeof showToast === "function") showToast(tr("ec.anom.approve_toast", { date: dateStr, note: cleanNote }));
            await loadAnomaliesList();
        } catch (err) {
            if (typeof showToast === "function") showToast(`❌ Hálózati hiba: ${err.message}`);
        }
    }

    async function unapproveAnomalyDay(dateStr, col = null) {
        try {
            const res = await fetch("/api/energy-costs/anomalies/unapprove", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ date_str: dateStr, col }),
            });
            if (!res.ok) {
                if (typeof showToast === "function") showToast(tr("ec.anom.unapprove_err"));
                return;
            }
            if (typeof showToast === "function") showToast(tr("ec.anom.unapprove_toast", { date: dateStr }));
            await loadAnomaliesList();
        } catch (err) {
            if (typeof showToast === "function") showToast(`❌ Hálózati hiba: ${err.message}`);
        }
    }

    async function syncSelectedDayFromHa() {
        if (!currentEditorDate) return;
        await syncDayDirectlyFromAnomalies(currentEditorDate);
    }

    async function syncDayDirectlyFromAnomalies(dateStr) {
        const msgEl = document.getElementById("ec-anom-ed-msg");
        const btn = document.getElementById("ec-anom-ed-sync-btn");
        if (btn) btn.disabled = true;
        try {
            const res = await fetch("/api/energy-costs/daily-record/sync-ha", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ date_str: dateStr }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                if (typeof showToast === "function") showToast(`❌ ${data.detail || "HA szinkron hiba."}`);
                if (msgEl) {
                    msgEl.style.display = "block";
                    msgEl.style.background = "rgba(239,68,68,0.14)";
                    msgEl.style.color = "#f87171";
                    msgEl.textContent = `❌ ${data.detail || "HA szinkron hiba."}`;
                }
                return;
            }
            if (typeof showToast === "function") showToast(tr("ec.anom.ed_synced_toast", { date: dateStr }));
            await loadAnomaliesList();
            await loadDailyRecordForEdit(dateStr);
            if (msgEl) {
                msgEl.style.display = "block";
                msgEl.style.background = "rgba(16,185,129,0.14)";
                msgEl.style.color = "#34d399";
                msgEl.textContent = tr("ec.anom.ed_synced_msg", { date: dateStr });
            }
            await refreshSyncBackups(false);
            await refresh();
            if (activeSubTab === "report") await refreshReport(reportGranularity);
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    function updateMetersRowStates() {
        METERS_ROWS_SPEC.forEach((spec) => {
            const k = spec.key;
            const enEl = document.getElementById(`ec-m-${k}-enabled`);
            const srcEl = document.getElementById(`ec-m-${k}-source`);
            const eidEl = document.getElementById(`ec-m-${k}-entity`);
            const dayEl = document.getElementById(`ec-m-${k}-day`);
            const rowEl = document.getElementById(`ec-m-row-${k}`);

            const enabled = Boolean(enEl && enEl.checked);
            let isMirror = false;
            if (k === "sewage") {
                const smEl = document.getElementById("ec-m-sewage-mode");
                if (smEl) {
                    smEl.disabled = !enabled;
                    isMirror = smEl.value === "water_mirror";
                }
            }
            if (k === "elec") {
                const pvEl = document.getElementById("ec-m-elec-pvmode");
                if (pvEl) pvEl.disabled = !enabled;
            }
            const dis = (!enabled) || isMirror;
            if (srcEl) { srcEl.disabled = dis; srcEl.style.opacity = dis ? "0.45" : "1"; }
            if (eidEl) {
                const manOnly = srcEl && srcEl.value === "manual";
                eidEl.disabled = dis || manOnly;
                eidEl.style.opacity = (dis || manOnly) ? "0.45" : "1";
            }
            if (dayEl) { dayEl.disabled = dis; dayEl.style.opacity = dis ? "0.45" : "1"; }
            if (rowEl) rowEl.style.opacity = enabled ? "1" : "0.62";
        });
    }

    function buildMetersEntityOptions(spec, selEid, effEid) {
        const avail = Array.isArray(metersMetaCache.available_ha_entities) ? metersMetaCache.available_ha_entities : [];
        const sel = String(selEid || "").trim();
        const eff = String(effEid || "").trim();
        const isMatch = (ent) => {
            const u = String(ent.unit || "").toLowerCase().replace(/\s+/g, "");
            if (ent.role && ent.role === spec.role) return true;
            return spec.kind === "energy" ? ["kwh", "wh", "mwh", "mj"].includes(u) : ["m³", "m3", "l", "liter", "ft³", "ccf"].includes(u);
        };
        const pref = [], oth = [];
        avail.forEach((ent) => (isMatch(ent) ? pref : oth).push(ent));
        const fmtOpt = (ent) => {
            const uTxt = ent.unit ? ` [${ent.unit}]` : "";
            const stTxt = (ent.state !== null && ent.state !== undefined && ent.state !== "") ? ` (${ent.state})` : "";
            const nm = ent.friendly_name && ent.friendly_name !== ent.entity_id ? `${ent.friendly_name} — ${ent.entity_id}` : ent.entity_id;
            return `<option value="${esc(ent.entity_id)}"${ent.entity_id === sel ? " selected" : ""}>${esc(nm + uTxt + stTxt)}</option>`;
        };
        const emptyLbl = (!sel && eff) ? tr("ec.meters.opt_auto_role", { eid: eff }) : tr("ec.meters.opt_manual_only");
        let html = `<option value=""${!sel ? " selected" : ""}>${esc(emptyLbl)}</option>`;
        let found = !sel;
        if (pref.length) {
            html += `<optgroup label="${esc(tr("ec.meters.optgrp_pref", { unit: spec.unit }))}">`;
            pref.forEach((ent) => { if (ent.entity_id === sel) found = true; html += fmtOpt(ent); });
            html += `</optgroup>`;
        }
        if (oth.length) {
            html += `<optgroup label="${esc(tr("ec.meters.optgrp_other"))}">`;
            oth.forEach((ent) => { if (ent.entity_id === sel) found = true; html += fmtOpt(ent); });
            html += `</optgroup>`;
        }
        if (sel && !found) html += `<option value="${esc(sel)}" selected>${esc(sel)} ${esc(tr("ec.meters.opt_saved_tag"))}</option>`;
        return html;
    }

    function renderMetersTabTable() {
        const tbody = document.getElementById("ec-meters-tbody");
        const badge = document.getElementById("ec-meters-summary-badge");
        const cfg = metersMetaCache.settings;
        if (!tbody || !cfg) return;

        const stByKey = {};
        (metersMetaCache.meters_status || []).forEach((it) => { stByKey[it.utility_type] = it; });

        if (badge) {
            const dueCnt = Number(metersMetaCache.due_count || 0);
            if (dueCnt > 0) {
                badge.className = "badge";
                badge.style.background = "rgba(249,115,22,0.2)";
                badge.style.color = "#fb923c";
                badge.textContent = tr("ec.meters.badge_due", { n: dueCnt }, `🔔 ${dueCnt} diktálás esedékes`);
            } else {
                badge.className = "badge badge-central";
                badge.style.background = "";
                badge.style.color = "";
                badge.textContent = tr("ec.meters.badge_ok", null, "✅ Minden mérő naprakész");
            }
        }

        tbody.innerHTML = METERS_ROWS_SPEC.map((spec) => {
            const k = spec.key;
            const enabled = Boolean(cfg[`${k}_enabled`]);
            const rawSrc = String(cfg[`${k}_source_mode`] || "hybrid");
            const src = rawSrc === "auto" ? "hybrid" : rawSrc;
            const eid = String(cfg[`${k}_entity_id`] || "");
            const dayVal = Number(cfg[`${k}_dictation_day`] || 1);
            const stItem = stByKey[k] || null;
            const effEid = stItem ? (stItem.effective_entity_id || "") : "";

            let extraHtml = "";
            if (k === "elec") {
                const pv = String(cfg.elec_pv_billing_mode || "gross");
                extraHtml = `<div style="margin-top:5px;"><select id="ec-m-elec-pvmode" style="width:100%; padding:5px 7px; font-size:0.78rem;"><option value="gross"${pv === "gross" ? " selected" : ""}>${esc(tr("ec.meters.pv_gross_opt"))}</option><option value="net"${pv === "net" ? " selected" : ""}>${esc(tr("ec.meters.pv_net_opt"))}</option></select></div>`;
            } else if (k === "sewage") {
                const sm = String(cfg.sewage_mode || "water_mirror");
                extraHtml = `<div style="margin-top:5px;"><select id="ec-m-sewage-mode" onchange="EnergyCostsViewModule.onMetersTabInput()" style="width:100%; padding:5px 7px; font-size:0.78rem;"><option value="water_mirror"${sm === "water_mirror" ? " selected" : ""}>${esc(tr("ec.set.sew_mirror"))}</option><option value="separate_meter"${sm === "separate_meter" ? " selected" : ""}>${esc(tr("ec.set.sew_separate"))}</option></select></div>`;
            }

            let stBadge = `<span class="badge">${esc(tr("ec.meters.st_off"))}</span>`;
            if (stItem) {
                if (stItem.tracking_mode === "water_mirror") stBadge = `<span class="badge badge-central">${esc(tr("ec.meters.st_mirror"))}</span>`;
                else if (stItem.tracking_mode === "ha_auto") stBadge = `<span class="badge badge-central">${esc(tr("ec.meters.st_ha_auto", { day: stItem.dictation_day }))}</span>`;
                else if (stItem.tracking_mode === "manual_dictation") {
                    stBadge = stItem.is_due
                        ? `<span class="badge" style="background:rgba(249,115,22,0.2); color:#fb923c;">${esc(tr("ec.meters.st_due"))}</span>`
                        : (stItem.recorded_this_cycle ? `<span class="badge badge-central">${esc(tr("ec.meters.st_man_done"))}</span>` : `<span class="badge badge-win">${esc(tr("ec.meters.st_man_day", { day: stItem.dictation_day }))}</span>`);
                }
            }
            const lastTxt = (stItem && stItem.last_reading_value !== null && stItem.last_reading_value !== undefined)
                ? `${fmtNum(stItem.last_reading_value, 2)} ${esc(stItem.unit || "")} (${esc(stItem.last_reading_date || "—")})`
                : esc(tr("ec.meters.no_reading"));
            const utilLbl = tr(`ec.util.${k}`, null, spec.label);

            return `
                <tr id="ec-m-row-${k}" style="border-bottom:1px solid rgba(148,163,184,0.16); vertical-align:top;">
                    <td style="padding:9px 6px; white-space:nowrap;">
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600; color:var(--text);">
                            <input type="checkbox" id="ec-m-${k}-enabled"${enabled ? " checked" : ""} onchange="EnergyCostsViewModule.onMetersTabInput()" style="width:auto;">
                            <span>${spec.icon} ${esc(utilLbl)}</span>
                        </label>
                    </td>
                    <td style="padding:9px 6px;">
                        <select id="ec-m-${k}-source" onchange="EnergyCostsViewModule.onMetersTabInput()" style="width:100%; padding:6px 8px; font-size:0.8rem;">
                            <option value="hybrid"${src === "hybrid" ? " selected" : ""}>${esc(tr("ec.meters.src_hybrid"))}</option>
                            <option value="ha"${src === "ha" ? " selected" : ""}>${esc(tr("ec.meters.src_ha"))}</option>
                            <option value="manual"${src === "manual" ? " selected" : ""}>${esc(tr("ec.meters.src_manual"))}</option>
                        </select>
                        ${extraHtml}
                    </td>
                    <td style="padding:9px 6px;">
                        <select id="ec-m-${k}-entity" style="width:100%; max-width:300px; padding:6px 8px; font-size:0.8rem;">
                            ${buildMetersEntityOptions(spec, eid, effEid)}
                        </select>
                    </td>
                    <td style="padding:9px 6px; white-space:nowrap;">
                        <div style="display:inline-flex; align-items:center; gap:5px;">
                            <span style="font-size:0.76rem; color:var(--muted);">${esc(tr("ec.meters.day_prefix"))}</span>
                            <input type="number" id="ec-m-${k}-day" min="1" max="28" value="${dayVal}" style="width:62px; padding:5px 7px; font-size:0.82rem; text-align:center;">
                            <span style="font-size:0.76rem; color:var(--muted);">${esc(tr("ec.meters.day_suffix"))}</span>
                        </div>
                    </td>
                    <td style="padding:9px 6px;">
                        <div>${stBadge}</div>
                        <div style="font-size:0.73rem; color:var(--muted); margin-top:2px;">${lastTxt}</div>
                    </td>
                </tr>
            `;
        }).join("");
        updateMetersRowStates();
    }

    function onMetersTabInput() {
        updateMetersRowStates();
    }

    async function refreshMetersTab(showNotify = false) {
        try {
            const res = await fetch(`/api/energy-costs/meter-config?_t=${Date.now()}`, { cache: "no-store", credentials: "same-origin" });
            if (!res.ok) return;
            const data = await res.json();
            metersMetaCache = {
                settings: data.settings || null,
                meters_status: data.meters_status || [],
                available_ha_entities: data.available_ha_entities || [],
                due_count: Number(data.due_count || 0),
            };
            renderMetersTabTable();
            if (showNotify && typeof showToast === "function") showToast(tr("ec.meters.toast_refreshed", null, "✅ Közmű mérőbeállítások frissítve."));
        } catch (err) {
            console.error("Mérőbeállítások betöltési hiba:", err);
        }
    }

    async function saveMetersTab() {
        const msgEl = document.getElementById("ec-meters-msg");
        const btn = document.getElementById("ec-meters-save-btn");
        if (btn) btn.disabled = true;
        if (msgEl) msgEl.style.display = "none";

        const gB = (id) => Boolean(document.getElementById(id)?.checked);
        const gV = (id, fb = "") => String(document.getElementById(id)?.value ?? fb);
        const gD = (id) => Math.max(1, Math.min(28, parseInt(gV(id, "1"), 10) || 1));

        const payload = {
            gas_enabled: gB("ec-m-gas-enabled"),
            gas_source_mode: gV("ec-m-gas-source", "hybrid"),
            gas_entity_id: gV("ec-m-gas-entity", ""),
            gas_dictation_day: gD("ec-m-gas-day"),
            elec_enabled: gB("ec-m-elec-enabled"),
            elec_source_mode: gV("ec-m-elec-source", "hybrid"),
            elec_entity_id: gV("ec-m-elec-entity", ""),
            elec_dictation_day: gD("ec-m-elec-day"),
            elec_pv_billing_mode: gV("ec-m-elec-pvmode", "gross"),
            elec_export_enabled: gB("ec-m-elec_export-enabled"),
            elec_export_source_mode: gV("ec-m-elec_export-source", "hybrid"),
            elec_export_entity_id: gV("ec-m-elec_export-entity", ""),
            elec_export_dictation_day: gD("ec-m-elec_export-day"),
            water_enabled: gB("ec-m-water-enabled"),
            water_source_mode: gV("ec-m-water-source", "hybrid"),
            water_entity_id: gV("ec-m-water-entity", ""),
            water_dictation_day: gD("ec-m-water-day"),
            sewage_enabled: gB("ec-m-sewage-enabled"),
            sewage_mode: gV("ec-m-sewage-mode", "water_mirror"),
            sewage_source_mode: gV("ec-m-sewage-source", "hybrid"),
            sewage_entity_id: gV("ec-m-sewage-entity", ""),
            sewage_dictation_day: gD("ec-m-sewage-day"),
        };

        try {
            const res = await fetch("/api/energy-costs/meter-config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify(payload),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                if (msgEl) {
                    msgEl.style.display = "block";
                    msgEl.style.background = "rgba(239,68,68,0.14)";
                    msgEl.style.color = "#f87171";
                    msgEl.textContent = data.detail || "Mentési hiba.";
                }
                return;
            }
            if (data.settings) metersMetaCache.settings = data.settings;
            if (data.alerts) {
                metersMetaCache.meters_status = data.alerts.meters_status || [];
                metersMetaCache.due_count = Number(data.alerts.due_count || 0);
                if (window.HaLayout && typeof window.HaLayout.applyDictationBadge === "function") {
                    window.HaLayout.applyDictationBadge(data.alerts);
                }
            }
            renderMetersTabTable();
            if (msgEl) {
                msgEl.style.display = "block";
                msgEl.style.background = "rgba(16,185,129,0.14)";
                msgEl.style.border = "1px solid rgba(16,185,129,0.45)";
                msgEl.style.color = "#34d399";
                msgEl.textContent = tr("ec.meters.toast_saved");
            }
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));
            if (typeof showToast === "function") showToast(tr("ec.meters.toast_saved", null, "✅ Közmű mérő- és diktálási beállítások elmentve!"));
            await refresh();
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
            navBtnEl.innerHTML = `<span class="ha-nav-icon">${ICON_COSTS}</span><span class="ha-nav-label">${esc(tr("nav.energy_costs", null, "Energiaköltségek"))}</span>`;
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

        if (viewEl && window.I18n && typeof window.I18n.apply === "function") {
            window.I18n.apply(viewEl);
        }

        window.addEventListener("ea-lang-changed", () => {
            if (navBtnEl) {
                const lbl = navBtnEl.querySelector(".ha-nav-label");
                if (lbl) lbl.textContent = tr("nav.energy_costs", null, "Energiaköltségek");
            }
            if (viewEl && window.I18n && typeof window.I18n.apply === "function") {
                window.I18n.apply(viewEl);
            }
            onReadingTypeChange();
            if (viewEl && viewEl.style.display !== "none") {
                if (lastSummary) renderSummary(lastSummary);
                if (activeSubTab === "report" && lastReport) renderReport(lastReport);
                if (activeSubTab === "meters") renderMetersTabTable();
            }
            const anomModal = document.getElementById("ec-anomaly-modal");
            if (anomModal && window.I18n && typeof window.I18n.apply === "function") {
                window.I18n.apply(anomModal);
            }
        });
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
        refreshMetersTab,
        saveMetersTab,
        onMetersTabInput,
        pageReport,
        applyReportCustomRange,
        resetReportRange,
        toggleMonthlyExportClaim,
        pageDaily,
        applyDailyCustomRange,
        resetDailyRange,
        refreshDailyAnalysis,
        refreshSyncBackups,
        runHaLtsSync,
        restoreSyncBackup,
        openAnomalyModal,
        closeAnomalyModal,
        loadAnomaliesList,
        searchDailyRecord,
        loadDailyRecordForEdit,
        saveDailyRecordEdit,
        syncSelectedDayFromHa,
        syncDayDirectlyFromAnomalies,
        approveAnomalyDay,
        unapproveAnomalyDay,
    };
})();
