window.HaPublishViewModule = (() => {
    let initialized = false;
    let currentConfig = null;
    let currentStatus = null;
    let currentGroupsMeta = {};
    let autoRefreshTimer = null;

    const INTERVAL_PRESETS = [
        { sec: 30, label: "30 mp" },
        { sec: 60, label: "1 perc" },
        { sec: 300, label: "5 perc" },
        { sec: 900, label: "15 perc" },
        { sec: 1800, label: "30 perc" },
        { sec: 3600, label: "1 óra" },
        { sec: 21600, label: "6 óra" },
        { sec: 43200, label: "12 óra" },
        { sec: 86400, label: "24 óra" },
    ];

    const PUBLISH_ICON = `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9"/><path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5"/><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5"/><path d="M19.1 4.9C23 8.8 23 15.1 19.1 19"/></svg>`;

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function notify(msg) {
        if (typeof window.showToast === "function") {
            window.showToast(msg);
        } else {
            console.log("[HA Publish]", msg);
        }
    }

    function formatIntervalHu(sec) {
        const s = Number(sec || 60);
        if (s < 60) return `${s} mp`;
        if (s % 3600 === 0) return `${s / 3600} óra`;
        if (s % 60 === 0) return `${s / 60} perc`;
        return `${s} mp`;
    }

    function ensureStyles() {
        if (document.getElementById("ha-publish-view-styles")) return;
        const style = document.createElement("style");
        style.id = "ha-publish-view-styles";
        style.textContent = `
            #view-ha-publish {
                display: none;
            }
            .hap-grid-2 {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(310px, 1fr));
                gap: 14px;
            }
            .hap-form-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
                gap: 12px;
                align-items: end;
            }
            .hap-field {
                display: flex;
                flex-direction: column;
                gap: 5px;
            }
            .hap-field label {
                font-size: 0.8rem;
                font-weight: 600;
                color: var(--muted, var(--ha-text-muted, #94a3b8));
            }
            .hap-field input[type="text"],
            .hap-field input[type="number"],
            .hap-field input[type="password"],
            .hap-field input[type="time"],
            .hap-field select {
                padding: 8px 10px;
                border-radius: 7px;
                border: 1px solid var(--border, var(--ha-border-strong, rgba(148, 163, 184, 0.28)));
                background: var(--bg-input, var(--ha-bg-subpanel, rgba(15, 23, 42, 0.35)));
                color: var(--text, var(--ha-text, #e2e8f0));
                font-size: 0.86rem;
                box-sizing: border-box;
                width: 100%;
            }
            .hap-pill {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 4px 10px;
                border-radius: 999px;
                font-size: 0.78rem;
                font-weight: 600;
                border: 1px solid transparent;
            }
            .hap-pill-ok {
                background: rgba(16, 185, 129, 0.15);
                border-color: rgba(16, 185, 129, 0.45);
                color: #34d399;
            }
            .hap-pill-warn {
                background: rgba(245, 158, 11, 0.15);
                border-color: rgba(245, 158, 11, 0.45);
                color: #fbbf24;
            }
            .hap-pill-err {
                background: rgba(239, 68, 68, 0.15);
                border-color: rgba(239, 68, 68, 0.45);
                color: #f87171;
            }
            .hap-pill-muted {
                background: rgba(148, 163, 184, 0.14);
                border-color: rgba(148, 163, 184, 0.32);
                color: var(--muted, var(--ha-text-muted, #94a3b8));
            }
            .hap-group-card {
                border: 1px solid var(--border, var(--ha-border, rgba(148, 163, 184, 0.22)));
                border-radius: 10px;
                padding: 13px;
                background: var(--ha-bg-subpanel, rgba(148, 163, 184, 0.05));
                display: flex;
                flex-direction: column;
                gap: 8px;
            }
            .hap-table-wrap {
                overflow-x: auto;
                margin-top: 8px;
            }
            .hap-table {
                width: 100%;
                border-collapse: collapse;
                font-size: 0.83rem;
            }
            .hap-table th,
            .hap-table td {
                padding: 8px 9px;
                border-bottom: 1px solid var(--border, var(--ha-border, rgba(148, 163, 184, 0.18)));
                text-align: left;
                vertical-align: middle;
            }
            .hap-table th {
                font-size: 0.76rem;
                text-transform: uppercase;
                letter-spacing: 0.03em;
                color: var(--muted, var(--ha-text-muted, #94a3b8));
                white-space: nowrap;
            }
            .hap-entity-chip {
                font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
                font-size: 0.76rem;
                padding: 2px 6px;
                border-radius: 5px;
                background: rgba(148, 163, 184, 0.15);
                cursor: pointer;
                display: inline-block;
                margin-top: 3px;
                border: 1px solid transparent;
            }
            .hap-entity-chip:hover {
                border-color: var(--ha-primary, #03a9f4);
            }
            .hap-inline-ctrl {
                display: flex;
                align-items: center;
                gap: 6px;
                flex-wrap: nowrap;
            }
            .hap-events-box {
                font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
                font-size: 0.77rem;
                max-height: 150px;
                overflow-y: auto;
                padding: 8px 10px;
                border-radius: 8px;
                background: var(--ha-bg-subpanel, rgba(15, 23, 42, 0.3));
                border: 1px solid var(--border, var(--ha-border, rgba(148, 163, 184, 0.2)));
            }
            .hap-inline-ctrl select,
            .hap-inline-ctrl input {
                padding: 5px 7px;
                border-radius: 6px;
                border: 1px solid var(--border, var(--ha-border-strong, rgba(148, 163, 184, 0.28)));
                background: var(--bg-input, var(--ha-bg-subpanel, rgba(15, 23, 42, 0.35)));
                color: var(--text, var(--ha-text, #e2e8f0));
                font-size: 0.8rem;
            }
            .hap-nav-dot {
                display: inline-block;
                width: 7px;
                height: 7px;
                border-radius: 50%;
                margin-left: auto;
                background: #10b981;
                flex-shrink: 0;
            }
            html[data-skin="light"] .hap-field input,
            html[data-skin="light"] .hap-field select,
            html[data-skin="light"] .hap-inline-ctrl select,
            html[data-skin="light"] .hap-inline-ctrl input {
                background: #ffffff;
                color: #0f172a;
                border-color: rgba(15, 23, 42, 0.22);
            }
            html[data-skin="light"] .hap-pill-ok {
                background: #ecfdf5;
                border-color: rgba(5, 150, 105, 0.4);
                color: #047857;
            }
            html[data-skin="light"] .hap-pill-warn {
                background: #fffbeb;
                border-color: rgba(217, 119, 6, 0.45);
                color: #b45309;
            }
            html[data-skin="light"] .hap-pill-err {
                background: #fef2f2;
                border-color: rgba(220, 38, 38, 0.45);
                color: #b91c1c;
            }
        `;
        document.head.appendChild(style);
    }

    function findSafeViewHost() {
        // Pontosan a többi fő nézet (view-dashboard stb.) testvéreként csatoljuk, soha ne egy másik view-* belsejébe!
        const siblingRef =
            document.getElementById("view-dashboard") ||
            document.getElementById("view-entities") ||
            document.getElementById("view-settings") ||
            document.getElementById("view-system");
        if (siblingRef && siblingRef.parentElement) {
            return siblingRef.parentElement;
        }
        return document.getElementById("ha-main-workspace") || document.body;
    }

    function ensureViewContainer() {
        const host = findSafeViewHost();
        let el = document.getElementById("view-ha-publish");
        if (el) {
            if (el.parentElement !== host) {
                host.appendChild(el);
            }
            return el;
        }

        el = document.createElement("div");
        el.id = "view-ha-publish";
        const dash = document.getElementById("view-dashboard");
        if (dash && dash.classList.contains("container") && !host.classList.contains("container")) {
            el.classList.add("container");
        }
        el.style.display = "none";
        el.innerHTML = `
            <div class="card" style="margin-bottom:14px;">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-bottom:12px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;">📡 HA Publikálás (MQTT Auto-Discovery)</h2>
                        <div style="font-size:0.82rem; color:var(--muted, var(--ha-text-muted)); margin-top:4px;">
                            Számított energetikai, puffer-, rezsi- és riasztási szenzorok visszaküldése Home Assistantba natív eszközként.
                        </div>
                    </div>
                    <div id="hap-status-badges" style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;"></div>
                </div>

                <div id="hap-paho-warning" style="display:none; padding:10px 12px; border-radius:8px; background:rgba(239,68,68,0.14); border:1px solid rgba(239,68,68,0.45); color:#ef4444; font-size:0.84rem; margin-bottom:12px;">
                    ⚠️ A <code>paho-mqtt</code> Python csomag még nincs telepítve a virtuális környezetben. Futtasd a szerveren:
                    <code>./venv/bin/pip install paho-mqtt</code>, majd indítsd újra a szolgáltatást.
                </div>

                <div id="hap-error-box" style="display:none; padding:9px 12px; border-radius:8px; background:rgba(245,158,11,0.14); border:1px solid rgba(245,158,11,0.45); color:#d97706; font-size:0.83rem; margin-bottom:12px;"></div>

                <div style="display:flex; gap:18px; flex-wrap:wrap; align-items:center; padding:10px 12px; border-radius:8px; background:var(--ha-bg-subpanel, rgba(148,163,184,0.08)); border:1px solid var(--border, var(--ha-border)); margin-bottom:14px;">
                    <label style="display:inline-flex; align-items:center; gap:8px; cursor:pointer; font-weight:700; font-size:0.9rem;">
                        <input type="checkbox" id="hap-enabled" style="width:17px; height:17px;">
                        <span>MQTT Publikálás engedélyezése</span>
                    </label>
                    <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-size:0.84rem;">
                        <input type="checkbox" id="hap-publish-on-enable" style="width:15px; height:15px;">
                        <span>Kezdőérték küldése első engedélyezéskor (elkerüli az <code>unknown</code> állapotot)</span>
                    </label>
                </div>

                <div class="hap-form-grid">
                    <div class="hap-field">
                        <label for="hap-broker-host">MQTT Bróker cím (IP / hosztnév)</label>
                        <input type="text" id="hap-broker-host" placeholder="pl. 192.168.1.30 vagy core-mosquitto">
                    </div>
                    <div class="hap-field">
                        <label for="hap-broker-port">Port</label>
                        <input type="number" id="hap-broker-port" min="1" max="65535" value="1883">
                    </div>
                    <div class="hap-field">
                        <label for="hap-username">Felhasználónév (opcionális)</label>
                        <input type="text" id="hap-username" placeholder="mqtt_user" autocomplete="off">
                    </div>
                    <div class="hap-field">
                        <label for="hap-password">Jelszó (titkosítva tárolva)</label>
                        <input type="password" id="hap-password" placeholder="Csak cseréhez írj be újat" autocomplete="new-password">
                    </div>
                    <div class="hap-field">
                        <label for="hap-discovery-prefix">HA Discovery prefix</label>
                        <input type="text" id="hap-discovery-prefix" value="homeassistant">
                    </div>
                    <div class="hap-field">
                        <label for="hap-entity-prefix">Entitás / Topic előtag</label>
                        <input type="text" id="hap-entity-prefix" value="energetics_monitor">
                    </div>
                    <div class="hap-field" style="justify-content:flex-end;">
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; padding-bottom:8px;">
                            <input type="checkbox" id="hap-use-tls">
                            <span>TLS titkosítás (port 8883)</span>
                        </label>
                    </div>
                    <div class="hap-field" style="justify-content:flex-end;">
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; padding-bottom:8px;">
                            <input type="checkbox" id="hap-clear-password">
                            <span>Mentett jelszó törlése</span>
                        </label>
                    </div>
                </div>

                <div style="display:flex; gap:9px; flex-wrap:wrap; margin-top:14px; align-items:center;">
                    <button type="button" class="btn" id="hap-save-btn">💾 Beállítások mentése</button>
                    <button type="button" class="btn btn-secondary" id="hap-test-btn">🔌 Kapcsolat tesztelése</button>
                    <button type="button" class="btn btn-secondary" id="hap-publish-all-btn">🚀 Összes aktív küldése most</button>
                    <button type="button" class="btn btn-secondary" id="hap-refresh-btn">🔄 Állapot frissítése</button>
                    <button type="button" class="btn btn-secondary" id="hap-clear-disc-btn" style="margin-left:auto; border-color:rgba(239,68,68,0.45); color:#ef4444;">🧹 Discovery entitások törlése</button>
                </div>
                <div id="hap-test-result" style="margin-top:10px; font-size:0.83rem; display:none;"></div>

                <div style="margin-top:12px;">
                    <div style="font-size:0.78rem; font-weight:600; color:var(--muted, var(--ha-text-muted)); margin-bottom:5px;">
                        Eseménynapló (részletek a <code>data/system.log</code> fájlban is)
                    </div>
                    <div id="hap-events-log" class="hap-events-box">Még nincs rögzített esemény.</div>
                </div>
            </div>

            <div class="card" style="margin-bottom:14px;">
                <h3 style="margin:0 0 6px 0;">⏱️ Csoport alapértelmezett ütemezése</h3>
                <div style="font-size:0.81rem; color:var(--muted, var(--ha-text-muted)); margin-bottom:12px;">
                    Állítsd be csoportonként, hogy <strong>intervallum</strong> szerint (pl. 60 mp, 15 perc) vagy <strong>fix napi időpontban</strong> (pl. 03:00, 20:00) frissüljenek a szenzorok. Az alsó táblázatban bármelyik topic egyedileg felülírható.
                </div>
                <div id="hap-groups-container" class="hap-grid-2"></div>
            </div>

            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:6px;">
                    <div>
                        <h3 style="margin:0;">📋 Publikált szenzorok és egyedi topic-ütemezés</h3>
                        <div style="font-size:0.8rem; color:var(--muted, var(--ha-text-muted)); margin-top:3px;">
                            Kattints bármelyik <code>sensor.*</code> / <code>binary_sensor.*</code> azonosítóra a vágólapra másoláshoz. Módosítás után kattints a fenti <strong>Beállítások mentése</strong> gombra.
                        </div>
                    </div>
                    <select id="hap-group-filter" style="padding:6px 10px; border-radius:7px; border:1px solid var(--border, var(--ha-border-strong)); background:var(--bg-input, var(--ha-bg-subpanel)); color:var(--text, var(--ha-text)); font-size:0.82rem;">
                        <option value="all">Összes csoport (15 szenzor)</option>
                        <option value="heating">Fűtés &amp; Puffer</option>
                        <option value="costs">Rezsi &amp; Keretek</option>
                        <option value="rating">Épületenergetika</option>
                        <option value="alerts">Állapotok &amp; Riasztások</option>
                    </select>
                </div>
                <div class="hap-table-wrap">
                    <table class="hap-table">
                        <thead>
                            <tr>
                                <th>Szenzor / HA entitás</th>
                                <th>Csoport</th>
                                <th>Ütemezés</th>
                                <th>Utolsó érték</th>
                                <th>Utolsó küldés</th>
                                <th>Következő futás</th>
                                <th>Művelet</th>
                            </tr>
                        </thead>
                        <tbody id="hap-topics-tbody">
                            <tr><td colspan="7" style="color:var(--muted);">Betöltés...</td></tr>
                        </tbody>
                    </table>
                </div>
            </div>
        `;
        host.appendChild(el);

        el.querySelector("#hap-save-btn").addEventListener("click", saveConfig);
        el.querySelector("#hap-test-btn").addEventListener("click", testConnection);
        el.querySelector("#hap-publish-all-btn").addEventListener("click", () => publishNow(null));
        el.querySelector("#hap-refresh-btn").addEventListener("click", () => loadAll(true));
        el.querySelector("#hap-clear-disc-btn").addEventListener("click", clearDiscovery);
        el.querySelector("#hap-group-filter").addEventListener("change", () => renderTopicsTable());

        return el;
    }

    function ensureSidebarButton() {
        const sidebarNav = document.getElementById("ha-sidebar-nav");
        if (!sidebarNav) return false;
        if (document.getElementById("nav-btn-ha-publish")) return true;

        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "nav-btn-ha-publish";
        btn.className = "btn btn-secondary";
        btn.dataset.haViewKey = "ha-publish";
        btn.innerHTML = `<span class="ha-nav-icon">${PUBLISH_ICON}</span><span>HA Publikálás</span><span id="hap-nav-active-dot" class="hap-nav-dot" style="display:none;" title="MQTT publikálás aktív"></span>`;
        btn.addEventListener("click", () => {
            showHaPublishView();
        });

        const navBtns = Array.from(sidebarNav.querySelectorAll("button, a"));
        const entitiesBtn = navBtns.find((b) => {
            const txt = (b.textContent || "").toLowerCase();
            const k = (b.dataset && b.dataset.haViewKey) || "";
            return k === "entities" || txt.includes("entit");
        });

        if (entitiesBtn && entitiesBtn.nextSibling) {
            sidebarNav.insertBefore(btn, entitiesBtn.nextSibling);
        } else {
            sidebarNav.appendChild(btn);
        }

        sidebarNav.addEventListener("click", (ev) => {
            const clickedBtn = ev.target && ev.target.closest("button, a");
            if (clickedBtn && clickedBtn.id !== "nav-btn-ha-publish") {
                hideHaPublishView();
            }
        });

        return true;
    }

    function wrapExternalNavigators() {
        if (typeof window.switchTopNav === "function" && !window.switchTopNav.__haPublishWrapped) {
            const orig = window.switchTopNav;
            const wrapped = function (...args) {
                hideHaPublishView();
                return orig.apply(this, args);
            };
            wrapped.__haPublishWrapped = true;
            window.switchTopNav = wrapped;
        }

        const modHooks = [
            ["AnalysisViewModule", "showAnalysisView"],
            ["RoiViewModule", "showRoiView"],
            ["EnergyCostsViewModule", "showEnergyCostsView"],
            ["ChartsViewModule", "showChartsView"],
        ];
        modHooks.forEach(([modName, fnName]) => {
            const mod = window[modName];
            if (mod && typeof mod[fnName] === "function" && !mod[fnName].__haPublishWrapped) {
                const origFn = mod[fnName];
                const wrappedFn = function (...args) {
                    hideHaPublishView();
                    return origFn.apply(this, args);
                };
                wrappedFn.__haPublishWrapped = true;
                mod[fnName] = wrappedFn;
            }
        });
    }

    function hideAllOtherViews(selfEl) {
        const candidates = document.querySelectorAll('[id^="view-"]');
        candidates.forEach((node) => {
            if (node === selfEl) return;
            // Soha ne rejtsünk el olyan konténert, amely tartalmazza a saját nézetünket!
            if (selfEl && node.contains(selfEl)) return;
            node.style.display = "none";
        });
        if (window.AnalysisViewModule && typeof window.AnalysisViewModule.hideAnalysisView === "function") {
            try { window.AnalysisViewModule.hideAnalysisView(); } catch (_) {}
        }
        if (window.RoiViewModule && typeof window.RoiViewModule.hideRoiView === "function") {
            try { window.RoiViewModule.hideRoiView(); } catch (_) {}
        }
        if (window.EnergyCostsViewModule && typeof window.EnergyCostsViewModule.hideEnergyCostsView === "function") {
            try { window.EnergyCostsViewModule.hideEnergyCostsView(); } catch (_) {}
        }
        if (window.ChartsViewModule && typeof window.ChartsViewModule.hideChartsView === "function") {
            try { window.ChartsViewModule.hideChartsView(); } catch (_) {}
        }
    }

    function showHaPublishView() {
        ensureStyles();
        wrapExternalNavigators();
        const el = ensureViewContainer();
        hideAllOtherViews(el);
        el.style.display = "block";

        // Biztonsági háló: ha bármelyik ős elem display:none maradt volna, áttesszük közvetlenül a fő munkaterületbe
        let p = el.parentElement;
        while (p && p !== document.body) {
            if (window.getComputedStyle(p).display === "none") {
                const ws = document.getElementById("ha-main-workspace") || document.body;
                ws.appendChild(el);
                break;
            }
            p = p.parentElement;
        }

        if (window.HaLayout && typeof window.HaLayout.syncActiveNav === "function") {
            window.HaLayout.syncActiveNav();
            setTimeout(() => window.HaLayout.syncActiveNav(), 30);
        }
        loadAll(false);
        if (autoRefreshTimer) clearInterval(autoRefreshTimer);
        autoRefreshTimer = setInterval(() => {
            const v = document.getElementById("view-ha-publish");
            if (v && v.style.display !== "none") {
                refreshStatusOnly();
            }
        }, 15000);
    }

    function hideHaPublishView() {
        const el = document.getElementById("view-ha-publish");
        if (el) el.style.display = "none";
        if (autoRefreshTimer) {
            clearInterval(autoRefreshTimer);
            autoRefreshTimer = null;
        }
    }

    function buildIntervalSelectOptions(selectedSec) {
        const val = Number(selectedSec || 60);
        let found = false;
        let html = INTERVAL_PRESETS.map((p) => {
            if (p.sec === val) found = true;
            return `<option value="${p.sec}" ${p.sec === val ? "selected" : ""}>${esc(p.label)}</option>`;
        }).join("");
        if (!found) {
            html = `<option value="${val}" selected>${esc(formatIntervalHu(val))}</option>` + html;
        }
        return html;
    }

    function renderGroupCards() {
        const wrap = document.getElementById("hap-groups-container");
        if (!wrap || !currentConfig) return;
        const gs = currentConfig.group_schedules || {};
        const order = ["heating", "costs", "rating", "alerts"];

        wrap.innerHTML = order.map((gKey) => {
            const meta = currentGroupsMeta[gKey] || { label: gKey, description: "" };
            const sch = gs[gKey] || { mode: "interval", interval_sec: 300, daily_time: "08:00" };
            const mode = sch.mode || "interval";
            return `
                <div class="hap-group-card" data-group-key="${esc(gKey)}">
                    <div>
                        <div style="font-weight:700; font-size:0.92rem;">${esc(meta.label)}</div>
                        <div style="font-size:0.78rem; color:var(--muted, var(--ha-text-muted)); margin-top:2px;">${esc(meta.description || "")}</div>
                    </div>
                    <div class="hap-inline-ctrl" style="margin-top:4px;">
                        <select class="hap-grp-mode" data-group="${esc(gKey)}" style="flex:1;">
                            <option value="interval" ${mode === "interval" ? "selected" : ""}>Intervallum</option>
                            <option value="daily_time" ${mode === "daily_time" ? "selected" : ""}>Fix napi időpont</option>
                            <option value="disabled" ${mode === "disabled" ? "selected" : ""}>Kikapcsolva</option>
                        </select>
                        <select class="hap-grp-interval" data-group="${esc(gKey)}" style="width:115px; display:${mode === "interval" ? "inline-block" : "none"};">
                            ${buildIntervalSelectOptions(sch.interval_sec)}
                        </select>
                        <input type="time" class="hap-grp-time" data-group="${esc(gKey)}" value="${esc(sch.daily_time || "08:00")}" style="width:105px; display:${mode === "daily_time" ? "inline-block" : "none"};">
                    </div>
                </div>
            `;
        }).join("");

        wrap.querySelectorAll(".hap-grp-mode").forEach((sel) => {
            sel.addEventListener("change", () => {
                const g = sel.dataset.group;
                const mode = sel.value;
                const intEl = wrap.querySelector(`.hap-grp-interval[data-group="${g}"]`);
                const timeEl = wrap.querySelector(`.hap-grp-time[data-group="${g}"]`);
                if (intEl) intEl.style.display = mode === "interval" ? "inline-block" : "none";
                if (timeEl) timeEl.style.display = mode === "daily_time" ? "inline-block" : "none";
            });
        });
    }

    function renderStatusBadges() {
        const box = document.getElementById("hap-status-badges");
        const pahoWarn = document.getElementById("hap-paho-warning");
        const errBox = document.getElementById("hap-error-box");
        const evBox = document.getElementById("hap-events-log");
        const dot = document.getElementById("hap-nav-active-dot");
        if (!box || !currentStatus) return;

        const pahoOk = Boolean(currentStatus.paho_available);
        const enabled = Boolean(currentStatus.enabled);
        const connected = Boolean(currentStatus.connected);
        const lastErr = String(currentStatus.last_error || "").trim();
        const lastErrAt = String(currentStatus.last_error_at || "").trim();
        const lastOkAt = String(currentStatus.last_success_at || "").trim();
        const decryptErr = Boolean(currentStatus.password_decrypt_error);

        if (pahoWarn) pahoWarn.style.display = pahoOk ? "none" : "block";
        if (errBox) {
            const combinedErr = decryptErr
                ? "Az adatbázisban tárolt MQTT jelszó nem fejthető vissza — add meg újra és mentsd el."
                : lastErr;
            if (combinedErr && pahoOk) {
                errBox.style.display = "block";
                errBox.textContent = `⚠️ ${lastErrAt ? `[${lastErrAt}] ` : ""}${combinedErr}`;
            } else {
                errBox.style.display = "none";
            }
        }
        if (evBox) {
            const events = Array.isArray(currentStatus.recent_events) ? currentStatus.recent_events : [];
            if (events.length) {
                evBox.innerHTML = events.map((ev) => {
                    const lvl = String(ev.level || "INFO");
                    const color = lvl === "ERROR" ? "#f87171" : (lvl === "WARN" ? "#fbbf24" : "#34d399");
                    return `<div style="margin-bottom:2px;"><span style="color:var(--muted);">${esc(ev.ts)}</span> <strong style="color:${color};">[${esc(lvl)}]</strong> ${esc(ev.message)}</div>`;
                }).join("");
            } else if (lastOkAt) {
                evBox.textContent = `Utolsó sikeres küldés: ${lastOkAt}`;
            } else {
                evBox.textContent = "Még nincs rögzített esemény.";
            }
        }
        if (dot) dot.style.display = enabled ? "inline-block" : "none";

        const badges = [];
        if (!pahoOk) {
            badges.push(`<span class="hap-pill hap-pill-err">paho-mqtt hiányzik</span>`);
        } else if (!enabled) {
            badges.push(`<span class="hap-pill hap-pill-muted">Kikapcsolva</span>`);
        } else if (connected) {
            badges.push(`<span class="hap-pill hap-pill-ok">● Bróker csatlakozva</span>`);
        } else {
            badges.push(`<span class="hap-pill hap-pill-warn">● Aktív (kapcsolódásra vár)</span>`);
        }
        if (lastOkAt) {
            badges.push(`<span class="hap-pill hap-pill-muted" title="Utolsó sikeres küldés">✓ ${esc(lastOkAt)}</span>`);
        }
        if (currentStatus.availability_topic) {
            badges.push(`<span class="hap-pill hap-pill-muted" title="LWT elérhetőségi topic">LWT: ${esc(currentStatus.availability_topic)}</span>`);
        }
        box.innerHTML = badges.join("");
    }

    function renderTopicsTable() {
        const tbody = document.getElementById("hap-topics-tbody");
        if (!tbody || !currentStatus) return;

        const filterEl = document.getElementById("hap-group-filter");
        const activeFilter = filterEl ? filterEl.value : "all";
        const rows = (currentStatus.topics || []).filter((t) => activeFilter === "all" || t.group === activeFilter);

        if (!rows.length) {
            tbody.innerHTML = `<tr><td colspan="7" style="color:var(--muted);">Nincs megjeleníthető szenzor ebben a szűrésben.</td></tr>`;
            return;
        }

        const tScheds = (currentConfig && currentConfig.topic_schedules) || {};

        tbody.innerHTML = rows.map((t) => {
            const ts = tScheds[t.key] || t.topic_schedule || { mode: "inherit", interval_sec: 300, daily_time: "08:00" };
            const mode = ts.mode || "inherit";
            const eff = t.effective_schedule || {};
            const effDesc = eff.mode === "disabled"
                ? "Kikapcsolva"
                : eff.mode === "daily_time"
                    ? `Napi ${eff.daily_time}`
                    : formatIntervalHu(eff.interval_sec);

            const valStr = (t.last_value !== null && t.last_value !== undefined && t.last_value !== "")
                ? `${esc(t.last_value)}${t.unit ? " " + esc(t.unit) : ""}`
                : `<span style="color:var(--muted);">—</span>`;

            return `
                <tr data-topic-key="${esc(t.key)}">
                    <td>
                        <div style="font-weight:600;">${esc(t.name)}</div>
                        <span class="hap-entity-chip" data-copy="${esc(t.entity_id)}" title="Kattints a másoláshoz">${esc(t.entity_id)}</span>
                    </td>
                    <td style="white-space:nowrap; font-size:0.79rem; color:var(--muted);">${esc(t.group_label)}</td>
                    <td>
                        <div class="hap-inline-ctrl">
                            <select class="hap-top-mode" data-topic="${esc(t.key)}">
                                <option value="inherit" ${mode === "inherit" ? "selected" : ""}>Csoport (${esc(effDesc)})</option>
                                <option value="interval" ${mode === "interval" ? "selected" : ""}>Intervallum</option>
                                <option value="daily_time" ${mode === "daily_time" ? "selected" : ""}>Fix időpont</option>
                                <option value="disabled" ${mode === "disabled" ? "selected" : ""}>Kikapcsolva</option>
                            </select>
                            <select class="hap-top-interval" data-topic="${esc(t.key)}" style="width:92px; display:${mode === "interval" ? "inline-block" : "none"};">
                                ${buildIntervalSelectOptions(ts.interval_sec)}
                            </select>
                            <input type="time" class="hap-top-time" data-topic="${esc(t.key)}" value="${esc(ts.daily_time || "08:00")}" style="width:94px; display:${mode === "daily_time" ? "inline-block" : "none"};">
                        </div>
                    </td>
                    <td style="font-weight:700; white-space:nowrap;">${valStr}</td>
                    <td style="font-size:0.79rem; white-space:nowrap; color:var(--muted);">${esc(t.last_sent_at || "Még nem küldve")}</td>
                    <td style="font-size:0.79rem; white-space:nowrap;">${esc(t.next_due_at || "—")}</td>
                    <td>
                        <button type="button" class="btn btn-secondary hap-send-one-btn" data-topic="${esc(t.key)}" style="padding:4px 9px; font-size:0.77rem; white-space:nowrap;">▶ Küldés</button>
                    </td>
                </tr>
            `;
        }).join("");

        tbody.querySelectorAll(".hap-entity-chip").forEach((chip) => {
            chip.addEventListener("click", () => {
                const txt = chip.dataset.copy || chip.textContent;
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    navigator.clipboard.writeText(txt).then(() => notify(`📋 Vágólapra másolva: ${txt}`));
                } else {
                    notify(txt);
                }
            });
        });

        tbody.querySelectorAll(".hap-top-mode").forEach((sel) => {
            sel.addEventListener("change", () => {
                const k = sel.dataset.topic;
                const mode = sel.value;
                const intEl = tbody.querySelector(`.hap-top-interval[data-topic="${k}"]`);
                const timeEl = tbody.querySelector(`.hap-top-time[data-topic="${k}"]`);
                if (intEl) intEl.style.display = mode === "interval" ? "inline-block" : "none";
                if (timeEl) timeEl.style.display = mode === "daily_time" ? "inline-block" : "none";
                if (currentConfig && currentConfig.topic_schedules) {
                    currentConfig.topic_schedules[k] = {
                        mode,
                        interval_sec: intEl ? Number(intEl.value) : 300,
                        daily_time: timeEl ? timeEl.value : "08:00",
                    };
                }
            });
        });

        tbody.querySelectorAll(".hap-top-interval, .hap-top-time").forEach((inp) => {
            inp.addEventListener("change", () => {
                const k = inp.dataset.topic;
                const sel = tbody.querySelector(`.hap-top-mode[data-topic="${k}"]`);
                const intEl = tbody.querySelector(`.hap-top-interval[data-topic="${k}"]`);
                const timeEl = tbody.querySelector(`.hap-top-time[data-topic="${k}"]`);
                if (currentConfig && currentConfig.topic_schedules && sel) {
                    currentConfig.topic_schedules[k] = {
                        mode: sel.value,
                        interval_sec: intEl ? Number(intEl.value) : 300,
                        daily_time: timeEl ? timeEl.value : "08:00",
                    };
                }
            });
        });

        tbody.querySelectorAll(".hap-send-one-btn").forEach((btn) => {
            btn.addEventListener("click", () => publishNow(btn.dataset.topic));
        });
    }

    function populateForm(cfg) {
        if (!cfg) return;
        const setVal = (id, v) => {
            const el = document.getElementById(id);
            if (el) el.value = v ?? "";
        };
        const setChk = (id, v) => {
            const el = document.getElementById(id);
            if (el) el.checked = Boolean(v);
        };

        setChk("hap-enabled", cfg.enabled);
        setChk("hap-publish-on-enable", cfg.publish_on_enable);
        setVal("hap-broker-host", cfg.broker_host || "");
        setVal("hap-broker-port", cfg.broker_port || 1883);
        setVal("hap-username", cfg.username || "");
        setVal("hap-discovery-prefix", cfg.discovery_prefix || "homeassistant");
        setVal("hap-entity-prefix", cfg.entity_prefix || "energetics_monitor");
        setChk("hap-use-tls", cfg.use_tls);
        setChk("hap-clear-password", false);

        const pwdEl = document.getElementById("hap-password");
        if (pwdEl) {
            pwdEl.value = "";
            pwdEl.placeholder = cfg.has_password
                ? "Jelszó titkosítva mentve — csak cseréhez írj be újat"
                : "Bróker jelszó (ha szükséges)";
        }
    }

    function collectFormPayload() {
        const groupSchedules = {};
        document.querySelectorAll(".hap-group-card").forEach((card) => {
            const g = card.dataset.groupKey;
            const modeEl = card.querySelector(".hap-grp-mode");
            const intEl = card.querySelector(".hap-grp-interval");
            const timeEl = card.querySelector(".hap-grp-time");
            groupSchedules[g] = {
                mode: modeEl ? modeEl.value : "interval",
                interval_sec: intEl ? Number(intEl.value) : 300,
                daily_time: timeEl ? timeEl.value : "08:00",
            };
        });

        const topicSchedules = Object.assign({}, (currentConfig && currentConfig.topic_schedules) || {});
        document.querySelectorAll("#hap-topics-tbody tr[data-topic-key]").forEach((tr) => {
            const k = tr.dataset.topicKey;
            const modeEl = tr.querySelector(".hap-top-mode");
            const intEl = tr.querySelector(".hap-top-interval");
            const timeEl = tr.querySelector(".hap-top-time");
            topicSchedules[k] = {
                mode: modeEl ? modeEl.value : "inherit",
                interval_sec: intEl ? Number(intEl.value) : 300,
                daily_time: timeEl ? timeEl.value : "08:00",
            };
        });

        const pwdVal = (document.getElementById("hap-password")?.value || "");
        const clearPwd = Boolean(document.getElementById("hap-clear-password")?.checked);

        const payload = {
            enabled: Boolean(document.getElementById("hap-enabled")?.checked),
            publish_on_enable: Boolean(document.getElementById("hap-publish-on-enable")?.checked),
            broker_host: (document.getElementById("hap-broker-host")?.value || "").trim(),
            broker_port: Number(document.getElementById("hap-broker-port")?.value || 1883),
            username: (document.getElementById("hap-username")?.value || "").trim(),
            use_tls: Boolean(document.getElementById("hap-use-tls")?.checked),
            discovery_prefix: (document.getElementById("hap-discovery-prefix")?.value || "homeassistant").trim(),
            entity_prefix: (document.getElementById("hap-entity-prefix")?.value || "energetics_monitor").trim(),
            clear_password: clearPwd,
            group_schedules: groupSchedules,
            topic_schedules: topicSchedules,
        };
        if (pwdVal !== "") {
            payload.password = pwdVal;
        }
        return payload;
    }

    async function loadAll(showToastMsg = false) {
        try {
            const [cfgRes, stRes] = await Promise.all([
                fetch(`/api/mqtt-publish/config?_t=${Date.now()}`, { cache: "no-store", credentials: "same-origin" }),
                fetch(`/api/mqtt-publish/status?_t=${Date.now()}`, { cache: "no-store", credentials: "same-origin" }),
            ]);
            if (cfgRes.ok) {
                const cfgData = await cfgRes.json();
                currentConfig = cfgData.config || {};
                currentGroupsMeta = cfgData.groups || {};
                populateForm(currentConfig);
                renderGroupCards();
            }
            if (stRes.ok) {
                currentStatus = await stRes.json();
                renderStatusBadges();
                renderTopicsTable();
            }
            if (showToastMsg) notify("🔄 MQTT publikálás állapota frissítve.");
        } catch (err) {
            notify(`❌ Betöltési hiba: ${err.message || err}`);
        }
    }

    async function refreshStatusOnly() {
        try {
            const res = await fetch(`/api/mqtt-publish/status?_t=${Date.now()}`, { cache: "no-store", credentials: "same-origin" });
            if (!res.ok) return;
            currentStatus = await res.json();
            renderStatusBadges();
            renderTopicsTable();
        } catch (_) {}
    }

    async function saveConfig() {
        const payload = collectFormPayload();
        try {
            const res = await fetch("/api/mqtt-publish/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify(payload),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                notify(`❌ ${data.detail || "Mentési hiba"}`);
                return;
            }
            notify("✅ HA MQTT publikálási beállítások elmentve!");
            await loadAll(false);
        } catch (err) {
            notify(`❌ Hálózati hiba: ${err.message || err}`);
        }
    }

    async function testConnection() {
        const resEl = document.getElementById("hap-test-result");
        if (resEl) {
            resEl.style.display = "block";
            resEl.style.color = "var(--muted)";
            resEl.textContent = "⏳ Kapcsolódás tesztelése az MQTT brókerhez...";
        }
        const payload = collectFormPayload();
        try {
            const res = await fetch("/api/mqtt-publish/test", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify(payload),
            });
            const data = await res.json().catch(() => ({}));
            const ok = Boolean(res.ok && data.ok);
            const msg = data.message || data.detail || (ok ? "Sikeres kapcsolat!" : "Sikertelen csatlakozás.");
            if (resEl) {
                resEl.style.color = ok ? "#10b981" : "#ef4444";
                resEl.textContent = `${ok ? "✅" : "❌"} ${msg}`;
            }
            notify(`${ok ? "✅" : "❌"} ${msg}`);
        } catch (err) {
            if (resEl) {
                resEl.style.color = "#ef4444";
                resEl.textContent = `❌ Hiba: ${err.message || err}`;
            }
        }
    }

    async function publishNow(topicKey) {
        try {
            const res = await fetch("/api/mqtt-publish/publish-now", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify(topicKey ? { topic_key: topicKey } : {}),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                notify(`❌ ${data.detail || "Küldési hiba"}`);
                return;
            }
            notify(`🚀 ${data.message || "Sikeresen kiküldve!"}`);
            await refreshStatusOnly();
        } catch (err) {
            notify(`❌ Küldési hiba: ${err.message || err}`);
        }
    }

    async function clearDiscovery() {
        if (!window.confirm("Biztosan törlöd az összes Energetics Monitor MQTT Discovery entitást a Home Assistantból? (Az adatok megmaradnak, újraküldéskor visszajönnek.)")) {
            return;
        }
        try {
            const res = await fetch("/api/mqtt-publish/clear-discovery", {
                method: "POST",
                credentials: "same-origin",
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                notify(`❌ ${data.detail || "Discovery törlési hiba"}`);
                return;
            }
            notify(`🧹 ${data.message || "Discovery törölve."}`);
            await refreshStatusOnly();
        } catch (err) {
            notify(`❌ Hiba: ${err.message || err}`);
        }
    }

    async function refreshActiveDotOnly() {
        try {
            const res = await fetch(`/api/mqtt-publish/status?_t=${Date.now()}`, { cache: "no-store", credentials: "same-origin" });
            if (!res.ok) return;
            const st = await res.json();
            const dot = document.getElementById("hap-nav-active-dot");
            if (dot) dot.style.display = st && st.enabled ? "inline-block" : "none";
        } catch (_) {}
    }

    function init() {
        if (initialized) return;
        ensureStyles();
        wrapExternalNavigators();

        const tryMount = () => {
            if (ensureSidebarButton()) {
                initialized = true;
                setTimeout(refreshActiveDotOnly, 700);
                return true;
            }
            return false;
        };

        if (!tryMount()) {
            const obs = new MutationObserver(() => {
                if (tryMount()) obs.disconnect();
            });
            obs.observe(document.body, { childList: true, subtree: true });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        setTimeout(init, 50);
    }

    return {
        showHaPublishView,
        hideHaPublishView,
        loadAll,
    };
})();
