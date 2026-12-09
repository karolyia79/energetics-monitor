window.RoiViewModule = (() => {
    let initialized = false;
    let navBtnEl = null;
    let viewEl = null;
    let lastCatalogRows = [];
    let lastTelemetryMix = null;

    const ICON_ROI = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M14.5 9.5a2.5 2.5 0 0 0-5 0c0 2 5 1.5 5 4a2.5 2.5 0 0 1-5 0"/><line x1="12" y1="6" x2="12" y2="7.5"/><line x1="12" y1="16.5" x2="12" y2="18"/></svg>`;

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

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function getUiCur() {
        return (window.I18n && typeof window.I18n.getCurrency === "function")
            ? window.I18n.getCurrency()
            : "Ft";
    }

    function curUnitDigits(defaultForFt = 1) {
        const c = getUiCur().toLowerCase();
        return (c === "ft" || c === "huf" || c === "jpy" || c === "krw") ? defaultForFt : 2;
    }

    function fmtFt(val) {
        if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
        return `${Math.round(Number(val)).toLocaleString(getUiLocale())} ${getUiCur()}`;
    }

    function getAllTopViews() {
        const workspace = document.getElementById("ha-main-workspace") || document.body;
        return Array.from(workspace.querySelectorAll("[id^='view-']"));
    }

    function hideRoiView() {
        if (viewEl) {
            viewEl.style.display = "none";
        }
        if (navBtnEl) {
            navBtnEl.classList.remove("ha-nav-active", "active");
            navBtnEl.classList.add("btn-secondary");
        }
    }

    function showRoiView(focusRecKey = "") {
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
        if (window.AnalysisViewModule && typeof window.AnalysisViewModule.hideAnalysisView === "function") {
            window.AnalysisViewModule.hideAnalysisView();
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
        refresh(focusRecKey);
    }

    function buildSkeletonHtml() {
        return `
            <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; margin-bottom:16px;">
                <div>
                    <h1 style="margin:0; font-size:1.35rem; font-weight:600;" data-i18n="roi.title">💰 Energiaárak, Fűtési Mix & Megtérülés (ROI)</h1>
                    <div style="font-size:0.84rem; color:var(--muted); margin-top:3px;" data-i18n="roi.subtitle">
                        A valós fa / gáz / klíma / direkt fűtési megoszlás, a téli napelem-elszámolás és a beruházási költségek (anyag + munkadíj) központi beállítása.
                    </div>
                </div>
                <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                    <button type="button" class="btn btn-secondary" onclick="EnergyCostsViewModule && EnergyCostsViewModule.showEnergyCostsView()" data-i18n="roi.btn.costs">🧾 Energiaköltségek & Rezsi</button>
                    <button type="button" class="btn btn-secondary" onclick="AnalysisViewModule && AnalysisViewModule.showAnalysisView()" data-i18n="roi.btn.analysis">📊 Ugrás az Elemzéshez</button>
                    <button type="button" class="btn" onclick="RoiViewModule.refresh()" data-i18n="roi.btn.refresh">🔄 Frissítés</button>
                </div>
            </div>

            <!-- 4 KPI Kártya -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="roi.kpi.unit_title">🔥 Súlyozott hasznos hőár</div>
                    <div id="roi-kpi-unit-price" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">—</div>
                    <div id="roi-kpi-unit-sub" style="font-size:0.79rem; color:var(--muted);" data-i18n="roi.kpi.unit_sub_init">Fa: — • Gáz: — • Klíma: — • Direkt: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="roi.kpi.annual_title">🧾 Becsült éves fűtési költség</div>
                    <div id="roi-kpi-annual-cost" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">—</div>
                    <div id="roi-kpi-annual-sub" style="font-size:0.79rem; color:var(--muted);" data-i18n="roi.kpi.annual_sub_init">Tűzifa: — q • Gáz: — m³ • Villany: — kWh</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="roi.kpi.inv_title">🛠️ Rögzített beruházási terv</div>
                    <div id="roi-kpi-total-inv" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">0</div>
                    <div id="roi-kpi-total-save" style="font-size:0.79rem; color:var(--muted);">—</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);" data-i18n="roi.kpi.payback_title">⏱️ Átlagos portfólió megtérülés</div>
                    <div id="roi-kpi-avg-payback" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;" data-i18n="roi.kpi.payback_none">— év</div>
                    <div id="roi-kpi-10y-net" style="font-size:0.79rem; color:var(--muted);" data-i18n="roi.kpi.net10_init">10 éves nettó egyenleg: —</div>
                </div>
            </div>

            <!-- Energiaárak, Fűtési Mix és PV elszámolás -->
            <div class="card" style="margin-bottom:16px;">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;" data-i18n="roi.sec.mix_title">⚙️ 4-ágú Fűtési Megoszlás, PV-elszámolás & Energiaárak</h2>
                        <div style="font-size:0.77rem; color:var(--muted); margin-top:2px;" data-i18n-html="roi.sec.mix_sub_html">
                            A gáz-, tűzifa- és villanyárak automatikusan szinkronizálódnak az <strong>Energiaköltségek</strong> rezsi monitorral.
                        </div>
                    </div>
                    <button type="button" id="roi-save-settings-btn" class="btn" onclick="RoiViewModule.saveSettings()" data-i18n="roi.btn.save_settings">💾 Beállítások mentése & Újraszámítás</button>
                </div>

                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:12px;">
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.mix_mode">Fűtési mix forrása</label>
                        <select id="roi-mix-mode" onchange="RoiViewModule.updateMixHint()" style="width:100%;">
                            <option value="auto" data-i18n="roi.opt.mix_auto">Automatikus (HA telemetria alapján)</option>
                            <option value="manual" data-i18n="roi.opt.mix_manual">Manuális százalék</option>
                        </select>
                        <div id="roi-auto-mix-status" style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.mix.loading">Telemetria arány betöltése...</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.wood_share">Fatüzelés / puffer fűtési arány (%)</label>
                        <input id="roi-wood-share" type="number" min="0" max="100" step="5" value="75" oninput="RoiViewModule.updateMixHint()" style="width:100%;">
                        <div id="roi-mix-hint" style="font-size:0.74rem; color:var(--muted); margin-top:3px;">—</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.gas_share">Gázkazán / földgáz fűtési arány (%)</label>
                        <input id="roi-gas-share" type="number" min="0" max="100" step="5" value="0" oninput="RoiViewModule.updateMixHint()" style="width:100%;">
                        <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.hint.gas_share">Gázkazános háznál külön ágként számol</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.direct_share">Direkt elektromos fűtés arány (SCOP=1, %)</label>
                        <input id="roi-direct-share" type="number" min="0" max="100" step="1" value="5" oninput="RoiViewModule.updateMixHint()" style="width:100%;">
                        <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.hint.direct_share">Konvektor, infrapanel, hősugárzó</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.pv_mode">Napelem (PV) elszámolás módja</label>
                        <select id="roi-pv-mode" style="width:100%;">
                            <option value="gross" data-i18n="roi.opt.pv_gross">Bruttó elszámolás (csak téli közvetlen PV)</option>
                            <option value="net" data-i18n="roi.opt.pv_net">Szaldó elszámolás (éves egyenleg)</option>
                        </select>
                        <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.hint.pv_mode">Bruttóban a nyári PV nem szépíti a téli fűtést</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.pv_winter">Téli PV fűtési hasznosulás (bruttó, %)</label>
                        <input id="roi-pv-winter-pct" type="number" min="0" max="60" step="1" value="18" style="width:100%;">
                        <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.hint.pv_winter">Általában 15–22% esik fűtési szezonra</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.wood_price">Tűzifa ára (Ft / mázsa = 100 kg)</label>
                        <input id="roi-wood-price" type="number" min="0" step="100" value="5500" style="width:100%;">
                        <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.hint.wood_price">Pl. 5 500 Ft/q ≈ 45–55 eFt / erdei m³</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.wood_lhv">Tűzifa fűtőérték (kWh / kg)</label>
                        <input id="roi-wood-lhv" type="number" min="1.5" max="6" step="0.1" value="4.0" style="width:100%;">
                        <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.hint.wood_lhv">Légszáraz keményfa: ~3,8–4,2 kWh/kg</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.boiler_eff">Vegyeskazán + puffer hatásfok (%)</label>
                        <input id="roi-boiler-eff" type="number" min="35" max="98" step="1" value="75" style="width:100%;">
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.elec_price">Villamos energia tarifa (Ft / kWh)</label>
                        <input id="roi-elec-price" type="number" min="0" step="0.5" value="70.1" style="width:100%;">
                        <div style="font-size:0.74rem; color:var(--muted); margin-top:3px;" data-i18n="roi.hint.elec_price">Rezsicsökk.: 36,9 • Piaci: 70,1 • H-tarifa: ~23,5</div>
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.ac_cop">Klíma / hőszivattyú téli SCOP</label>
                        <input id="roi-ac-cop" type="number" min="1.5" max="6" step="0.1" value="3.2" style="width:100%;">
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.pv_feedin">PV visszatáplálási ár (Ft / kWh)</label>
                        <input id="roi-pv-feedin" type="number" min="0" step="0.5" value="5.0" style="width:100%;">
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.wood_pf">Biomassza primer tényező (e_fa)</label>
                        <input id="roi-wood-pf" type="number" min="0.1" max="2.5" step="0.05" value="0.60" style="width:100%;">
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.elec_pf">Villamos energia primer tényező (e_vill)</label>
                        <input id="roi-elec-pf" type="number" min="0.5" max="4.0" step="0.1" value="2.50" style="width:100%;">
                    </div>
                    <div>
                        <label style="font-size:0.8rem; color:var(--muted); display:block; margin-bottom:4px;" data-i18n="roi.field.gas_pf">Földgáz primer tényező (e_gáz)</label>
                        <input id="roi-gas-pf" type="number" min="0.1" max="3.0" step="0.05" value="1.00" style="width:100%;">
                    </div>
                </div>

                <!-- Földgáz / Gázkazán sávos paraméterek -->
                <div class="sub-form-panel" style="margin-top:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <div style="font-size:0.84rem; font-weight:700; color:#fb923c;" data-i18n="roi.gas.panel_title">🔥 Földgáz / Gázkazán árazás, fűtőérték és kedvezményes keret</div>
                        <label style="display:flex; align-items:center; gap:6px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                            <input id="roi-gas-tier" type="checkbox" checked style="width:auto;">
                            <span data-i18n="roi.gas.tier_chk">🇭🇺 Magyar sávos gázkeret aktív (63 645 MJ/év + nagycsaládos)</span>
                        </label>
                    </div>
                    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap:10px;">
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.p1">Kedvezményes / alap ár (Ft/m³)</label>
                            <input id="roi-gas-p1" type="number" min="0" step="1" value="102" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.p2">Keret feletti (piaci) ár (Ft/m³)</label>
                            <input id="roi-gas-p2" type="number" min="0" step="1" value="747" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.limit_mj">Éves kedvezményes keret (MJ)</label>
                            <input id="roi-gas-limit-mj" type="number" min="0" step="100" value="63645" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.children">Nagycsaládos gyermekek (db)</label>
                            <input id="roi-gas-children" type="number" min="0" max="15" step="1" value="0" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.mj_m3">Számla átváltás (MJ/m³)</label>
                            <input id="roi-gas-mj-m3" type="number" min="15" max="60" step="0.1" value="34.0" oninput="RoiViewModule.onGasMjChanged()" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.basis">Fűtőérték alapja (Hu / Hs)</label>
                            <select id="roi-gas-basis" style="width:100%;">
                                <option value="lhv" data-i18n="roi.gas.basis_lhv">Alsó fűtőérték (Hu)</option>
                                <option value="hhv" data-i18n="roi.gas.basis_hhv">Felső fűtőérték (Hs)</option>
                            </select>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.cal_kwh">Fűtőérték (kWh/m³)</label>
                            <input id="roi-gas-cal-kwh" type="number" min="4" max="20" step="0.01" value="9.44" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.eff">Gázkazán hatásfoka (%)</label>
                            <input id="roi-gas-eff" type="number" min="35" max="110" step="0.5" value="92" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;" data-i18n="roi.gas.nonheat">Nem fűtési gáz (HMV+főzés, m³/nap)</label>
                            <input id="roi-gas-nonheat" type="number" min="0" step="0.1" value="0" style="width:100%;">
                        </div>
                    </div>
                </div>
            </div>

            <!-- Beruházási Költségtábla -->
            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;" data-i18n="roi.inv.title">🧮 Beruházási Költségek & Megtérülési Táblázat</h2>
                        <div style="font-size:0.8rem; color:var(--muted); margin-top:2px;" data-i18n="roi.inv.sub">
                            Saját kivitelezésnél hagyd a Munkadíj mezőt 0-n. Az Elemzés fül kártyái automatikusan átveszik ezeket az összegeket.
                        </div>
                    </div>
                    <button type="button" id="roi-save-inv-btn" class="btn" onclick="RoiViewModule.saveAllInvestments()" data-i18n="roi.inv.btn_save">💾 Összes költség mentése</button>
                </div>

                <div style="overflow-x:auto;">
                    <table style="width:100%; border-collapse:collapse; font-size:0.82rem;">
                        <thead>
                            <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                <th style="padding:8px;" data-i18n="roi.inv.col_item">Fejlesztési elem</th>
                                <th style="padding:8px;" data-i18n="roi.inv.col_save">Éves megtakarítás</th>
                                <th style="padding:8px; min-width:115px;" data-i18n="roi.inv.col_mat">Anyagár (Ft)</th>
                                <th style="padding:8px; min-width:115px;" data-i18n="roi.inv.col_lab">Munkadíj (Ft)</th>
                                <th style="padding:8px; min-width:110px;" data-i18n="roi.inv.col_sub">Támogatás (Ft)</th>
                                <th style="padding:8px;" data-i18n="roi.inv.col_net">Nettó beruházás</th>
                                <th style="padding:8px;" data-i18n="roi.inv.col_payback">Megtérülés</th>
                                <th style="padding:8px;" data-i18n="roi.inv.col_net10">10 éves egyenleg</th>
                                <th style="padding:8px; min-width:140px;" data-i18n="roi.inv.col_note">Megjegyzés</th>
                            </tr>
                        </thead>
                        <tbody id="roi-investments-tbody"></tbody>
                    </table>
                </div>
            </div>
        `;
    }

    function onGasMjChanged() {
        const mjEl = document.getElementById("roi-gas-mj-m3");
        const calEl = document.getElementById("roi-gas-cal-kwh");
        if (mjEl && calEl) {
            const mj = Number(mjEl.value) || 34.0;
            if (mj >= 15 && mj <= 60) {
                calEl.value = (mj / 3.6).toFixed(2);
            }
        }
    }

    function updateMixHint() {
        try {
            const modeEl = document.getElementById("roi-mix-mode");
            const inp = document.getElementById("roi-wood-share");
            const gEl = document.getElementById("roi-gas-share");
            const dEl = document.getElementById("roi-direct-share");
            const hint = document.getElementById("roi-mix-hint");
            const autoStatus = document.getElementById("roi-auto-mix-status");
            if (!inp || !hint) return;

            const mode = modeEl ? modeEl.value : "manual";
            const w = Math.min(100, Math.max(0, Number(inp.value) || 0));
            const g = Math.min(100, Math.max(0, Number(gEl ? gEl.value : 0) || 0));
            const d = Math.min(100, Math.max(0, Number(dEl ? dEl.value : 0) || 0));
            const sumWgd = w + g + d;
            const ac = Math.max(0, 100 - sumWgd);
            const isAutoValid = Boolean(lastTelemetryMix && lastTelemetryMix.is_valid);

            const dim = mode === "auto" && isAutoValid ? "0.6" : "1";
            inp.style.opacity = dim;
            if (gEl) gEl.style.opacity = dim;
            if (dEl) dEl.style.opacity = dim;

            if (sumWgd > 100) {
                hint.innerHTML = tr("roi.mix.over100_html", { sum: Math.round(sumWgd) }, `<span style="color:#fbbf24;">Összeg ${Math.round(sumWgd)}% — mentéskor arányosan 100%-ra skálázódik</span>`);
            } else {
                hint.textContent = mode === "auto"
                    ? tr("roi.mix.fallback_hint", { w: Math.round(w), g: Math.round(g), ac: Math.round(ac), d: Math.round(d) }, `Tartalék manuális: ${Math.round(w)}% fa / ${Math.round(g)}% gáz / ${Math.round(ac)}% klíma / ${Math.round(d)}% direkt`)
                    : tr("roi.mix.manual_hint", { ac: Math.round(ac), g: Math.round(g), d: Math.round(d) }, `Klíma: ${Math.round(ac)}% • Gáz: ${Math.round(g)}% • Direkt: ${Math.round(d)}%`);
            }

            if (autoStatus) {
                if (!lastTelemetryMix || !lastTelemetryMix.total_heat_kwh) {
                    autoStatus.textContent = tr("roi.mix.no_samples", null, "Még nincs elég fűtési minta — tartalék manuális arány aktív");
                } else if (isAutoValid) {
                    const wPct = lastTelemetryMix.measured_wood_share_pct ?? 0;
                    const gPct = lastTelemetryMix.measured_gas_share_pct ?? 0;
                    const acPct = lastTelemetryMix.measured_ac_share_pct ?? 0;
                    const dirPct = lastTelemetryMix.measured_direct_share_pct ?? 0;
                    const parts = [];
                    if (wPct > 0) parts.push(`${wPct}% ${tr("roi.lbl.wood", null, "fa").toLowerCase()}`);
                    if (gPct > 0) parts.push(`${gPct}% ${tr("roi.lbl.gas", null, "gáz").toLowerCase()}`);
                    if (acPct > 0) parts.push(`${acPct}% ${tr("roi.lbl.ac", null, "klíma").toLowerCase()}`);
                    if (dirPct > 0) parts.push(`${dirPct}% ${tr("roi.lbl.direct", null, "direkt").toLowerCase()}`);
                    autoStatus.innerHTML = tr("roi.mix.measured_html", { hrs: lastTelemetryMix.hours_sampled, parts: esc(parts.join(" / ") || "0%") }, `<span style="color:#4ade80;">Mért (${lastTelemetryMix.hours_sampled} óra): <strong>${esc(parts.join(" / ") || "0%")}</strong></span>`);
                } else {
                    autoStatus.textContent = tr("roi.mix.collecting", { hrs: lastTelemetryMix.hours_sampled, kwh: lastTelemetryMix.total_heat_kwh }, `Gyűjtés alatt (${lastTelemetryMix.hours_sampled} óra, ${lastTelemetryMix.total_heat_kwh} kWh) — min. 24 óra és 20 kWh kell`);
                }
            }
        } catch (err) {
            console.error("updateMixHint hiba:", err);
        }
    }

    function renderInvestmentsTable(rows, focusRecKey = "") {
        const tbody = document.getElementById("roi-investments-tbody");
        if (!tbody) return;

        let totalNetInv = 0;
        let totalAnnualSave = 0;
        const loc = getUiLocale();
        const notePh = esc(tr("roi.inv.note_ph", null, "pl. saját kivitelezés"));
        const enterPriceLbl = esc(tr("roi.inv.enter_price", null, "Add meg az árat"));
        const noLossLbl = esc(tr("roi.inv.no_active_loss", null, "Nincs aktív veszteség"));
        const activeBadgeLbl = esc(tr("roi.inv.badge_active", null, "Aktív javaslat"));
        const okBadgeLbl = esc(tr("roi.inv.badge_ok", null, "Rendben / tartalék"));

        tbody.innerHTML = rows.map((r) => {
            const mat = Math.round(Number(r.material_cost_ft || 0));
            const lab = Math.round(Number(r.labor_cost_ft || 0));
            const sub = Math.round(Number(r.subsidy_ft || 0));
            const net = Math.max(0, mat + lab - sub);
            const saveFt = Math.round(Number(r.annual_saving_ft || 0));
            const saveKwh = Math.round(Number(r.saved_kwh_y || 0));

            if (net > 0) {
                totalNetInv += net;
                totalAnnualSave += saveFt;
            }

            let paybackHtml = `<span style="color:var(--muted);">${enterPriceLbl}</span>`;
            let tenYHtml = `<span style="color:var(--muted);">—</span>`;
            if (net > 0 && saveFt > 0) {
                const yrs = net / saveFt;
                const col = yrs <= 5 ? "#4ade80" : (yrs <= 10 ? "#fbbf24" : "#f87171");
                paybackHtml = `<strong style="color:${col};">${esc(tr("roi.kpi.payback_unit", { yrs: yrs.toFixed(1) }, `${yrs.toFixed(1)} év`))}</strong>`;
                const tenY = Math.round(saveFt * 10 - net);
                const tCol = tenY >= 0 ? "#4ade80" : "#f87171";
                tenYHtml = `<strong style="color:${tCol};">${tenY >= 0 ? "+" : ""}${fmtFt(tenY)}</strong>`;
            } else if (net > 0 && saveFt <= 0) {
                paybackHtml = `<span style="color:var(--muted);">${noLossLbl}</span>`;
            }

            const statusBadge = r.is_active
                ? `<span class="badge" style="font-size:0.68rem; background:rgba(3,169,244,0.16); color:#38bdf8; margin-left:6px;">${activeBadgeLbl}</span>`
                : `<span class="badge" style="font-size:0.68rem; opacity:0.65; margin-left:6px;">${okBadgeLbl}</span>`;

            const highlightStyle = focusRecKey && focusRecKey === r.rec_key
                ? "background:rgba(3,169,244,0.12); outline:1px solid rgba(3,169,244,0.5);"
                : "";

            return `
                <tr data-roi-row="${esc(r.rec_key)}" style="border-bottom:1px solid rgba(148,163,184,0.15); ${highlightStyle}">
                    <td style="padding:8px;">
                        <div style="font-weight:600;">${esc(r.label)}${statusBadge}</div>
                        <div style="font-size:0.73rem; color:var(--muted);">${esc(r.category)}</div>
                    </td>
                    <td style="padding:8px; white-space:nowrap;">
                        ${saveKwh > 0 ? `<div style="font-weight:700; color:#4ade80;">${fmtFt(saveFt)}</div><div style="font-size:0.73rem; color:var(--muted);">~${saveKwh.toLocaleString(loc)} kWh</div>` : `<span style="color:var(--muted);">—</span>`}
                    </td>
                    <td style="padding:8px;">
                        <input type="number" min="0" step="5000" data-field="material" value="${mat}" style="width:100%; padding:5px 7px;">
                    </td>
                    <td style="padding:8px;">
                        <input type="number" min="0" step="5000" data-field="labor" value="${lab}" style="width:100%; padding:5px 7px;">
                    </td>
                    <td style="padding:8px;">
                        <input type="number" min="0" step="5000" data-field="subsidy" value="${sub}" style="width:100%; padding:5px 7px;">
                    </td>
                    <td style="padding:8px; font-weight:600; white-space:nowrap;">${net > 0 ? fmtFt(net) : "—"}</td>
                    <td style="padding:8px; white-space:nowrap;">${paybackHtml}</td>
                    <td style="padding:8px; white-space:nowrap;">${tenYHtml}</td>
                    <td style="padding:8px;">
                        <input type="text" data-field="note" value="${esc(r.note || "")}" placeholder="${notePh}" style="width:100%; padding:5px 7px;">
                    </td>
                </tr>
            `;
        }).join("");

        document.getElementById("roi-kpi-total-inv").textContent = fmtFt(totalNetInv);
        document.getElementById("roi-kpi-total-save").textContent = tr("roi.kpi.inv_save", { val: fmtFt(totalAnnualSave) }, `Éves megtakarítás: ${fmtFt(totalAnnualSave)}/év`);
        if (totalNetInv > 0 && totalAnnualSave > 0) {
            const avgYrs = totalNetInv / totalAnnualSave;
            const net10 = Math.round(totalAnnualSave * 10 - totalNetInv);
            document.getElementById("roi-kpi-avg-payback").textContent = tr("roi.kpi.payback_unit", { yrs: avgYrs.toFixed(1) }, `${avgYrs.toFixed(1)} év`);
            document.getElementById("roi-kpi-10y-net").textContent = tr("roi.kpi.net10_val", { sign: net10 >= 0 ? "+" : "", val: fmtFt(net10) }, `10 éves nettó: ${net10 >= 0 ? "+" : ""}${fmtFt(net10)}`);
        } else {
            document.getElementById("roi-kpi-avg-payback").textContent = tr("roi.kpi.payback_none", null, "— év");
            document.getElementById("roi-kpi-10y-net").textContent = tr("roi.kpi.net10_hint", null, "Adj meg beruházási összegeket alább");
        }

        if (focusRecKey) {
            const targetRow = tbody.querySelector(`tr[data-roi-row="${CSS.escape(focusRecKey)}"]`);
            if (targetRow) {
                targetRow.scrollIntoView({ behavior: "smooth", block: "center" });
                const firstInp = targetRow.querySelector("input[data-field='material']");
                if (firstInp) firstInp.focus();
            }
        }
    }

    async function refresh(focusRecKey = "") {
        ensureMounted();
        if (!viewEl) return;

        try {
            const [cfgRes, anRes] = await Promise.all([
                fetch(`/api/roi/config?_t=${Date.now()}`, { cache: "no-store" }),
                fetch(`/api/analysis?recalc=0&_t=${Date.now()}`, { cache: "no-store" }),
            ]);
            if (!cfgRes.ok) return;
            const cfgData = await cfgRes.json();
            const anData = anRes.ok ? await anRes.json() : {};

            const s = cfgData.settings || {};
            const invMap = cfgData.investments || {};
            const catalog = cfgData.catalog || [];
            const econ = anData.economics || (anData.rating || {}).economics || {};
            const recs = anData.recommendations || [];

            lastTelemetryMix = cfgData.telemetry_mix || econ.telemetry_mix || null;

            const setVal = (id, v) => {
                const el = document.getElementById(id);
                if (el && v !== undefined && v !== null) el.value = v;
            };
            const setChk = (id, v) => {
                const el = document.getElementById(id);
                if (el) el.checked = Boolean(v);
            };

            setVal("roi-mix-mode", s.mix_mode || "auto");
            setVal("roi-wood-share", s.wood_share_pct ?? 75);
            setVal("roi-gas-share", s.gas_share_pct ?? 0);
            setVal("roi-direct-share", s.direct_elec_share_pct ?? 5);
            setVal("roi-pv-mode", s.pv_billing_mode);
            setVal("roi-pv-winter-pct", s.pv_winter_heating_share_pct);
            setVal("roi-wood-price", s.wood_price_ft_per_q);
            setVal("roi-wood-lhv", s.wood_lhv_kwh_per_kg);
            setVal("roi-boiler-eff", s.boiler_eff_pct);
            setVal("roi-elec-price", s.elec_price_ft_per_kwh);
            setVal("roi-ac-cop", s.ac_seasonal_cop);
            setVal("roi-pv-feedin", s.pv_feedin_ft_per_kwh);
            setVal("roi-wood-pf", s.wood_primary_factor);
            setVal("roi-elec-pf", s.elec_primary_factor);
            setVal("roi-gas-pf", s.gas_primary_factor ?? 1.0);

            setChk("roi-gas-tier", s.gas_tier_enabled !== false);
            setVal("roi-gas-p1", s.gas_price_tier1_ft_per_m3 ?? 102);
            setVal("roi-gas-p2", s.gas_price_tier2_ft_per_m3 ?? 747);
            setVal("roi-gas-limit-mj", s.gas_tier1_limit_mj ?? 63645);
            setVal("roi-gas-children", s.gas_family_children ?? 0);
            setVal("roi-gas-mj-m3", s.gas_mj_per_m3 ?? 34.0);
            setVal("roi-gas-basis", s.gas_calorific_basis || "lhv");
            setVal("roi-gas-cal-kwh", s.gas_calorific_kwh_per_m3 ?? 9.44);
            setVal("roi-gas-eff", s.gas_boiler_eff_pct ?? 92);
            setVal("roi-gas-nonheat", s.gas_non_heating_m3_per_day ?? 0);

            updateMixHint();

            const lblWood = tr("roi.lbl.wood", null, "Fa");
            const lblGas = tr("roi.lbl.gas", null, "Gáz");
            const lblAc = tr("roi.lbl.ac", null, "Klíma");
            const lblDir = tr("roi.lbl.direct", null, "Direkt");
            const lblElec = tr("roi.lbl.elec", null, "Villany");

            const curSym = getUiCur();
            document.getElementById("roi-kpi-unit-price").textContent =
                econ.blended_ft_per_kwh !== undefined ? `${Number(econ.blended_ft_per_kwh).toFixed(curUnitDigits(1))} ${curSym}/kWh` : `— ${curSym}/kWh`;
            const unitParts = [];
            if ((econ.wood_share_pct || 0) > 0 || (econ.wood_heat_kwh || 0) > 0) unitParts.push(`${lblWood}: ${econ.wood_ft_per_kwh ?? "—"}`);
            if ((econ.gas_share_pct || 0) > 0 || (econ.gas_heat_kwh || 0) > 0) unitParts.push(`${lblGas}: ${econ.gas_ft_per_kwh ?? "—"}`);
            if ((econ.ac_share_pct || 0) > 0 || (econ.ac_heat_kwh || 0) > 0) unitParts.push(`${lblAc}: ${econ.ac_effective_ft_per_kwh ?? "—"}`);
            if ((econ.direct_elec_share_pct || 0) > 0 || (econ.direct_heat_kwh || 0) > 0) unitParts.push(`${lblDir}: ${econ.direct_effective_ft_per_kwh ?? "—"}`);
            document.getElementById("roi-kpi-unit-sub").textContent = unitParts.length > 0
                ? `${unitParts.join(" • ")} ${curSym}/kWh`
                : `${lblWood}: ${econ.wood_ft_per_kwh ?? "—"} • ${lblGas}: ${econ.gas_ft_per_kwh ?? "—"} • ${lblAc}: ${econ.ac_effective_ft_per_kwh ?? "—"} ${curSym}/kWh`;

            document.getElementById("roi-kpi-annual-cost").textContent =
                econ.annual_heating_cost_ft !== undefined ? `${fmtFt(econ.annual_heating_cost_ft)}` : "—";
            const gridElecTot = Math.round((Number(econ.grid_ac_elec_kwh) || 0) + (Number(econ.grid_direct_elec_kwh) || 0));
            const annualParts = [];
            if ((econ.wood_quintals_y || 0) > 0) annualParts.push(`${lblWood}: ~${econ.wood_quintals_y} q (${fmtFt(econ.annual_wood_cost_ft || 0)})`);
            if ((econ.gas_heating_m3 || 0) > 0) annualParts.push(`${lblGas}: ~${econ.gas_heating_m3} m³ (${fmtFt(econ.annual_gas_cost_ft || 0)})`);
            if (gridElecTot > 0 || (econ.pv_used_heating_elec_kwh || 0) > 0) {
                annualParts.push(`${lblElec}: ${gridElecTot} kWh (PV: ${econ.pv_used_heating_elec_kwh ?? 0} kWh)`);
            }
            document.getElementById("roi-kpi-annual-sub").textContent = annualParts.length > 0
                ? annualParts.join(" • ")
                : tr("roi.kpi.annual_no_demand", null, "Nincs számított fűtési hőigény");

            const rows = [];
            const seen = new Set();

            recs.forEach((r) => {
                if (!r.investable || !r.rec_key || seen.has(r.rec_key)) return;
                seen.add(r.rec_key);
                const saved = invMap[r.rec_key] || {};
                rows.push({
                    rec_key: r.rec_key,
                    label: r.title,
                    category: r.category,
                    saved_kwh_y: r.saved_kwh_y || 0,
                    annual_saving_ft: r.annual_saving_ft || 0,
                    material_cost_ft: saved.material_cost_ft || 0,
                    labor_cost_ft: saved.labor_cost_ft || 0,
                    subsidy_ft: saved.subsidy_ft || 0,
                    note: saved.note || "",
                    is_active: true,
                });
            });

            catalog.forEach((c) => {
                if (seen.has(c.rec_key)) return;
                seen.add(c.rec_key);
                const saved = invMap[c.rec_key] || {};
                rows.push({
                    rec_key: c.rec_key,
                    label: c.label,
                    category: c.category,
                    saved_kwh_y: 0,
                    annual_saving_ft: 0,
                    material_cost_ft: saved.material_cost_ft || 0,
                    labor_cost_ft: saved.labor_cost_ft || 0,
                    subsidy_ft: saved.subsidy_ft || 0,
                    note: saved.note || "",
                    is_active: false,
                });
            });

            lastCatalogRows = rows;
            renderInvestmentsTable(rows, focusRecKey);
        } catch (err) {
            console.error("ROI betöltési hiba:", err);
        }
    }

    async function saveSettings() {
        const btn = document.getElementById("roi-save-settings-btn");
        if (btn) btn.disabled = true;
        try {
            const payload = {
                mix_mode: document.getElementById("roi-mix-mode").value || "auto",
                wood_share_pct: Number(document.getElementById("roi-wood-share").value) || 0,
                gas_share_pct: Number(document.getElementById("roi-gas-share").value) || 0,
                direct_elec_share_pct: Number(document.getElementById("roi-direct-share").value) || 0,
                pv_billing_mode: document.getElementById("roi-pv-mode").value || "gross",
                pv_winter_heating_share_pct: Number(document.getElementById("roi-pv-winter-pct").value) || 0,
                wood_price_ft_per_q: Number(document.getElementById("roi-wood-price").value) || 0,
                wood_lhv_kwh_per_kg: Number(document.getElementById("roi-wood-lhv").value) || 4.0,
                boiler_eff_pct: Number(document.getElementById("roi-boiler-eff").value) || 75,
                elec_price_ft_per_kwh: Number(document.getElementById("roi-elec-price").value) || 0,
                ac_seasonal_cop: Number(document.getElementById("roi-ac-cop").value) || 3.2,
                pv_feedin_ft_per_kwh: Number(document.getElementById("roi-pv-feedin").value) || 0,
                wood_primary_factor: Number(document.getElementById("roi-wood-pf").value) || 0.6,
                elec_primary_factor: Number(document.getElementById("roi-elec-pf").value) || 2.5,
                gas_primary_factor: Number(document.getElementById("roi-gas-pf").value) || 1.0,
                gas_mj_per_m3: Number(document.getElementById("roi-gas-mj-m3").value) || 34.0,
                gas_calorific_basis: document.getElementById("roi-gas-basis").value || "lhv",
                gas_calorific_kwh_per_m3: Number(document.getElementById("roi-gas-cal-kwh").value) || 9.44,
                gas_boiler_eff_pct: Number(document.getElementById("roi-gas-eff").value) || 92.0,
                gas_non_heating_m3_per_day: Number(document.getElementById("roi-gas-nonheat").value) || 0,
                gas_tier_enabled: Boolean(document.getElementById("roi-gas-tier").checked),
                gas_tier1_limit_mj: Number(document.getElementById("roi-gas-limit-mj").value) || 63645.0,
                gas_family_children: parseInt(document.getElementById("roi-gas-children").value, 10) || 0,
                gas_price_tier1_ft_per_m3: Number(document.getElementById("roi-gas-p1").value) || 0,
                gas_price_tier2_ft_per_m3: Number(document.getElementById("roi-gas-p2").value) || 0,
            };

            const res = await fetch("/api/roi/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            if (res.ok) {
                if (typeof showToast === "function") {
                    showToast(tr("roi.toast.settings_saved", null, "✅ Energiaárak, 4-ágú fűtési mix és PV-elszámolás elmentve."));
                }
                await refresh();
            }
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function saveAllInvestments() {
        const btn = document.getElementById("roi-save-inv-btn");
        const tbody = document.getElementById("roi-investments-tbody");
        if (!tbody) return;
        if (btn) btn.disabled = true;

        try {
            const items = [];
            tbody.querySelectorAll("tr[data-roi-row]").forEach((trEl) => {
                const key = trEl.getAttribute("data-roi-row");
                const meta = lastCatalogRows.find((x) => x.rec_key === key) || {};
                items.push({
                    rec_key: key,
                    label: meta.label || key,
                    material_cost_ft: Number(trEl.querySelector("input[data-field='material']").value) || 0,
                    labor_cost_ft: Number(trEl.querySelector("input[data-field='labor']").value) || 0,
                    subsidy_ft: Number(trEl.querySelector("input[data-field='subsidy']").value) || 0,
                    note: (trEl.querySelector("input[data-field='note']").value || "").trim(),
                });
            });

            const res = await fetch("/api/roi/investments/bulk", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ items }),
            });
            if (res.ok) {
                if (typeof showToast === "function") {
                    showToast(tr("roi.toast.inv_saved", null, "✅ Beruházási költségek elmentve és megtérülés újraszámolva."));
                }
                await refresh();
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

        viewEl = document.getElementById("view-roi");
        if (!viewEl) {
            viewEl = document.createElement("div");
            viewEl.id = "view-roi";
            viewEl.style.display = "none";
            viewEl.innerHTML = buildSkeletonHtml();
            workspace.appendChild(viewEl);
            if (window.I18n && typeof window.I18n.apply === "function") window.I18n.apply(viewEl);
        }

        navBtnEl = document.getElementById("nav-btn-roi");
        if (!navBtnEl) {
            navBtnEl = document.createElement("button");
            navBtnEl.type = "button";
            navBtnEl.id = "nav-btn-roi";
            navBtnEl.className = "btn btn-secondary";
            navBtnEl.dataset.haViewKey = "roi";
            navBtnEl.innerHTML = `<span class="ha-nav-icon">${ICON_ROI}</span><span class="ha-nav-label">${esc(tr("nav.roi", null, "Megtérülés (ROI)"))}</span>`;
            navBtnEl.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                showRoiView();
            });

            const analysisBtn = document.getElementById("nav-btn-analysis");
            const entitiesBtn = Array.from(sidebarNav.children).find(
                (b) => (b.dataset.haViewKey || "") === "entities"
            );

            if (analysisBtn && analysisBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, analysisBtn.nextSibling);
            } else if (entitiesBtn) {
                sidebarNav.insertBefore(navBtnEl, entitiesBtn);
            } else {
                sidebarNav.appendChild(navBtnEl);
            }

            sidebarNav.addEventListener("click", (e) => {
                const clicked = e.target.closest("button, a");
                if (clicked && clicked !== navBtnEl) {
                    hideRoiView();
                }
            });
        }

        window.addEventListener("ea-lang-changed", () => {
            if (navBtnEl) {
                const lbl = navBtnEl.querySelector(".ha-nav-label");
                if (lbl) lbl.textContent = tr("nav.roi", null, "Megtérülés (ROI)");
            }
            if (viewEl && window.I18n && typeof window.I18n.apply === "function") {
                window.I18n.apply(viewEl);
            }
            if (viewEl && viewEl.style.display !== "none") {
                refresh();
            }
        });
    }

    function init() {
        ensureMounted();
        if (!navBtnEl) {
            setTimeout(ensureMounted, 180);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => setTimeout(init, 60));
    } else {
        setTimeout(init, 100);
    }

    return { showRoiView, hideRoiView, refresh, saveSettings, saveAllInvestments, updateMixHint, onGasMjChanged };
})();
