window.EnergyCostsViewModule = (() => {
    let initialized = false;
    let navBtnEl = null;
    let viewEl = null;
    let lastSummary = null;

    const ICON_COSTS = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1-2-1z"/><path d="M8 7h8"/><path d="M8 11h8"/><path d="M8 15h5"/></svg>`;

    const UTILITY_LABELS = {
        gas: "🔥 Földgáz",
        elec: "⚡ Villamos energia",
        water: "💧 Víz"
    };

    const WOOD_UNIT_LABELS = {
        q: "mázsa (q)",
        kg: "kg",
        m3: "ömlesztett m³",
        erdei_m3: "erdei m³"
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
        return `${Number(val).toLocaleString("hu-HU", {
            minimumFractionDigits: digits,
            maximumFractionDigits: digits
        })}${suffix}`;
    }

    function fmtFt(val) {
        if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
        return `${Math.round(Number(val)).toLocaleString("hu-HU")} Ft`;
    }

    function todayIso() {
        const d = new Date();
        const pad = (n) => String(n).padStart(2, "0");
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    }

    function getAllTopViews() {
        const workspace = document.getElementById("ha-main-workspace") || document.body;
        return Array.from(workspace.querySelectorAll("[id^='view-']"));
    }

    function hideEnergyCostsView() {
        if (viewEl) {
            viewEl.style.display = "none";
        }
        if (navBtnEl) {
            navBtnEl.classList.remove("ha-nav-active", "active");
            navBtnEl.classList.add("btn-secondary");
        }
    }

    function showEnergyCostsView() {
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
        refresh();
    }

    function buildSkeletonHtml() {
        const today = todayIso();
        return `
            <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; margin-bottom:16px;">
                <div style="flex:1; min-width:280px;">
                    <h1 style="margin:0; font-size:1.35rem; font-weight:600;">🧾 Energiaköltségek & Rezsi Monitor</h1>
                    <div id="ec-period-sub" style="font-size:0.84rem; color:var(--muted); margin-top:3px;">
                        Elszámolási időszak és kedvezményes keretek betöltése...
                    </div>
                    <div style="margin-top:8px; max-width:520px;">
                        <div style="display:flex; justify-content:space-between; font-size:0.75rem; color:var(--muted); margin-bottom:3px;">
                            <span id="ec-period-bar-label">Elszámolási év előrehaladása</span>
                            <span id="ec-period-bar-pct">0%</span>
                        </div>
                        <div style="width:100%; height:7px; background:rgba(148,163,184,0.18); border-radius:999px; overflow:hidden;">
                            <div id="ec-period-bar" style="width:0%; height:100%; background:var(--accent, #0ea5e9); transition:width 0.3s ease;"></div>
                        </div>
                    </div>
                </div>
                <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                    <span id="ec-tier-status-badge" class="badge" style="padding:6px 12px;">—</span>
                    <button type="button" class="btn btn-secondary" onclick="RoiViewModule && RoiViewModule.showRoiView()">💰 Megtérülés</button>
                    <button type="button" class="btn btn-secondary" onclick="AnalysisViewModule && AnalysisViewModule.showAnalysisView()">📊 Elemzés</button>
                    <button type="button" class="btn" onclick="EnergyCostsViewModule.refresh(true)">🔄 Frissítés</button>
                </div>
            </div>

            <!-- 4 Összesítő KPI Kártya -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">💳 Összesített időszaki rezsi</div>
                    <div id="ec-kpi-total-ft" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— Ft</div>
                    <div id="ec-kpi-total-sub" style="font-size:0.79rem; color:var(--muted);">Havi átlag: — Ft/hó</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">🔥 Földgáz (időszaki)</div>
                    <div id="ec-kpi-gas-ft" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— Ft</div>
                    <div id="ec-kpi-gas-sub" style="font-size:0.79rem; color:var(--muted);">Fogyasztás: — m³ • Keret: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">⚡ Villamos energia (időszaki)</div>
                    <div id="ec-kpi-elec-ft" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— Ft</div>
                    <div id="ec-kpi-elec-sub" style="font-size:0.79rem; color:var(--muted);">Fogyasztás: — kWh • Keret: —</div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="font-size:0.82rem; color:var(--muted);">🪵 Tűzifa & 💧 Víz</div>
                    <div id="ec-kpi-woodwater-ft" style="font-size:1.55rem; font-weight:700; margin:6px 0 4px 0;">— Ft</div>
                    <div id="ec-kpi-woodwater-sub" style="font-size:0.79rem; color:var(--muted);">Tűzifa: — • Víz: —</div>
                </div>
            </div>

            <!-- Kedvezményes keretek követése (Gáz & Villany) -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">🔥 Földgáz kedvezményes keret & költség</h2>
                        <span id="ec-gas-src-badge" class="badge">—</span>
                    </div>
                    <div id="ec-gas-quota-box"></div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">⚡ Villamos energia kedvezményes keret & költség</h2>
                        <span id="ec-elec-src-badge" class="badge">—</span>
                    </div>
                    <div id="ec-elec-quota-box"></div>
                </div>
            </div>

            <!-- Tűzifa & Víz összesítő kártyák -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">🪵 Tűzifa / Biomassza összesítő</h2>
                        <span id="ec-wood-src-badge" class="badge">—</span>
                    </div>
                    <div id="ec-wood-summary-box"></div>
                </div>
                <div class="card" style="margin:0;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:10px;">
                        <h2 style="margin:0; border:none; padding:0;">💧 Víz & Csatorna összesítő</h2>
                        <span id="ec-water-src-badge" class="badge">—</span>
                    </div>
                    <div id="ec-water-summary-box"></div>
                </div>
            </div>

            <!-- Manuális mérőóraállás-bevitel + Tűzifa-napló -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap:14px; margin-bottom:16px;">
                <div class="card" style="margin:0;">
                    <h2 style="margin:0 0 10px 0; border:none; padding:0;">📝 Mérőóraállás rögzítése (Gáz / Villany / Víz)</h2>
                    <div style="font-size:0.79rem; color:var(--muted); margin-bottom:10px;">
                        Használható HA szenzor nélkül vagy azzal párhuzamosan. Óracsere vagy számláló-nullázás esetén pipáld be az <strong>Óracsere</strong> jelölőt, hogy ne számoljon negatív különbséget.
                    </div>
                    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap:8px; margin-bottom:10px;">
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Közmű</label>
                            <select id="ec-rd-type" onchange="EnergyCostsViewModule.onReadingTypeChange()" style="width:100%;">
                                <option value="gas">🔥 Földgáz (m³)</option>
                                <option value="elec">⚡ Villanyóra (kWh)</option>
                                <option value="water">💧 Vízóra (m³)</option>
                            </select>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Leolvasás dátuma</label>
                            <input id="ec-rd-date" type="date" value="${today}" style="width:100%;">
                        </div>
                        <div>
                            <label id="ec-rd-val-label" style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Óraállás (m³)</label>
                            <input id="ec-rd-value" type="number" min="0" step="0.001" placeholder="pl. 12450.5" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Megjegyzés</label>
                            <input id="ec-rd-note" type="text" placeholder="pl. havi diktálás" style="width:100%;">
                        </div>
                    </div>
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
                        <label style="display:flex; align-items:center; gap:6px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                            <input id="ec-rd-reset" type="checkbox" style="width:auto;">
                            🔄 Óracsere / számláló nullázás (új nyitóállás)
                        </label>
                        <button type="button" id="ec-add-rd-btn" class="btn" onclick="EnergyCostsViewModule.addMeterReading()">+ Óraállás mentése</button>
                    </div>
                    <div style="overflow-x:auto; max-height:260px; overflow-y:auto;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                            <thead>
                                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                    <th style="padding:6px;">Dátum</th>
                                    <th style="padding:6px;">Közmű</th>
                                    <th style="padding:6px;">Állás</th>
                                    <th style="padding:6px;">Megjegyzés</th>
                                    <th style="padding:6px;"></th>
                                </tr>
                            </thead>
                            <tbody id="ec-readings-tbody"></tbody>
                        </table>
                    </div>
                </div>

                <div class="card" style="margin:0;">
                    <h2 style="margin:0 0 10px 0; border:none; padding:0;">🪵 Tűzifa / Biomassza felhasználás napló</h2>
                    <div style="font-size:0.79rem; color:var(--muted); margin-bottom:10px;">
                        Rögzítsd a megvásárolt vagy elhasznált mennyiséget mázsában (q), kg-ban, ömlesztett m³-ben vagy erdei m³-ben. Üres költség mezőnél automatikusan a mázsaárból számol.
                    </div>
                    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(125px, 1fr)); gap:8px; margin-bottom:10px;">
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Dátum</label>
                            <input id="ec-wd-date" type="date" value="${today}" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Mennyiség</label>
                            <input id="ec-wd-amount" type="number" min="0.01" step="0.1" placeholder="pl. 5" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Mértékegység</label>
                            <select id="ec-wd-unit" style="width:100%;">
                                <option value="q">mázsa (q = 100 kg)</option>
                                <option value="kg">kilogramm (kg)</option>
                                <option value="m3">ömlesztett m³</option>
                                <option value="erdei_m3">erdei m³ (1×1×1,7 m)</option>
                            </select>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Költség (Ft, opcionális)</label>
                            <input id="ec-wd-cost" type="number" min="0" step="500" placeholder="auto" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Megjegyzés</label>
                            <input id="ec-wd-note" type="text" placeholder="pl. száraz akác" style="width:100%;">
                        </div>
                    </div>
                    <div style="display:flex; justify-content:flex-end; margin-bottom:12px;">
                        <button type="button" id="ec-add-wd-btn" class="btn" onclick="EnergyCostsViewModule.addWoodLog()">+ Tűzifa bejegyzés mentése</button>
                    </div>
                    <div style="overflow-x:auto; max-height:260px; overflow-y:auto;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
                            <thead>
                                <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                    <th style="padding:6px;">Dátum</th>
                                    <th style="padding:6px;">Mennyiség</th>
                                    <th style="padding:6px;">Tömeg</th>
                                    <th style="padding:6px;">Költség</th>
                                    <th style="padding:6px;">Megjegyzés</th>
                                    <th style="padding:6px;"></th>
                                </tr>
                            </thead>
                            <tbody id="ec-wood-logs-tbody"></tbody>
                        </table>
                    </div>
                </div>
            </div>

            <!-- Teljes Tarifa-, Keret- és Mérés Előtti Felhasználás Beállítások -->
            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:14px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;">⚙️ Elszámolási Időszak, Kedvezményes Keretek & Tarifa Beállítások</h2>
                        <div style="font-size:0.79rem; color:var(--muted); margin-top:2px;">
                            A mentett gáz-, tűzifa- és villanyárak automatikusan szinkronizálódnak a Megtérülés és az Elemzés modulokkal is.
                        </div>
                    </div>
                    <button type="button" id="ec-save-settings-btn" class="btn" onclick="EnergyCostsViewModule.saveSettings()">💾 Összes beállítás mentése</button>
                </div>

                <!-- 0. Általános elszámolási időszak és globális rezsicsökkentés kapcsoló -->
                <div class="sub-form-panel" style="margin-bottom:14px;">
                    <div style="font-size:0.84rem; font-weight:700; color:var(--accent); margin-bottom:8px;">📅 Elszámolási időszak & Kedvezményes sávos árazás</div>
                    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap:10px; align-items:end;">
                        <div>
                            <label style="font-size:0.76rem; color:var(--muted); display:block; margin-bottom:3px;">Elszámolási év kezdő hónapja</label>
                            <select id="ec-cfg-start-month" style="width:100%;">
                                <option value="1">1 – Január</option>
                                <option value="2">2 – Február</option>
                                <option value="3">3 – Március</option>
                                <option value="4">4 – Április</option>
                                <option value="5">5 – Május</option>
                                <option value="6">6 – Június</option>
                                <option value="7">7 – Július</option>
                                <option value="8" selected>8 – Augusztus (magyar rezsiév)</option>
                                <option value="9">9 – Szeptember</option>
                                <option value="10">10 – Október</option>
                                <option value="11">11 – November</option>
                                <option value="12">12 – December</option>
                            </select>
                        </div>
                        <div>
                            <label style="font-size:0.76rem; color:var(--muted); display:block; margin-bottom:3px;">Kezdő nap (1–31)</label>
                            <input id="ec-cfg-start-day" type="number" min="1" max="31" value="1" style="width:100%;">
                        </div>
                        <div style="padding-bottom:6px;">
                            <label style="display:flex; align-items:center; gap:7px; font-size:0.84rem; font-weight:600; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-tiered-enabled" type="checkbox" checked onchange="EnergyCostsViewModule.updateGasPreview()" style="width:auto;">
                                🇭🇺 Magyar sávos kedvezmény figyelése (ki/be)
                            </label>
                            <div style="font-size:0.73rem; color:var(--muted); margin-top:2px;">Kikapcsolva minden közmű az alap (1. sáv) fix árával számol.</div>
                        </div>
                    </div>
                </div>

                <!-- 1. Földgáz beállítások -->
                <div class="sub-form-panel" style="margin-bottom:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">
                        <div style="font-size:0.86rem; font-weight:700; color:#fb923c;">🔥 Földgáz (Gázkazán, fűtőérték, sávos keret és mérés előtti felhasználás)</div>
                        <div style="display:flex; gap:14px; flex-wrap:wrap;">
                            <label style="display:flex; align-items:center; gap:5px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-gas-enabled" type="checkbox" checked style="width:auto;"> Aktív
                            </label>
                            <label style="display:flex; align-items:center; gap:5px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-gas-tier" type="checkbox" checked onchange="EnergyCostsViewModule.updateGasPreview()" style="width:auto;"> Gáz kedvezményes sáv
                            </label>
                        </div>
                    </div>
                    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap:10px;">
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Adatforrás</label>
                            <select id="ec-cfg-gas-source" style="width:100%;">
                                <option value="auto">Automatikus (HA vagy manuális)</option>
                                <option value="ha">Csak Home Assistant (gas_meter)</option>
                                <option value="manual">Csak manuális óraállások</option>
                            </select>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Éves kedvezményes keret (MJ)</label>
                            <input id="ec-cfg-gas-limit-mj" type="number" min="0" step="100" value="63645" oninput="EnergyCostsViewModule.updateGasPreview()" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Nagycsaládos gyermekek (db)</label>
                            <input id="ec-cfg-gas-children" type="number" min="0" max="15" step="1" value="0" oninput="EnergyCostsViewModule.updateGasPreview()" style="width:100%;">
                            <div style="font-size:0.7rem; color:var(--muted); margin-top:2px;">3 gyermektől +600 m³, további +300 m³/fő</div>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Gáz fűtőérték / átváltás (MJ/m³)</label>
                            <input id="ec-cfg-gas-mj-m3" type="number" min="15" max="60" step="0.1" value="34.0" oninput="EnergyCostsViewModule.onGasMjChanged()" style="width:100%;">
                            <div style="font-size:0.7rem; color:var(--muted); margin-top:2px;">Számlán szereplő MJ/m³ (ált. 34,0–35,5)</div>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Fűtőérték alapja (Hu / Hs)</label>
                            <select id="ec-cfg-gas-basis" onchange="EnergyCostsViewModule.updateGasPreview()" style="width:100%;">
                                <option value="lhv">Alsó fűtőérték (Hu — standard)</option>
                                <option value="hhv">Felső fűtőérték (Hs — égéshő)</option>
                            </select>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Fűtőérték (kWh/m³, azonos alapon)</label>
                            <input id="ec-cfg-gas-cal-kwh" type="number" min="4" max="20" step="0.01" value="9.44" oninput="EnergyCostsViewModule.updateGasPreview()" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Gázkazán hatásfoka (%)</label>
                            <input id="ec-cfg-gas-eff" type="number" min="35" max="110" step="0.5" value="92" oninput="EnergyCostsViewModule.updateGasPreview()" style="width:100%;">
                            <div style="font-size:0.7rem; color:var(--muted); margin-top:2px;">Kondenzációs: Hu 98–106% / Hs 88–95%</div>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Nem fűtési gáz (HMV+főzés, m³/nap)</label>
                            <input id="ec-cfg-gas-nonheat" type="number" min="0" step="0.1" value="0" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Kedvezményes / alap ár (Ft/m³)</label>
                            <input id="ec-cfg-gas-p1" type="number" min="0" step="1" value="102" oninput="EnergyCostsViewModule.updateGasPreview()" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Keret feletti (piaci) ár (Ft/m³)</label>
                            <input id="ec-cfg-gas-p2" type="number" min="0" step="1" value="747" oninput="EnergyCostsViewModule.updateGasPreview()" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Havi alapdíj (Ft/hó)</label>
                            <input id="ec-cfg-gas-fixed" type="number" min="0" step="10" value="975" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Gáz primer tényező (e_gáz)</label>
                            <input id="ec-cfg-gas-pf" type="number" min="0.1" max="3.0" step="0.05" value="1.00" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--warning); font-weight:600; display:block; margin-bottom:3px;">Mérés előtt elhasznált gáz</label>
                            <input id="ec-cfg-gas-pre-val" type="number" min="0" step="1" value="0" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--warning); font-weight:600; display:block; margin-bottom:3px;">Előzetes fogyasztás egysége</label>
                            <select id="ec-cfg-gas-pre-unit" style="width:100%;">
                                <option value="m3">m³ (köbméter)</option>
                                <option value="mj">MJ (megajoule)</option>
                            </select>
                        </div>
                    </div>
                    <div id="ec-gas-cfg-preview" style="margin-top:8px; font-size:0.76rem; color:var(--muted);"></div>
                </div>

                <!-- 2. Villamos energia beállítások -->
                <div class="sub-form-panel" style="margin-bottom:14px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">
                        <div style="font-size:0.86rem; font-weight:700; color:#38bdf8;">⚡ Villamos energia (Kedvezményes 2 523 kWh/év keret, H-tarifa és előzetes fogyasztás)</div>
                        <div style="display:flex; gap:14px; flex-wrap:wrap;">
                            <label style="display:flex; align-items:center; gap:5px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-elec-enabled" type="checkbox" checked style="width:auto;"> Aktív
                            </label>
                            <label style="display:flex; align-items:center; gap:5px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-elec-tier" type="checkbox" checked style="width:auto;"> Áram kedvezményes sáv
                            </label>
                            <label style="display:flex; align-items:center; gap:5px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-elec-htariff" type="checkbox" style="width:auto;"> H-tarifa / vezérelt megjelölés
                            </label>
                        </div>
                    </div>
                    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap:10px;">
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Adatforrás</label>
                            <select id="ec-cfg-elec-source" style="width:100%;">
                                <option value="auto">Automatikus (HA vagy manuális)</option>
                                <option value="ha">Csak Home Assistant (elec_meter / grid)</option>
                                <option value="manual">Csak manuális óraállások</option>
                            </select>
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Éves kedvezményes keret (kWh)</label>
                            <input id="ec-cfg-elec-limit" type="number" min="0" step="10" value="2523" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Kedvezményes / alap ár (Ft/kWh)</label>
                            <input id="ec-cfg-elec-p1" type="number" min="0" step="0.1" value="36.9" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Keret feletti (piaci) ár (Ft/kWh)</label>
                            <input id="ec-cfg-elec-p2" type="number" min="0" step="0.1" value="70.1" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">H-tarifa ár (Ft/kWh)</label>
                            <input id="ec-cfg-elec-hprice" type="number" min="0" step="0.1" value="23.5" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Havi alapdíj (Ft/hó)</label>
                            <input id="ec-cfg-elec-fixed" type="number" min="0" step="10" value="0" style="width:100%;">
                        </div>
                        <div>
                            <label style="font-size:0.75rem; color:var(--warning); font-weight:600; display:block; margin-bottom:3px;">Mérés előtt elhasznált áram (kWh)</label>
                            <input id="ec-cfg-elec-pre" type="number" min="0" step="1" value="0" style="width:100%;">
                        </div>
                    </div>
                </div>

                <!-- 3. Tűzifa + 4. Víz beállítások -->
                <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap:14px;">
                    <div class="sub-form-panel" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px;">
                            <div style="font-size:0.86rem; font-weight:700; color:#4ade80;">🪵 Tűzifa / Biomassza</div>
                            <label style="display:flex; align-items:center; gap:5px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-wood-enabled" type="checkbox" checked style="width:auto;"> Aktív
                            </label>
                        </div>
                        <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap:10px;">
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Adatforrás</label>
                                <select id="ec-cfg-wood-source" style="width:100%;">
                                    <option value="manual">Manuális tűzifa-napló</option>
                                    <option value="auto">Automatikus (napló vagy HA becslés)</option>
                                    <option value="ha">HA vízköri hőből becsülve</option>
                                </select>
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Ár (Ft / mázsa = 100 kg)</label>
                                <input id="ec-cfg-wood-price" type="number" min="0" step="100" value="5500" style="width:100%;">
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Fűtőérték (kWh/kg)</label>
                                <input id="ec-cfg-wood-lhv" type="number" min="1.5" max="6" step="0.1" value="4.0" style="width:100%;">
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Kazán + puffer hatásfok (%)</label>
                                <input id="ec-cfg-wood-eff" type="number" min="35" max="98" step="1" value="75" style="width:100%;">
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Tömeg / ömlesztett m³ (kg)</label>
                                <input id="ec-cfg-wood-kgm3" type="number" min="300" max="1200" step="10" value="650" style="width:100%;">
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--warning); font-weight:600; display:block; margin-bottom:3px;">Mérés előtt elhasznált fa (q)</label>
                                <input id="ec-cfg-wood-pre" type="number" min="0" step="0.5" value="0" style="width:100%;">
                            </div>
                        </div>
                    </div>

                    <div class="sub-form-panel" style="margin:0;">
                        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px;">
                            <div style="font-size:0.86rem; font-weight:700; color:#60a5fa;">💧 Víz & Csatorna</div>
                            <label style="display:flex; align-items:center; gap:5px; font-size:0.8rem; cursor:pointer; color:var(--text);">
                                <input id="ec-cfg-water-enabled" type="checkbox" checked style="width:auto;"> Aktív
                            </label>
                        </div>
                        <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap:10px;">
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Adatforrás</label>
                                <select id="ec-cfg-water-source" style="width:100%;">
                                    <option value="auto">Automatikus (HA vagy manuális)</option>
                                    <option value="ha">Csak Home Assistant (water_meter)</option>
                                    <option value="manual">Csak manuális óraállások</option>
                                </select>
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Víz díj (Ft/m³)</label>
                                <input id="ec-cfg-water-price" type="number" min="0" step="10" value="450" style="width:100%;">
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Csatornadíj (Ft/m³)</label>
                                <input id="ec-cfg-sewer-price" type="number" min="0" step="10" value="550" style="width:100%;">
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--muted); display:block; margin-bottom:3px;">Havi alapdíj (Ft/hó)</label>
                                <input id="ec-cfg-water-fixed" type="number" min="0" step="10" value="0" style="width:100%;">
                            </div>
                            <div>
                                <label style="font-size:0.75rem; color:var(--warning); font-weight:600; display:block; margin-bottom:3px;">Mérés előtt elhasznált víz (m³)</label>
                                <input id="ec-cfg-water-pre" type="number" min="0" step="0.5" value="0" style="width:100%;">
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        `;
    }

    function onReadingTypeChange() {
        const typeEl = document.getElementById("ec-rd-type");
        const lblEl = document.getElementById("ec-rd-val-label");
        if (!typeEl || !lblEl) return;
        lblEl.textContent = typeEl.value === "elec" ? "Óraállás (kWh)" : "Óraállás (m³)";
    }

    function onGasMjChanged() {
        const mjEl = document.getElementById("ec-cfg-gas-mj-m3");
        const calEl = document.getElementById("ec-cfg-gas-cal-kwh");
        if (mjEl && calEl) {
            const mj = Number(mjEl.value) || 34.0;
            if (mj >= 15 && mj <= 60) {
                calEl.value = (mj / 3.6).toFixed(2);
            }
        }
        updateGasPreview();
    }

    function updateGasPreview() {
        const el = document.getElementById("ec-gas-cfg-preview");
        if (!el) return;
        const tieredGlobal = Boolean(document.getElementById("ec-cfg-tiered-enabled")?.checked);
        const gasTier = Boolean(document.getElementById("ec-cfg-gas-tier")?.checked);
        const limMj = Math.max(0, Number(document.getElementById("ec-cfg-gas-limit-mj")?.value) || 63645);
        const kids = Math.max(0, parseInt(document.getElementById("ec-cfg-gas-children")?.value, 10) || 0);
        const mjM3 = Math.max(15, Number(document.getElementById("ec-cfg-gas-mj-m3")?.value) || 34.0);
        const calKwh = Math.max(4, Number(document.getElementById("ec-cfg-gas-cal-kwh")?.value) || (mjM3 / 3.6));
        const effPct = Math.max(35, Number(document.getElementById("ec-cfg-gas-eff")?.value) || 92);
        const p1 = Math.max(0, Number(document.getElementById("ec-cfg-gas-p1")?.value) || 0);
        const p2 = Math.max(0, Number(document.getElementById("ec-cfg-gas-p2")?.value) || 0);

        const bonusM3 = kids >= 3 ? (600 + (kids - 3) * 300) : 0;
        const totLimMj = limMj + (bonusM3 * mjM3);
        const totLimM3 = totLimMj / mjM3;
        const usefulKwhPerM3 = calKwh * (effPct / 100);
        const ftPerKwhT1 = usefulKwhPerM3 > 0.1 ? (p1 / usefulKwhPerM3) : 0;
        const ftPerKwhT2 = usefulKwhPerM3 > 0.1 ? (p2 / usefulKwhPerM3) : 0;

        if (tieredGlobal && gasTier) {
            el.innerHTML = `📐 Teljes kedvezményes gázkeret: <strong>${Math.round(totLimMj).toLocaleString("hu-HU")} MJ</strong> (≈ <strong>${totLimM3.toFixed(1)} m³</strong>${bonusM3 > 0 ? `, benne +${bonusM3} m³ nagycsaládos pótlék` : ""}) • Hasznos hő: <strong>${usefulKwhPerM3.toFixed(2)} kWh/m³</strong> • Fajlagos hőár: <strong>${ftPerKwhT1.toFixed(1)} Ft/kWh</strong> (kereten belül) / <strong>${ftPerKwhT2.toFixed(1)} Ft/kWh</strong> (felette).`;
        } else {
            el.innerHTML = `📐 Sávos gázkeret kikapcsolva (fix ár: ${p1} Ft/m³) • Hasznos hő: <strong>${usefulKwhPerM3.toFixed(2)} kWh/m³</strong> • Fajlagos hőár: <strong>${ftPerKwhT1.toFixed(1)} Ft/kWh</strong>.`;
        }
    }

    function renderGasQuotaBox(gas) {
        const box = document.getElementById("ec-gas-quota-box");
        const srcBadge = document.getElementById("ec-gas-src-badge");
        if (!box) return;
        if (srcBadge) srcBadge.textContent = gas.enabled ? (gas.active_source || "Aktív") : "Kikapcsolva";

        if (!gas.enabled) {
            box.innerHTML = `<div style="color:var(--muted); font-size:0.84rem;">A földgáz figyelése ki van kapcsolva a lenti beállításokban.</div>`;
            return;
        }

        const pct = Math.min(100, Math.max(0, Number(gas.quota_used_pct || 0)));
        const barCol = !gas.tier_active ? "#38bdf8" : (gas.over_quota ? "#ef4444" : (pct >= 80 ? "#f59e0b" : "#22c55e"));
        const liveTxt = gas.ha_live_m3 !== null && gas.ha_live_m3 !== undefined
            ? `Élő HA óraállás: <strong>${fmtNum(gas.ha_live_m3, 2, " m³")}</strong>`
            : (gas.manual && gas.manual.latest_reading !== null && gas.manual.latest_reading !== undefined
                ? `Utolsó manuális állás (${esc(gas.manual.latest_date)}): <strong>${fmtNum(gas.manual.latest_reading, 2, " m³")}</strong>`
                : "Nincs élő vagy manuális óraállás");

        let quotaBarHtml = "";
        if (gas.tier_active) {
            const statusLine = gas.over_quota
                ? `<span style="color:#f87171; font-weight:700;">⚠️ Keret túllépve: +${fmtNum(gas.tier2_m3, 1, " m³")} (${Math.round(gas.tier2_mj || 0).toLocaleString("hu-HU")} MJ) piaci áron</span>`
                : `<span style="color:#4ade80; font-weight:600;">✅ Maradék kedvezményes keret: ${fmtNum(gas.remaining_m3, 1, " m³")} (${Math.round(gas.remaining_mj || 0).toLocaleString("hu-HU")} MJ)</span>`;
            const projLine = gas.projected_overrun_m3 > 0
                ? `<span style="color:#fbbf24;">Időarányos éves becslés: ${fmtNum(gas.projected_m3, 0, " m³")} (+${fmtNum(gas.projected_overrun_m3, 0, " m³")} várható túllépés)</span>`
                : `Időarányos éves becslés: ${fmtNum(gas.projected_m3, 0, " m³")} (kereten belül)`;

            quotaBarHtml = `
                <div style="margin-bottom:10px;">
                    <div style="display:flex; justify-content:space-between; font-size:0.78rem; margin-bottom:4px;">
                        <span>Felhasznált: <strong>${fmtNum(gas.total_m3, 1, " m³")}</strong> (${Math.round(gas.total_mj || 0).toLocaleString("hu-HU")} MJ)</span>
                        <span>Keret: <strong>${fmtNum(gas.limit_m3, 1, " m³")}</strong> (${Math.round(gas.limit_mj || 0).toLocaleString("hu-HU")} MJ) • <strong>${fmtNum(gas.quota_used_pct, 1, "%")}</strong></span>
                    </div>
                    <div style="width:100%; height:10px; background:rgba(148,163,184,0.2); border-radius:999px; overflow:hidden;">
                        <div style="width:${pct}%; height:100%; background:${barCol}; transition:width 0.3s ease;"></div>
                    </div>
                    <div style="font-size:0.77rem; margin-top:5px;">${statusLine}</div>
                    <div style="font-size:0.73rem; color:var(--muted); margin-top:2px;">${projLine}</div>
                </div>
            `;
        } else {
            quotaBarHtml = `
                <div style="padding:7px 9px; border-radius:6px; background:rgba(56,189,248,0.1); border:1px solid rgba(56,189,248,0.3); font-size:0.78rem; margin-bottom:10px;">
                    ℹ️ Kedvezményes sáv kikapcsolva — fix <strong>${fmtNum(gas.price_tier1_ft_per_m3, 1, " Ft/m³")}</strong> egységár aktív.
                </div>
            `;
        }

        box.innerHTML = `
            ${quotaBarHtml}
            <div style="display:grid; grid-template-columns: repeat(2, 1fr); gap:8px; font-size:0.8rem;">
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Mérés előtti + Mért</div>
                    <div style="font-weight:700; margin-top:2px;">${fmtNum(gas.pre_used_m3, 1)} + ${fmtNum(gas.measured_m3, 1)} m³</div>
                    <div style="font-size:0.71rem; color:var(--muted);">Hasznos fűtési hő: ~${Math.round(gas.useful_heat_kwh || 0).toLocaleString("hu-HU")} kWh</div>
                </div>
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Időszaki költség (alapdíjjal)</div>
                    <div style="font-weight:700; margin-top:2px;">${fmtFt(gas.total_cost_ft)}</div>
                    <div style="font-size:0.71rem; color:var(--muted);">Átlag: ${fmtNum(gas.blended_ft_per_m3, 1, " Ft/m³")} • ${fmtNum(gas.blended_ft_per_kwh, 1, " Ft/kWh")}</div>
                </div>
            </div>
            <div style="font-size:0.74rem; color:var(--muted); margin-top:8px;">${liveTxt}${gas.family_bonus_m3 > 0 ? ` • Nagycsaládos pótlék: +${gas.family_bonus_m3} m³` : ""}</div>
        `;
    }

    function renderElecQuotaBox(elec) {
        const box = document.getElementById("ec-elec-quota-box");
        const srcBadge = document.getElementById("ec-elec-src-badge");
        if (!box) return;
        if (srcBadge) srcBadge.textContent = elec.enabled ? (elec.active_source || "Aktív") : "Kikapcsolva";

        if (!elec.enabled) {
            box.innerHTML = `<div style="color:var(--muted); font-size:0.84rem;">A villamos energia figyelése ki van kapcsolva a lenti beállításokban.</div>`;
            return;
        }

        const pct = Math.min(100, Math.max(0, Number(elec.quota_used_pct || 0)));
        const barCol = !elec.tier_active ? "#38bdf8" : (elec.over_quota ? "#ef4444" : (pct >= 80 ? "#f59e0b" : "#22c55e"));
        const liveTxt = elec.ha_live_kwh !== null && elec.ha_live_kwh !== undefined
            ? `Élő HA óraállás: <strong>${fmtNum(elec.ha_live_kwh, 1, " kWh")}</strong>`
            : (elec.manual && elec.manual.latest_reading !== null && elec.manual.latest_reading !== undefined
                ? `Utolsó manuális állás (${esc(elec.manual.latest_date)}): <strong>${fmtNum(elec.manual.latest_reading, 1, " kWh")}</strong>`
                : `HA időszaki vételezés: <strong>${fmtNum(elec.ha_period_kwh, 1, " kWh")}</strong>`);

        let quotaBarHtml = "";
        if (elec.tier_active) {
            const statusLine = elec.over_quota
                ? `<span style="color:#f87171; font-weight:700;">⚠️ Keret túllépve: +${fmtNum(elec.tier2_kwh, 1, " kWh")} piaci áron</span>`
                : `<span style="color:#4ade80; font-weight:600;">✅ Maradék kedvezményes keret: ${fmtNum(elec.remaining_kwh, 1, " kWh")}</span>`;
            const projLine = elec.projected_overrun_kwh > 0
                ? `<span style="color:#fbbf24;">Időarányos éves becslés: ${fmtNum(elec.projected_kwh, 0, " kWh")} (+${fmtNum(elec.projected_overrun_kwh, 0, " kWh")} várható túllépés)</span>`
                : `Időarányos éves becslés: ${fmtNum(elec.projected_kwh, 0, " kWh")} (kereten belül)`;

            quotaBarHtml = `
                <div style="margin-bottom:10px;">
                    <div style="display:flex; justify-content:space-between; font-size:0.78rem; margin-bottom:4px;">
                        <span>Felhasznált: <strong>${fmtNum(elec.total_kwh, 1, " kWh")}</strong></span>
                        <span>Keret: <strong>${fmtNum(elec.limit_kwh, 0, " kWh")}</strong> • <strong>${fmtNum(elec.quota_used_pct, 1, "%")}</strong></span>
                    </div>
                    <div style="width:100%; height:10px; background:rgba(148,163,184,0.2); border-radius:999px; overflow:hidden;">
                        <div style="width:${pct}%; height:100%; background:${barCol}; transition:width 0.3s ease;"></div>
                    </div>
                    <div style="font-size:0.77rem; margin-top:5px;">${statusLine}</div>
                    <div style="font-size:0.73rem; color:var(--muted); margin-top:2px;">${projLine}</div>
                </div>
            `;
        } else {
            quotaBarHtml = `
                <div style="padding:7px 9px; border-radius:6px; background:rgba(56,189,248,0.1); border:1px solid rgba(56,189,248,0.3); font-size:0.78rem; margin-bottom:10px;">
                    ℹ️ Kedvezményes sáv kikapcsolva — fix <strong>${fmtNum(elec.price_tier1_ft_per_kwh, 1, " Ft/kWh")}</strong> egységár aktív.
                </div>
            `;
        }

        box.innerHTML = `
            ${quotaBarHtml}
            <div style="display:grid; grid-template-columns: repeat(2, 1fr); gap:8px; font-size:0.8rem;">
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Mérés előtti + Mért</div>
                    <div style="font-weight:700; margin-top:2px;">${fmtNum(elec.pre_used_kwh, 1)} + ${fmtNum(elec.measured_kwh, 1)} kWh</div>
                    <div style="font-size:0.71rem; color:var(--muted);">1. sáv: ${fmtNum(elec.tier1_kwh, 0)} • 2. sáv: ${fmtNum(elec.tier2_kwh, 0)} kWh</div>
                </div>
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Időszaki költség (alapdíjjal)</div>
                    <div style="font-weight:700; margin-top:2px;">${fmtFt(elec.total_cost_ft)}</div>
                    <div style="font-size:0.71rem; color:var(--muted);">Átlagár: ${fmtNum(elec.blended_ft_per_kwh, 1, " Ft/kWh")}${elec.h_tariff_enabled ? ` • H-tarifa: ${elec.h_tariff_ft_per_kwh} Ft` : ""}</div>
                </div>
            </div>
            <div style="font-size:0.74rem; color:var(--muted); margin-top:8px;">${liveTxt}</div>
        `;
    }

    function renderWoodSummaryBox(wood) {
        const box = document.getElementById("ec-wood-summary-box");
        const srcBadge = document.getElementById("ec-wood-src-badge");
        if (!box) return;
        if (srcBadge) srcBadge.textContent = wood.enabled ? (wood.active_source || "Aktív") : "Kikapcsolva";
        if (!wood.enabled) {
            box.innerHTML = `<div style="color:var(--muted); font-size:0.84rem;">A tűzifa figyelése ki van kapcsolva a lenti beállításokban.</div>`;
            return;
        }
        box.innerHTML = `
            <div style="display:grid; grid-template-columns: repeat(2, 1fr); gap:8px; font-size:0.8rem;">
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Összes felhasználás (előzetes + napló)</div>
                    <div style="font-weight:700; font-size:1.02rem; margin-top:2px;">${fmtNum(wood.total_q, 1, " q")} (${Math.round(wood.total_kg || 0).toLocaleString("hu-HU")} kg)</div>
                    <div style="font-size:0.71rem; color:var(--muted);">Előzetes: ${fmtNum(wood.pre_used_q, 1)} q • Napló/mért: ${fmtNum(wood.measured_q, 1)} q</div>
                </div>
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Időszaki költség & hasznos hő</div>
                    <div style="font-weight:700; font-size:1.02rem; margin-top:2px;">${fmtFt(wood.total_cost_ft)}</div>
                    <div style="font-size:0.71rem; color:var(--muted);">~${Math.round(wood.useful_heat_kwh || 0).toLocaleString("hu-HU")} kWh • ${fmtNum(wood.ft_per_kwh, 1, " Ft/kWh")}</div>
                </div>
            </div>
            <div style="font-size:0.74rem; color:var(--muted); margin-top:8px;">
                HA vízköri hő alapján becsült fogyás az időszakban: <strong>${fmtNum(wood.ha_estimated_q, 1, " q")}</strong> • Rögzített naplóbejegyzések: <strong>${wood.logs_count || 0} db</strong>.
            </div>
        `;
    }

    function renderWaterSummaryBox(water) {
        const box = document.getElementById("ec-water-summary-box");
        const srcBadge = document.getElementById("ec-water-src-badge");
        if (!box) return;
        if (srcBadge) srcBadge.textContent = water.enabled ? (water.active_source || "Aktív") : "Kikapcsolva";
        if (!water.enabled) {
            box.innerHTML = `<div style="color:var(--muted); font-size:0.84rem;">A víz- és csatornaköltség figyelése ki van kapcsolva (pl. saját kút esetén).</div>`;
            return;
        }
        const liveTxt = water.ha_live_m3 !== null && water.ha_live_m3 !== undefined
            ? `Élő HA óraállás: <strong>${fmtNum(water.ha_live_m3, 2, " m³")}</strong>`
            : (water.manual && water.manual.latest_reading !== null && water.manual.latest_reading !== undefined
                ? `Utolsó manuális állás (${esc(water.manual.latest_date)}): <strong>${fmtNum(water.manual.latest_reading, 2, " m³")}</strong>`
                : "Nincs élő vagy manuális vízóraállás");

        box.innerHTML = `
            <div style="display:grid; grid-template-columns: repeat(2, 1fr); gap:8px; font-size:0.8rem;">
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Időszaki vízfogyasztás</div>
                    <div style="font-weight:700; font-size:1.02rem; margin-top:2px;">${fmtNum(water.total_m3, 1, " m³")}</div>
                    <div style="font-size:0.71rem; color:var(--muted);">Előzetes: ${fmtNum(water.pre_used_m3, 1)} + Mért: ${fmtNum(water.measured_m3, 1)} m³</div>
                </div>
                <div style="background:var(--ha-bg-subpanel); border:1px solid var(--border); border-radius:7px; padding:8px;">
                    <div style="font-size:0.72rem; color:var(--muted);">Időszaki víz + csatornadíj</div>
                    <div style="font-weight:700; font-size:1.02rem; margin-top:2px;">${fmtFt(water.total_cost_ft)}</div>
                    <div style="font-size:0.71rem; color:var(--muted);">Együttes díj: ${fmtNum(water.combined_price_ft_per_m3, 0, " Ft/m³")} • Alapdíj: ${fmtFt(water.fixed_fee_ft)}</div>
                </div>
            </div>
            <div style="font-size:0.74rem; color:var(--muted); margin-top:8px;">${liveTxt}</div>
        `;
    }

    function renderReadingsTable(readings) {
        const tbody = document.getElementById("ec-readings-tbody");
        if (!tbody) return;
        if (!readings || readings.length === 0) {
            tbody.innerHTML = `<tr><td colspan="5" style="padding:10px; color:var(--muted);">Még nincs manuálisan rögzített mérőóraállás.</td></tr>`;
            return;
        }
        tbody.innerHTML = readings.map((r) => {
            const resetBadge = r.is_meter_reset
                ? ` <span class="badge badge-win" style="font-size:0.66rem;">Óracsere</span>`
                : "";
            return `
                <tr style="border-bottom:1px solid rgba(148,163,184,0.15);">
                    <td style="padding:6px; white-space:nowrap;">${esc(r.reading_date)}</td>
                    <td style="padding:6px; white-space:nowrap;">${esc(UTILITY_LABELS[r.utility_type] || r.utility_type)}</td>
                    <td style="padding:6px; font-weight:700; white-space:nowrap;">${fmtNum(r.reading_value, 2)} ${esc(r.unit || "")}${resetBadge}</td>
                    <td style="padding:6px; color:var(--muted);">${esc(r.note || "—")}</td>
                    <td style="padding:6px; text-align:right;">
                        <button type="button" class="btn btn-danger" style="padding:2px 7px; font-size:0.72rem;" onclick="EnergyCostsViewModule.deleteMeterReading(${Number(r.id)})">✕</button>
                    </td>
                </tr>
            `;
        }).join("");
    }

    function renderWoodLogsTable(logs) {
        const tbody = document.getElementById("ec-wood-logs-tbody");
        if (!tbody) return;
        if (!logs || logs.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" style="padding:10px; color:var(--muted);">Még nincs rögzített tűzifa-felhasználás.</td></tr>`;
            return;
        }
        tbody.innerHTML = logs.map((w) => `
            <tr style="border-bottom:1px solid rgba(148,163,184,0.15);">
                <td style="padding:6px; white-space:nowrap;">${esc(w.log_date)}</td>
                <td style="padding:6px; font-weight:700; white-space:nowrap;">${fmtNum(w.amount, 2)} ${esc(WOOD_UNIT_LABELS[w.unit] || w.unit)}</td>
                <td style="padding:6px; white-space:nowrap;">${Math.round(w.equivalent_kg || 0).toLocaleString("hu-HU")} kg</td>
                <td style="padding:6px; font-weight:600; white-space:nowrap;">${fmtFt(w.cost_ft)}</td>
                <td style="padding:6px; color:var(--muted);">${esc(w.note || "—")}</td>
                <td style="padding:6px; text-align:right;">
                    <button type="button" class="btn btn-danger" style="padding:2px 7px; font-size:0.72rem;" onclick="EnergyCostsViewModule.deleteWoodLog(${Number(w.id)})">✕</button>
                </td>
            </tr>
        `).join("");
    }

    function populateSettingsForm(s) {
        if (!s) return;
        const setVal = (id, v) => {
            const el = document.getElementById(id);
            if (el && v !== undefined && v !== null) el.value = v;
        };
        const setChk = (id, v) => {
            const el = document.getElementById(id);
            if (el) el.checked = Boolean(v);
        };

        setVal("ec-cfg-start-month", s.billing_period_start_month ?? 8);
        setVal("ec-cfg-start-day", s.billing_period_start_day ?? 1);
        setChk("ec-cfg-tiered-enabled", s.tiered_pricing_enabled !== false);

        setChk("ec-cfg-gas-enabled", s.gas_enabled !== false);
        setVal("ec-cfg-gas-source", s.gas_source_mode || "auto");
        setChk("ec-cfg-gas-tier", s.gas_tier_enabled !== false);
        setVal("ec-cfg-gas-limit-mj", s.gas_tier1_limit_mj ?? 63645);
        setVal("ec-cfg-gas-children", s.gas_family_children ?? 0);
        setVal("ec-cfg-gas-mj-m3", s.gas_mj_per_m3 ?? 34.0);
        setVal("ec-cfg-gas-basis", s.gas_calorific_basis || "lhv");
        setVal("ec-cfg-gas-cal-kwh", s.gas_calorific_kwh_per_m3 ?? 9.44);
        setVal("ec-cfg-gas-eff", s.gas_boiler_eff_pct ?? 92);
        setVal("ec-cfg-gas-nonheat", s.gas_non_heating_m3_per_day ?? 0);
        setVal("ec-cfg-gas-p1", s.gas_price_tier1_ft_per_m3 ?? 102);
        setVal("ec-cfg-gas-p2", s.gas_price_tier2_ft_per_m3 ?? 747);
        setVal("ec-cfg-gas-fixed", s.gas_fixed_fee_ft_per_month ?? 975);
        setVal("ec-cfg-gas-pf", s.gas_primary_factor ?? 1.0);
        setVal("ec-cfg-gas-pre-val", s.gas_pre_used_value ?? 0);
        setVal("ec-cfg-gas-pre-unit", s.gas_pre_used_unit || "m3");

        setChk("ec-cfg-elec-enabled", s.elec_enabled !== false);
        setVal("ec-cfg-elec-source", s.elec_source_mode || "auto");
        setChk("ec-cfg-elec-tier", s.elec_tier_enabled !== false);
        setVal("ec-cfg-elec-limit", s.elec_tier1_limit_kwh ?? 2523);
        setVal("ec-cfg-elec-p1", s.elec_price_tier1_ft_per_kwh ?? 36.9);
        setVal("ec-cfg-elec-p2", s.elec_price_tier2_ft_per_kwh ?? 70.1);
        setVal("ec-cfg-elec-fixed", s.elec_fixed_fee_ft_per_month ?? 0);
        setChk("ec-cfg-elec-htariff", Boolean(s.elec_h_tariff_enabled));
        setVal("ec-cfg-elec-hprice", s.elec_h_tariff_ft_per_kwh ?? 23.5);
        setVal("ec-cfg-elec-pre", s.elec_pre_used_kwh ?? 0);

        setChk("ec-cfg-wood-enabled", s.wood_enabled !== false);
        setVal("ec-cfg-wood-source", s.wood_source_mode || "manual");
        setVal("ec-cfg-wood-price", s.wood_price_ft_per_q ?? 5500);
        setVal("ec-cfg-wood-lhv", s.wood_lhv_kwh_per_kg ?? 4.0);
        setVal("ec-cfg-wood-eff", s.wood_boiler_eff_pct ?? 75);
        setVal("ec-cfg-wood-kgm3", s.wood_kg_per_m3 ?? 650);
        setVal("ec-cfg-wood-pre", s.wood_pre_used_q ?? 0);

        setChk("ec-cfg-water-enabled", s.water_enabled !== false);
        setVal("ec-cfg-water-source", s.water_source_mode || "auto");
        setVal("ec-cfg-water-price", s.water_price_ft_per_m3 ?? 450);
        setVal("ec-cfg-sewer-price", s.sewer_price_ft_per_m3 ?? 550);
        setVal("ec-cfg-water-fixed", s.water_fixed_fee_ft_per_month ?? 0);
        setVal("ec-cfg-water-pre", s.water_pre_used_m3 ?? 0);

        updateGasPreview();
    }

    async function refresh(manualClick = false) {
        ensureMounted();
        if (!viewEl) return;

        try {
            const res = await fetch(`/api/energy-costs/summary?_t=${Date.now()}`, { cache: "no-store" });
            if (!res.ok) return;
            const d = await res.json();
            lastSummary = d;

            const period = d.period || {};
            const totals = d.totals || {};
            const gas = d.gas || {};
            const elec = d.elec || {};
            const wood = d.wood || {};
            const water = d.water || {};
            const cfg = d.settings || {};

            const subEl = document.getElementById("ec-period-sub");
            if (subEl) {
                subEl.textContent = `Aktuális elszámolási időszak: ${period.label || "—"} (${period.elapsed_days || 0}. / ${period.total_days || 365}. nap • hátralévő: ${period.remaining_days || 0} nap)`;
            }
            const pBarLbl = document.getElementById("ec-period-bar-label");
            const pBarPct = document.getElementById("ec-period-bar-pct");
            const pBar = document.getElementById("ec-period-bar");
            if (pBarLbl) pBarLbl.textContent = `Időszak előrehaladása (${period.elapsed_days || 0} / ${period.total_days || 365} nap)`;
            if (pBarPct) pBarPct.textContent = `${fmtNum(period.elapsed_pct || 0, 1, "%")}`;
            if (pBar) pBar.style.width = `${Math.min(100, Math.max(0, Number(period.elapsed_pct || 0)))}%`;

            const tierBadge = document.getElementById("ec-tier-status-badge");
            if (tierBadge) {
                if (cfg.tiered_pricing_enabled) {
                    tierBadge.textContent = "🇭🇺 Sávos kedvezmény aktív";
                    tierBadge.style.background = "rgba(34,197,94,0.16)";
                    tierBadge.style.color = "#4ade80";
                } else {
                    tierBadge.textContent = "Fix egységár (sávok kikapcsolva)";
                    tierBadge.style.background = "rgba(148,163,184,0.16)";
                    tierBadge.style.color = "var(--muted)";
                }
            }

            document.getElementById("ec-kpi-total-ft").textContent = fmtFt(totals.grand_total_ft);
            document.getElementById("ec-kpi-total-sub").textContent = `Időarányos havi átlag: ${fmtFt(totals.monthly_avg_ft)}/hó`;

            document.getElementById("ec-kpi-gas-ft").textContent = gas.enabled ? fmtFt(gas.total_cost_ft) : "Kikapcsolva";
            document.getElementById("ec-kpi-gas-sub").textContent = gas.enabled
                ? `${fmtNum(gas.total_m3, 1, " m³")} • ${gas.tier_active ? (gas.over_quota ? "Túllépés!" : `Maradt: ${fmtNum(gas.remaining_m3, 0, " m³")}`) : "Fix ár"}`
                : "Nincs a rezsiben";

            document.getElementById("ec-kpi-elec-ft").textContent = elec.enabled ? fmtFt(elec.total_cost_ft) : "Kikapcsolva";
            document.getElementById("ec-kpi-elec-sub").textContent = elec.enabled
                ? `${fmtNum(elec.total_kwh, 0, " kWh")} • ${elec.tier_active ? (elec.over_quota ? "Túllépés!" : `Maradt: ${fmtNum(elec.remaining_kwh, 0, " kWh")}`) : "Fix ár"}`
                : "Nincs a rezsiben";

            const wwSum = (wood.enabled ? Number(wood.total_cost_ft || 0) : 0) + (water.enabled ? Number(water.total_cost_ft || 0) : 0);
            document.getElementById("ec-kpi-woodwater-ft").textContent = fmtFt(wwSum);
            document.getElementById("ec-kpi-woodwater-sub").textContent =
                `Tűzifa: ${wood.enabled ? `${fmtNum(wood.total_q, 1, " q")} (${fmtFt(wood.total_cost_ft)})` : "ki"} • Víz: ${water.enabled ? `${fmtNum(water.total_m3, 1, " m³")} (${fmtFt(water.total_cost_ft)})` : "ki"}`;

            renderGasQuotaBox(gas);
            renderElecQuotaBox(elec);
            renderWoodSummaryBox(wood);
            renderWaterSummaryBox(water);
            renderReadingsTable(d.readings || []);
            renderWoodLogsTable(d.wood_logs || []);
            populateSettingsForm(cfg);

            if (manualClick && typeof showToast === "function") {
                showToast("✅ Energiaköltségek és keretek frissítve.");
            }
        } catch (err) {
            console.error("Energiaköltségek betöltési hiba:", err);
        }
    }

    async function saveSettings() {
        const btn = document.getElementById("ec-save-settings-btn");
        if (btn) btn.disabled = true;
        try {
            const payload = {
                billing_period_start_month: parseInt(document.getElementById("ec-cfg-start-month").value, 10) || 8,
                billing_period_start_day: parseInt(document.getElementById("ec-cfg-start-day").value, 10) || 1,
                tiered_pricing_enabled: Boolean(document.getElementById("ec-cfg-tiered-enabled").checked),

                gas_enabled: Boolean(document.getElementById("ec-cfg-gas-enabled").checked),
                gas_source_mode: document.getElementById("ec-cfg-gas-source").value || "auto",
                gas_tier_enabled: Boolean(document.getElementById("ec-cfg-gas-tier").checked),
                gas_tier1_limit_mj: Number(document.getElementById("ec-cfg-gas-limit-mj").value) || 0,
                gas_family_children: parseInt(document.getElementById("ec-cfg-gas-children").value, 10) || 0,
                gas_mj_per_m3: Number(document.getElementById("ec-cfg-gas-mj-m3").value) || 34.0,
                gas_calorific_basis: document.getElementById("ec-cfg-gas-basis").value || "lhv",
                gas_calorific_kwh_per_m3: Number(document.getElementById("ec-cfg-gas-cal-kwh").value) || 9.44,
                gas_boiler_eff_pct: Number(document.getElementById("ec-cfg-gas-eff").value) || 92.0,
                gas_non_heating_m3_per_day: Number(document.getElementById("ec-cfg-gas-nonheat").value) || 0,
                gas_price_tier1_ft_per_m3: Number(document.getElementById("ec-cfg-gas-p1").value) || 0,
                gas_price_tier2_ft_per_m3: Number(document.getElementById("ec-cfg-gas-p2").value) || 0,
                gas_fixed_fee_ft_per_month: Number(document.getElementById("ec-cfg-gas-fixed").value) || 0,
                gas_primary_factor: Number(document.getElementById("ec-cfg-gas-pf").value) || 1.0,
                gas_pre_used_value: Number(document.getElementById("ec-cfg-gas-pre-val").value) || 0,
                gas_pre_used_unit: document.getElementById("ec-cfg-gas-pre-unit").value || "m3",

                elec_enabled: Boolean(document.getElementById("ec-cfg-elec-enabled").checked),
                elec_source_mode: document.getElementById("ec-cfg-elec-source").value || "auto",
                elec_tier_enabled: Boolean(document.getElementById("ec-cfg-elec-tier").checked),
                elec_tier1_limit_kwh: Number(document.getElementById("ec-cfg-elec-limit").value) || 0,
                elec_price_tier1_ft_per_kwh: Number(document.getElementById("ec-cfg-elec-p1").value) || 0,
                elec_price_tier2_ft_per_kwh: Number(document.getElementById("ec-cfg-elec-p2").value) || 0,
                elec_fixed_fee_ft_per_month: Number(document.getElementById("ec-cfg-elec-fixed").value) || 0,
                elec_h_tariff_enabled: Boolean(document.getElementById("ec-cfg-elec-htariff").checked),
                elec_h_tariff_ft_per_kwh: Number(document.getElementById("ec-cfg-elec-hprice").value) || 23.5,
                elec_pre_used_kwh: Number(document.getElementById("ec-cfg-elec-pre").value) || 0,

                wood_enabled: Boolean(document.getElementById("ec-cfg-wood-enabled").checked),
                wood_source_mode: document.getElementById("ec-cfg-wood-source").value || "manual",
                wood_price_ft_per_q: Number(document.getElementById("ec-cfg-wood-price").value) || 0,
                wood_lhv_kwh_per_kg: Number(document.getElementById("ec-cfg-wood-lhv").value) || 4.0,
                wood_boiler_eff_pct: Number(document.getElementById("ec-cfg-wood-eff").value) || 75.0,
                wood_kg_per_m3: Number(document.getElementById("ec-cfg-wood-kgm3").value) || 650.0,
                wood_pre_used_q: Number(document.getElementById("ec-cfg-wood-pre").value) || 0,

                water_enabled: Boolean(document.getElementById("ec-cfg-water-enabled").checked),
                water_source_mode: document.getElementById("ec-cfg-water-source").value || "auto",
                water_price_ft_per_m3: Number(document.getElementById("ec-cfg-water-price").value) || 0,
                sewer_price_ft_per_m3: Number(document.getElementById("ec-cfg-sewer-price").value) || 0,
                water_fixed_fee_ft_per_month: Number(document.getElementById("ec-cfg-water-fixed").value) || 0,
                water_pre_used_m3: Number(document.getElementById("ec-cfg-water-pre").value) || 0
            };

            const res = await fetch("/api/energy-costs/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            if (res.ok) {
                if (typeof showToast === "function") {
                    showToast("✅ Energiaköltség beállítások és keretek elmentve!");
                }
                await refresh(false);
            } else {
                const err = await res.json().catch(() => ({}));
                alert(err.detail || "Hiba történt a beállítások mentésekor.");
            }
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function addMeterReading() {
        const utype = document.getElementById("ec-rd-type").value;
        const rdate = document.getElementById("ec-rd-date").value || todayIso();
        const rval = Number(document.getElementById("ec-rd-value").value);
        const isReset = Boolean(document.getElementById("ec-rd-reset").checked);
        const note = (document.getElementById("ec-rd-note").value || "").trim();

        if (!Number.isFinite(rval) || rval < 0 || document.getElementById("ec-rd-value").value === "") {
            alert("Adj meg egy érvényes, nem negatív óraállást!");
            return;
        }

        const btn = document.getElementById("ec-add-rd-btn");
        if (btn) btn.disabled = true;
        try {
            const res = await fetch("/api/energy-costs/readings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    utility_type: utype,
                    reading_date: rdate,
                    reading_value: rval,
                    unit: utype === "elec" ? "kWh" : "m³",
                    is_meter_reset: isReset,
                    note: note
                })
            });
            if (res.ok) {
                document.getElementById("ec-rd-value").value = "";
                document.getElementById("ec-rd-note").value = "";
                document.getElementById("ec-rd-reset").checked = false;
                if (typeof showToast === "function") {
                    showToast("✅ Mérőóraállás rögzítve!");
                }
                await refresh(false);
            } else {
                const err = await res.json().catch(() => ({}));
                alert(err.detail || "Nem sikerült rögzíteni az óraállást.");
            }
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function deleteMeterReading(id) {
        if (!confirm("Törlöd ezt a mérőóraállást?")) return;
        const res = await fetch(`/api/energy-costs/readings/${id}`, { method: "DELETE" });
        if (res.ok) {
            if (typeof showToast === "function") showToast("🗑️ Óraállás törölve.");
            await refresh(false);
        }
    }

    async function addWoodLog() {
        const ldate = document.getElementById("ec-wd-date").value || todayIso();
        const amt = Number(document.getElementById("ec-wd-amount").value);
        const unit = document.getElementById("ec-wd-unit").value || "q";
        const rawCost = document.getElementById("ec-wd-cost").value.trim();
        const costFt = rawCost !== "" ? Number(rawCost) : null;
        const note = (document.getElementById("ec-wd-note").value || "").trim();

        if (!Number.isFinite(amt) || amt <= 0) {
            alert("Adj meg pozitív tűzifa mennyiséget!");
            return;
        }

        const btn = document.getElementById("ec-add-wd-btn");
        if (btn) btn.disabled = true;
        try {
            const res = await fetch("/api/energy-costs/wood-logs", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    log_date: ldate,
                    amount: amt,
                    unit: unit,
                    cost_ft: (costFt !== null && Number.isFinite(costFt)) ? costFt : null,
                    note: note
                })
            });
            if (res.ok) {
                document.getElementById("ec-wd-amount").value = "";
                document.getElementById("ec-wd-cost").value = "";
                document.getElementById("ec-wd-note").value = "";
                if (typeof showToast === "function") {
                    showToast("✅ Tűzifa bejegyzés rögzítve!");
                }
                await refresh(false);
            } else {
                const err = await res.json().catch(() => ({}));
                alert(err.detail || "Nem sikerült rögzíteni a tűzifa bejegyzést.");
            }
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function deleteWoodLog(id) {
        if (!confirm("Törlöd ezt a tűzifa bejegyzést?")) return;
        const res = await fetch(`/api/energy-costs/wood-logs/${id}`, { method: "DELETE" });
        if (res.ok) {
            if (typeof showToast === "function") showToast("🗑️ Tűzifa bejegyzés törölve.");
            await refresh(false);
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

            // A Megtérülés gomb közvetlen alá illesztjük be
            const roiBtn = document.getElementById("nav-btn-roi");
            const analysisBtn = document.getElementById("nav-btn-analysis");
            const entitiesBtn = Array.from(sidebarNav.children).find(
                (b) => (b.dataset.haViewKey || "") === "entities"
            );

            if (roiBtn && roiBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, roiBtn.nextSibling);
            } else if (roiBtn) {
                sidebarNav.appendChild(navBtnEl);
            } else if (analysisBtn && analysisBtn.nextSibling) {
                sidebarNav.insertBefore(navBtnEl, analysisBtn.nextSibling);
            } else if (entitiesBtn) {
                sidebarNav.insertBefore(navBtnEl, entitiesBtn);
            } else {
                sidebarNav.appendChild(navBtnEl);
            }

            sidebarNav.addEventListener("click", (e) => {
                const clicked = e.target.closest("button, a");
                if (clicked && clicked !== navBtnEl) {
                    hideEnergyCostsView();
                }
            });
        }
    }

    function init() {
        ensureMounted();
        if (!navBtnEl) {
            setTimeout(ensureMounted, 220);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => setTimeout(init, 120));
    } else {
        setTimeout(init, 150);
    }

    return {
        showEnergyCostsView,
        hideEnergyCostsView,
        refresh,
        saveSettings,
        addMeterReading,
        deleteMeterReading,
        addWoodLog,
        deleteWoodLog,
        onReadingTypeChange,
        onGasMjChanged,
        updateGasPreview
    };
})();
