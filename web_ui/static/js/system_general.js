window.SystemGeneralModule = (() => {
    const SKIN_STORAGE_KEY = "ea_ui_skin";
    const LIVE_STORAGE_KEY = "ea_live_refresh_enabled";

    const SKINS = [
        {
            key: "ha",
            name: "Home Assistant style",
            subtitle: "Lovelace Dark • Ciánkék (#03a9f4)",
            previewBg: "#111111",
            previewCard: "#1c1c1c",
            previewAccent: "#03a9f4",
            previewBorder: "rgba(255,255,255,0.14)",
            previewText: "#e1e1e1",
            previewRadius: "8px",
        },
        {
            key: "dark",
            name: "Dark",
            subtitle: "Éjfél Sötét • Kobaltkék (#3b82f6)",
            previewBg: "#090d16",
            previewCard: "#111827",
            previewAccent: "#3b82f6",
            previewBorder: "rgba(148,163,184,0.22)",
            previewText: "#e2e8f0",
            previewRadius: "7px",
        },
        {
            key: "light",
            name: "Light",
            subtitle: "Nappali Világos • Égkék (#0284c7)",
            previewBg: "#f1f5f9",
            previewCard: "#ffffff",
            previewAccent: "#0284c7",
            previewBorder: "rgba(15,23,42,0.14)",
            previewText: "#0f172a",
            previewRadius: "8px",
        },
        {
            key: "sharp",
            name: "Szögletes",
            subtitle: "Industrial Sharp • 0 px sarok • Borostyán",
            previewBg: "#121417",
            previewCard: "#191c21",
            previewAccent: "#f59e0b",
            previewBorder: "rgba(255,255,255,0.28)",
            previewText: "#e5e7eb",
            previewRadius: "0px",
        },
        {
            key: "hightech",
            name: "High-Tech",
            subtitle: "Sci-Fi HUD • Neon Cián • Telemetria rács",
            previewBg: "#030712",
            previewCard: "#081222",
            previewAccent: "#00d8ff",
            previewBorder: "rgba(0,240,255,0.48)",
            previewText: "#d8f3ff",
            previewRadius: "3px",
        },
    ];

    let initialized = false;
    let generalBtnEl = null;
    let generalPanelEl = null;
    let updateBtnEl = null;
    let updatePanelEl = null;
    let otherTabButtons = [];
    let otherTabPanels = [];
    let usesSubTabClass = false;

    let lastUpdateInfo = null;
    let updateStatusTimer = null;
    let reconnectTimer = null;

    let securityState = {
        auth_enabled: true,
        authenticated: false,
        is_default_password: true,
        username: "admin",
        terminal_enabled: false,
        terminal_db_enabled: false,
        terminal_env_override: false,
        updated_at: "",
    };
    let pendingSecurityModal = null;

    let meterConfigState = {
        loaded: false,
        settings: null,
        meters_status: [],
        available_ha_entities: [],
        due_count: 0,
    };

    const METER_ROWS_SPEC = [
        { key: "gas", icon: "🔥", label: "Földgáz", unit: "m³", kind: "volume", role: "gas_meter" },
        { key: "elec", icon: "⚡", label: "Villany (bejövő)", unit: "kWh", kind: "energy", role: "elec_meter" },
        { key: "elec_export", icon: "☀️", label: "Villany (kimenő / PV)", unit: "kWh", kind: "energy", role: "elec_export_meter" },
        { key: "water", icon: "💧", label: "Víz", unit: "m³", kind: "volume", role: "water_meter" },
        { key: "sewage", icon: "🚰", label: "Szennyvíz", unit: "m³", kind: "volume", role: "sewage_meter" },
    ];

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function getSavedSkin() {
        try {
            const val = localStorage.getItem(SKIN_STORAGE_KEY);
            if (val && SKINS.some((s) => s.key === val)) return val;
        } catch (_) {}
        return "ha";
    }

    function isLiveRefreshEnabled() {
        try {
            const val = localStorage.getItem(LIVE_STORAGE_KEY);
            if (val === "0" || val === "false") return false;
        } catch (_) {}
        return true;
    }

    function applySkin(skinKey, silent = false) {
        const chosen = SKINS.some((s) => s.key === skinKey) ? skinKey : "ha";
        document.documentElement.setAttribute("data-skin", chosen);
        try {
            localStorage.setItem(SKIN_STORAGE_KEY, chosen);
        } catch (_) {}

        renderSkinCards();

        if (!silent && typeof showToast === "function") {
            const spec = SKINS.find((s) => s.key === chosen);
            showToast(`🎨 Megjelenés váltva: ${spec ? spec.name : chosen}`);
        }
    }

    function hookDashboardPolling() {
        if (!window.DashboardShell || window.DashboardShell._liveHooked) return;
        window.DashboardShell._liveHooked = true;

        const origStartPolling = window.DashboardShell.startPolling;
        if (typeof origStartPolling === "function") {
            window.DashboardShell.startPolling = function (...args) {
                if (!isLiveRefreshEnabled()) {
                    if (typeof window.DashboardShell.stopPolling === "function") {
                        window.DashboardShell.stopPolling();
                    }
                    return;
                }
                return origStartPolling.apply(this, args);
            };
        }
    }

    function setLiveRefresh(enabled, silent = false) {
        const active = Boolean(enabled);
        try {
            localStorage.setItem(LIVE_STORAGE_KEY, active ? "1" : "0");
        } catch (_) {}

        hookDashboardPolling();

        if (window.DashboardShell) {
            if (active) {
                const dashView = document.getElementById("view-dashboard");
                if (dashView && dashView.style.display !== "none") {
                    if (typeof window.DashboardShell.startPolling === "function") {
                        window.DashboardShell.startPolling();
                    }
                    if (typeof window.DashboardShell.refreshCurrentTab === "function") {
                        window.DashboardShell.refreshCurrentTab();
                    }
                }
            } else if (typeof window.DashboardShell.stopPolling === "function") {
                window.DashboardShell.stopPolling();
            }
        }

        updateLiveUiState();

        if (!silent && typeof showToast === "function") {
            showToast(
                active
                    ? "🟢 Élő automatikus frissítés bekapcsolva (10 mp)"
                    : "⏸️ Élő automatikus frissítés kikapcsolva"
            );
        }
    }

    function updateLiveUiState() {
        const enabled = isLiveRefreshEnabled();
        const chk = document.getElementById("sys-gen-live-checkbox");
        const track = document.getElementById("sys-gen-live-track");
        const thumb = document.getElementById("sys-gen-live-thumb");
        const badge = document.getElementById("sys-gen-live-badge");

        if (chk) chk.checked = enabled;
        if (track) {
            track.style.background = enabled ? "var(--ha-primary, #03a9f4)" : "rgba(148,163,184,0.28)";
        }
        if (thumb) {
            thumb.style.transform = enabled ? "translateX(22px)" : "translateX(0px)";
        }
        if (badge) {
            badge.textContent = enabled
                ? "🟢 Aktív • Automatikus frissítés 10 másodpercenként"
                : "⏸️ Kikapcsolva • Csak kézi frissítés (fejléc gomb)";
            badge.className = enabled ? "badge badge-central" : "badge";
        }
    }

    function renderSkinCards() {
        const grid = document.getElementById("sys-gen-skins-grid");
        if (!grid) return;
        const current = getSavedSkin();

        grid.innerHTML = SKINS.map((s) => {
            const isSel = s.key === current;
            const borderStyle = isSel
                ? "2px solid var(--ha-primary, #03a9f4)"
                : "1px solid var(--ha-border, rgba(255,255,255,0.12))";
            const htGlow = s.key === "hightech" ? "box-shadow: 0 0 12px rgba(0,216,255,0.28);" : "";

            return `
                <div
                    role="button"
                    tabindex="0"
                    onclick="SystemGeneralModule.applySkin('${s.key}')"
                    onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();SystemGeneralModule.applySkin('${s.key}');}"
                    style="cursor:pointer; background:var(--ha-bg-subpanel); border:${borderStyle}; border-radius:var(--ha-radius-card); padding:12px; transition:transform 0.12s ease, border-color 0.15s ease; ${htGlow}"
                >
                    <div style="background:${s.previewBg}; border:1px solid ${s.previewBorder}; border-radius:${s.previewRadius}; padding:8px; margin-bottom:10px;">
                        <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:6px;">
                            <span style="display:inline-block; width:34px; height:6px; background:${s.previewAccent}; border-radius:${s.previewRadius};"></span>
                            <span style="display:inline-block; width:14px; height:6px; background:${s.previewText}; opacity:0.45; border-radius:${s.previewRadius};"></span>
                        </div>
                        <div style="background:${s.previewCard}; border:1px solid ${s.previewBorder}; border-radius:${s.previewRadius}; padding:7px;">
                            <div style="width:65%; height:6px; background:${s.previewText}; opacity:0.85; border-radius:${s.previewRadius}; margin-bottom:5px;"></div>
                            <div style="width:42%; height:5px; background:${s.previewAccent}; border-radius:${s.previewRadius};"></div>
                        </div>
                    </div>

                    <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:3px;">
                        <strong style="font-size:0.92rem; color:var(--ha-text-strong);">${s.name}</strong>
                        ${isSel ? `<span class="badge badge-central" style="font-size:0.7rem; padding:2px 8px;">Aktív</span>` : ""}
                    </div>
                    <div style="font-size:0.76rem; color:var(--ha-text-muted);">${s.subtitle}</div>
                </div>
            `;
        }).join("");
    }

    function buildGeneralPanelHtml() {
        return `
            <div class="card" id="sys-gen-security-card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:14px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;">🔐 Biztonság, Jelszóvédelem & Terminál Hozzáférés</h2>
                        <p style="margin:4px 0 0 0; font-size:0.84rem; color:var(--ha-text-muted, var(--muted));">
                            Belépési jelszó kezelése, a jelszavas védelem és a beépített terminál biztonságos ki-/bekapcsolása.
                        </p>
                    </div>
                    <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                        <span id="sys-sec-status-badge" class="badge" style="padding:5px 11px;">⏳ Ellenőrzés...</span>
                        <button type="button" id="sys-sec-logout-btn" class="btn btn-secondary" style="display:none; padding:6px 12px; font-size:0.82rem;" onclick="SystemGeneralModule.logoutSession()">
                            🔒 Kijelentkezés
                        </button>
                    </div>
                </div>

                <div id="sys-sec-default-alert" style="display:none; margin-bottom:14px; padding:12px 14px; border-radius:8px; background:rgba(245,158,11,0.14); border:1px solid rgba(245,158,11,0.48); color:#fbbf24; font-size:0.85rem; line-height:1.5;">
                    ⚠️ <strong>Alapértelmezett jelszó (<code>admin</code> / <code>admin1234</code>) van használatban!</strong><br>
                    Kérjük, változtasd meg a jelszót legalább 8 karakteres egyedi jelszóra. Amíg az alapjelszó aktív, a jelszavas beléptetés <strong>nem kapcsolható ki</strong> és a beépített terminál <strong>nem engedélyezhető</strong>.
                </div>

                <!-- 1. Jelszócsere űrlap -->
                <div class="sub-form-panel" style="margin-top:0; margin-bottom:14px;">
                    <div style="font-size:0.88rem; font-weight:700; color:var(--accent); margin-bottom:10px;">
                        🔑 Jelszó és felhasználónév megváltoztatása
                    </div>
                    <form id="sys-sec-pw-form" onsubmit="SystemGeneralModule.submitPasswordChange(event)" autocomplete="off">
                        <div class="grid-4" style="gap:10px;">
                            <div class="field">
                                <label for="sys-sec-username">Felhasználónév</label>
                                <input type="text" id="sys-sec-username" autocomplete="username" placeholder="admin" minlength="3" maxlength="40" required>
                            </div>
                            <div class="field">
                                <label for="sys-sec-cur-pw">Jelenlegi jelszó</label>
                                <input type="password" id="sys-sec-cur-pw" autocomplete="current-password" placeholder="Jelenlegi jelszó" required>
                            </div>
                            <div class="field">
                                <label for="sys-sec-new-pw">Új jelszó (min. 8 karakter)</label>
                                <input type="password" id="sys-sec-new-pw" autocomplete="new-password" placeholder="Új egyedi jelszó" minlength="8" required>
                            </div>
                            <div class="field">
                                <label for="sys-sec-confirm-pw">Új jelszó megerősítése</label>
                                <input type="password" id="sys-sec-confirm-pw" autocomplete="new-password" placeholder="Új jelszó újra" minlength="8" required>
                            </div>
                        </div>
                        <div id="sys-sec-pw-msg" style="display:none; margin-top:10px; padding:8px 11px; border-radius:6px; font-size:0.82rem; font-weight:600;"></div>
                        <div style="margin-top:12px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                            <span style="font-size:0.76rem; color:var(--muted);">
                                A jelszó sózott <code>PBKDF2-SHA256</code> lenyomatként tárolódik; csere után a többi böngésző munkamenete érvénytelenné válik.
                            </span>
                            <button type="submit" id="sys-sec-pw-btn" class="btn">🔑 Jelszó megváltoztatása</button>
                        </div>
                    </form>
                </div>

                <!-- 2. Biztonsági kapcsolók -->
                <div class="grid-2" style="gap:12px;">
                    <div style="background:var(--ha-bg-subpanel, #151b23); border:1px solid var(--border); border-radius:8px; padding:14px;">
                        <div style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
                            <div>
                                <div style="font-weight:700; font-size:0.92rem;">🛡️ Jelszavas beléptetés</div>
                                <div style="font-size:0.78rem; color:var(--muted); margin-top:3px;">
                                    Védi a webes felületet és az összes API végpontot.
                                </div>
                            </div>
                            <label id="sys-sec-auth-switch-wrap" style="display:inline-flex; align-items:center; cursor:pointer; user-select:none;">
                                <input type="checkbox" id="sys-sec-auth-checkbox" style="display:none;" onchange="SystemGeneralModule.onAuthToggleRequested(this.checked)">
                                <span id="sys-sec-auth-track" style="position:relative; display:inline-block; width:48px; height:26px; border-radius:999px; background:var(--ha-primary, #0ea5e9); transition:background 0.2s ease;">
                                    <span id="sys-sec-auth-thumb" style="position:absolute; top:3px; left:3px; width:20px; height:20px; border-radius:50%; background:#ffffff; transition:transform 0.2s ease; box-shadow:0 1px 3px rgba(0,0,0,0.4);"></span>
                                </span>
                            </label>
                        </div>
                        <div style="margin-top:10px; padding-top:8px; border-top:1px solid var(--border); display:flex; flex-direction:column; gap:5px;">
                            <div><span id="sys-sec-auth-badge" class="badge badge-central" style="padding:4px 9px;">🟢 Aktív</span></div>
                            <div id="sys-sec-auth-lock-note" style="font-size:0.75rem; color:var(--muted);"></div>
                        </div>
                    </div>

                    <div style="background:var(--ha-bg-subpanel, #151b23); border:1px solid var(--border); border-radius:8px; padding:14px;">
                        <div style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
                            <div>
                                <div style="font-weight:700; font-size:0.92rem;">💻 Beépített terminálparancsok</div>
                                <div style="font-size:0.78rem; color:var(--muted); margin-top:3px;">
                                    Rendszerparancsok futtatása a Terminál fülről (magas kockázat).
                                </div>
                            </div>
                            <label id="sys-sec-term-switch-wrap" style="display:inline-flex; align-items:center; cursor:pointer; user-select:none;">
                                <input type="checkbox" id="sys-sec-term-checkbox" style="display:none;" onchange="SystemGeneralModule.onTerminalToggleRequested(this.checked)">
                                <span id="sys-sec-term-track" style="position:relative; display:inline-block; width:48px; height:26px; border-radius:999px; background:rgba(148,163,184,0.28); transition:background 0.2s ease;">
                                    <span id="sys-sec-term-thumb" style="position:absolute; top:3px; left:3px; width:20px; height:20px; border-radius:50%; background:#ffffff; transition:transform 0.2s ease; box-shadow:0 1px 3px rgba(0,0,0,0.4);"></span>
                                </span>
                            </label>
                        </div>
                        <div style="margin-top:10px; padding-top:8px; border-top:1px solid var(--border); display:flex; flex-direction:column; gap:5px;">
                            <div><span id="sys-sec-term-badge" class="badge" style="padding:4px 9px;">🔒 Letiltva</span></div>
                            <div id="sys-sec-term-lock-note" style="font-size:0.75rem; color:var(--muted);"></div>
                        </div>
                    </div>
                </div>
            </div>

            <div class="card" id="sys-gen-meters-card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:12px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;">📅 Közmű mérőórák, HA Entitások & Havi Diktálás</h2>
                        <p style="margin:4px 0 0 0; font-size:0.84rem; color:var(--ha-text-muted, var(--muted));">
                            Állítsd be közművenként a mérőentitást és a havi rögzítési / diktálási napot. Entitás esetén a rendszer automatikusan rögzíti a havi állást; entitás nélkül az oldalsávos buborék figyelmeztet a kézi diktálásra.
                        </p>
                    </div>
                    <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                        <span id="sys-meters-summary-badge" class="badge" style="padding:5px 10px;">⏳ Betöltés...</span>
                        <button type="button" class="btn btn-secondary" style="padding:6px 11px; font-size:0.8rem;" onclick="SystemGeneralModule.refreshMeterConfig(true)">
                            🔄 Frissítés
                        </button>
                        <button type="button" class="btn btn-secondary" style="padding:6px 11px; font-size:0.8rem;" onclick="window.EnergyCostsViewModule && window.EnergyCostsViewModule.showEnergyCostsView()">
                            🧾 Energiaköltségek
                        </button>
                    </div>
                </div>

                <div style="overflow-x:auto;">
                    <table style="width:100%; border-collapse:collapse; font-size:0.83rem;">
                        <thead>
                            <tr style="border-bottom:1px solid var(--border); text-align:left; color:var(--muted);">
                                <th style="padding:7px 6px; white-space:nowrap;">Közmű / Aktív</th>
                                <th style="padding:7px 6px; min-width:165px;">Mérési / Forrásmód</th>
                                <th style="padding:7px 6px; min-width:225px;">Home Assistant mérőentitás</th>
                                <th style="padding:7px 6px; white-space:nowrap;">Havi nap (1–28)</th>
                                <th style="padding:7px 6px; min-width:155px;">Állapot / Utolsó állás</th>
                            </tr>
                        </thead>
                        <tbody id="sys-meters-tbody">
                            <tr><td colspan="5" style="padding:12px; color:var(--muted);">Közmű beállítások betöltése...</td></tr>
                        </tbody>
                    </table>
                </div>

                <div id="sys-meters-msg" style="display:none; margin-top:10px; padding:8px 11px; border-radius:6px; font-size:0.82rem; font-weight:600;"></div>

                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-top:14px; padding-top:10px; border-top:1px solid var(--border);">
                    <div style="font-size:0.77rem; color:var(--muted); max-width:680px;">
                        💡 <strong>Tipp:</strong> <strong>Hibrid</strong> módban akkor is rögzíthetsz korábbi hónapokra kézi óraállásokat (pl. visszamenőleg augusztusig), ha már HA entitással mérsz. Saját kút esetén kapcsold ki a <strong>Víz</strong> közműt, a <strong>Szennyvíz</strong>nél pedig válaszd a <strong>Külön szennyvízmérő</strong> módot!
                    </div>
                    <button type="button" id="sys-meters-save-btn" class="btn" onclick="SystemGeneralModule.saveMeterConfig()">
                        💾 Mérő- és diktálási beállítások mentése
                    </button>
                </div>
            </div>

            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-bottom:10px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;">🔄 Élő Adatfrissítés (Live Telemetry)</h2>
                        <p style="margin:4px 0 0 0; font-size:0.84rem; color:var(--ha-text-muted);">
                            A Dashboard fülek automatikus, 10 másodperces háttérfrissítésének vezérlése.
                        </p>
                    </div>
                    <label style="display:inline-flex; align-items:center; gap:12px; cursor:pointer; user-select:none;">
                        <input type="checkbox" id="sys-gen-live-checkbox" style="display:none;" onchange="SystemGeneralModule.setLiveRefresh(this.checked)">
                        <span id="sys-gen-live-track" style="position:relative; display:inline-block; width:48px; height:26px; border-radius:999px; background:var(--ha-primary); transition:background 0.2s ease;">
                            <span id="sys-gen-live-thumb" style="position:absolute; top:3px; left:3px; width:20px; height:20px; border-radius:50%; background:#ffffff; transition:transform 0.2s ease; box-shadow:0 1px 3px rgba(0,0,0,0.4);"></span>
                        </span>
                        <span style="font-weight:600; font-size:0.9rem;">Live frissítés</span>
                    </label>
                </div>
                <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; padding-top:8px; border-top:1px solid var(--ha-border);">
                    <span id="sys-gen-live-badge" class="badge badge-central" style="padding:5px 10px;"></span>
                    <span style="font-size:0.78rem; color:var(--ha-text-muted);">
                        Tipp: Kikapcsolt állapotban a felső sávban található <strong>Frissítés</strong> gombbal bármikor lekérhető az aktuális állapot.
                    </span>
                </div>
            </div>

            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;">🎨 Felület Megjelenése (Skin választás)</h2>
                        <p style="margin:4px 0 0 0; font-size:0.84rem; color:var(--ha-text-muted);">
                            Válaszd ki az Energetics monitor vizuális stílusát — a módosítás azonnal életbe lép és mentésre kerül.
                        </p>
                    </div>
                </div>
                <div id="sys-gen-skins-grid" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap:14px;"></div>
            </div>
        `;
    }


    function ensureSecurityModalDom() {
        if (document.getElementById("sys-sec-modal")) return;
        const modal = document.createElement("div");
        modal.id = "sys-sec-modal";
        modal.setAttribute("role", "dialog");
        modal.setAttribute("aria-modal", "true");
        modal.style.cssText =
            "position:fixed; inset:0; z-index:10100; display:none; align-items:center; justify-content:center; padding:18px; background:rgba(9,13,22,0.74); backdrop-filter:blur(6px); -webkit-backdrop-filter:blur(6px);";

        modal.innerHTML = `
            <div id="sys-sec-modal-box" style="width:100%; max-width:460px; background:var(--card, #1c232d); border:1px solid var(--border, #2d3748); border-radius:12px; padding:22px; box-shadow:0 22px 55px rgba(0,0,0,0.6); color:var(--text, #e2e8f0);">
                <h3 id="sys-sec-modal-title" style="margin:0 0 10px 0; font-size:1.08rem;">⚠️ Biztonsági megerősítés</h3>
                <div id="sys-sec-modal-warning" style="padding:11px 13px; border-radius:8px; font-size:0.83rem; line-height:1.5; margin-bottom:14px;"></div>

                <label id="sys-sec-modal-risk-wrap" style="display:flex; align-items:flex-start; gap:9px; font-size:0.83rem; cursor:pointer; color:var(--text); margin-bottom:14px; user-select:none;">
                    <input type="checkbox" id="sys-sec-modal-risk-chk" style="margin-top:3px; width:auto;">
                    <span id="sys-sec-modal-risk-label">Megértettem és vállalom a fenti biztonsági kockázatot.</span>
                </label>

                <div class="field" style="margin-bottom:12px;">
                    <label for="sys-sec-modal-pw">Aktuális jelszó megadása (kötelező)</label>
                    <input type="password" id="sys-sec-modal-pw" autocomplete="current-password" placeholder="Add meg az aktuális jelszavad..." onkeydown="if(event.key==='Enter'){event.preventDefault();SystemGeneralModule.confirmSecurityModal();}">
                </div>

                <div id="sys-sec-modal-err" style="display:none; margin-bottom:12px; padding:8px 10px; border-radius:6px; background:rgba(239,68,68,0.14); border:1px solid rgba(239,68,68,0.45); color:#f87171; font-size:0.81rem; font-weight:600;"></div>

                <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:6px;">
                    <button type="button" class="btn btn-secondary" onclick="SystemGeneralModule.closeSecurityModal()">Mégse</button>
                    <button type="button" id="sys-sec-modal-confirm-btn" class="btn" onclick="SystemGeneralModule.confirmSecurityModal()">Megerősítés</button>
                </div>
            </div>
        `;

        modal.addEventListener("click", (ev) => {
            if (ev.target === modal) {
                closeSecurityModal();
            }
        });
        document.addEventListener("keydown", (ev) => {
            if (ev.key === "Escape" && pendingSecurityModal) {
                closeSecurityModal();
            }
        });

        document.body.appendChild(modal);
    }

    function updateSecurityUiState(statusData) {
        if (statusData && typeof statusData === "object") {
            securityState = Object.assign({}, securityState, statusData);
        }

        const isDefault = Boolean(securityState.is_default_password);
        const authEn = Boolean(securityState.auth_enabled);
        const termEn = Boolean(securityState.terminal_enabled);
        const termDbEn = Boolean(securityState.terminal_db_enabled);
        const termEnv = Boolean(securityState.terminal_env_override);
        const authed = Boolean(securityState.authenticated);

        const badge = document.getElementById("sys-sec-status-badge");
        const logoutBtn = document.getElementById("sys-sec-logout-btn");
        const defAlert = document.getElementById("sys-sec-default-alert");
        const userInp = document.getElementById("sys-sec-username");

        if (badge) {
            if (isDefault) {
                badge.className = "badge badge-win";
                badge.style.background = "";
                badge.style.color = "";
                badge.textContent = "⚠️ Alapértelmezett jelszó aktív";
            } else if (authEn) {
                badge.className = "badge badge-central";
                badge.style.background = "";
                badge.style.color = "";
                badge.textContent = `🔒 Védett (${securityState.username || "admin"})`;
            } else {
                badge.className = "badge";
                badge.style.background = "rgba(239,68,68,0.18)";
                badge.style.color = "#f87171";
                badge.textContent = "⚠️ Jelszóvédelem kikapcsolva";
            }
        }

        if (logoutBtn) {
            logoutBtn.style.display = (authEn && authed) ? "inline-flex" : "none";
        }
        if (defAlert) {
            defAlert.style.display = isDefault ? "block" : "none";
        }
        if (userInp && !userInp.matches(":focus") && securityState.username) {
            userInp.value = securityState.username;
        }

        // Jelszavas beléptetés kapcsoló
        const authChk = document.getElementById("sys-sec-auth-checkbox");
        const authWrap = document.getElementById("sys-sec-auth-switch-wrap");
        const authTrack = document.getElementById("sys-sec-auth-track");
        const authThumb = document.getElementById("sys-sec-auth-thumb");
        const authBadge = document.getElementById("sys-sec-auth-badge");
        const authNote = document.getElementById("sys-sec-auth-lock-note");

        if (authChk) {
            authChk.checked = authEn;
            authChk.disabled = isDefault;
        }
        if (authWrap) {
            authWrap.style.opacity = isDefault ? "0.45" : "1";
            authWrap.style.cursor = isDefault ? "not-allowed" : "pointer";
            authWrap.title = isDefault ? "Előbb változtasd meg az alapértelmezett jelszót!" : "";
        }
        if (authTrack) {
            authTrack.style.background = authEn ? "var(--ha-primary, #0ea5e9)" : "rgba(148,163,184,0.28)";
        }
        if (authThumb) {
            authThumb.style.transform = authEn ? "translateX(22px)" : "translateX(0px)";
        }
        if (authBadge) {
            if (authEn) {
                authBadge.className = "badge badge-central";
                authBadge.style.background = "";
                authBadge.style.color = "";
                authBadge.textContent = "🟢 Jelszavas beléptetés aktív";
            } else {
                authBadge.className = "badge";
                authBadge.style.background = "rgba(239,68,68,0.18)";
                authBadge.style.color = "#f87171";
                authBadge.textContent = "⚠️ Kikapcsolva (nyitott hozzáférés)";
            }
        }
        if (authNote) {
            authNote.textContent = isDefault
                ? "🔒 Zárolva: alapértelmezett jelszóval (admin1234) nem kapcsolható ki."
                : (authEn
                    ? "Kikapcsolásához az aktuális jelszó és biztonsági jóváhagyás szükséges."
                    : "Bármikor visszakapcsolható az aktuális jelszó megadásával.");
        }

        // Terminál kapcsoló
        const termChk = document.getElementById("sys-sec-term-checkbox");
        const termWrap = document.getElementById("sys-sec-term-switch-wrap");
        const termTrack = document.getElementById("sys-sec-term-track");
        const termThumb = document.getElementById("sys-sec-term-thumb");
        const termBadge = document.getElementById("sys-sec-term-badge");
        const termNote = document.getElementById("sys-sec-term-lock-note");

        if (termChk) {
            termChk.checked = termEn;
            termChk.disabled = isDefault;
        }
        if (termWrap) {
            termWrap.style.opacity = isDefault ? "0.45" : "1";
            termWrap.style.cursor = isDefault ? "not-allowed" : "pointer";
            termWrap.title = isDefault ? "Előbb változtasd meg az alapértelmezett jelszót!" : "";
        }
        if (termTrack) {
            termTrack.style.background = termEn ? "#f59e0b" : "rgba(148,163,184,0.28)";
        }
        if (termThumb) {
            termThumb.style.transform = termEn ? "translateX(22px)" : "translateX(0px)";
        }
        if (termBadge) {
            if (termEn) {
                termBadge.className = "badge badge-win";
                termBadge.textContent = termEnv && !termDbEn
                    ? "⚠️ Engedélyezve (ENERGY_ENABLE_TERMINAL=1)"
                    : "⚠️ Terminál engedélyezve";
            } else {
                termBadge.className = "badge";
                termBadge.textContent = "🔒 Letiltva (ajánlott)";
            }
        }
        if (termNote) {
            if (isDefault) {
                termNote.textContent = "🔒 Zárolva: alapértelmezett jelszóval (admin1234) nem engedélyezhető.";
            } else if (termEnv && !termDbEn) {
                termNote.textContent = "A szerveren az ENERGY_ENABLE_TERMINAL=1 környezeti változó felülbírálja a tiltást.";
            } else if (termEn) {
                termNote.textContent = "⚠️ Webes shell parancsfuttatás aktív — használat után ajánlott letiltani.";
            } else {
                termNote.textContent = "Engedélyezéséhez az aktuális jelszó és biztonsági jóváhagyás szükséges.";
            }
        }
    }

    async function refreshSecurityStatus() {
        try {
            if (window.AuthOverlayModule && typeof window.AuthOverlayModule.refreshStatus === "function") {
                const st = await window.AuthOverlayModule.refreshStatus(false);
                updateSecurityUiState(st);
                return st;
            }
            const res = await fetch(`/api/auth/status?_t=${Date.now()}`, { cache: "no-store" });
            if (res.ok) {
                const st = await res.json();
                updateSecurityUiState(st);
                return st;
            }
        } catch (err) {
            console.error("Biztonsági állapot lekérdezési hiba:", err);
        }
        return securityState;
    }

    function setPwMessage(msg, isError = false) {
        const el = document.getElementById("sys-sec-pw-msg");
        if (!el) return;
        if (!msg) {
            el.style.display = "none";
            el.textContent = "";
            return;
        }
        el.style.display = "block";
        el.textContent = msg;
        if (isError) {
            el.style.background = "rgba(239,68,68,0.14)";
            el.style.border = "1px solid rgba(239,68,68,0.45)";
            el.style.color = "#f87171";
        } else {
            el.style.background = "rgba(16,185,129,0.14)";
            el.style.border = "1px solid rgba(16,185,129,0.45)";
            el.style.color = "#34d399";
        }
    }

    async function submitPasswordChange(ev) {
        if (ev) ev.preventDefault();
        setPwMessage("");

        const userInp = document.getElementById("sys-sec-username");
        const curInp = document.getElementById("sys-sec-cur-pw");
        const newInp = document.getElementById("sys-sec-new-pw");
        const confInp = document.getElementById("sys-sec-confirm-pw");
        const btn = document.getElementById("sys-sec-pw-btn");

        const newUsername = (userInp ? userInp.value : "").trim();
        const curPw = curInp ? curInp.value : "";
        const newPw = newInp ? newInp.value : "";
        const confPw = confInp ? confInp.value : "";

        if (newUsername.length < 3) {
            setPwMessage("A felhasználónév legalább 3 karakter hosszú legyen.", true);
            return;
        }
        if (!curPw) {
            setPwMessage("Add meg a jelenlegi jelszavad!", true);
            return;
        }
        if (newPw.length < 8) {
            setPwMessage("Az új jelszónak legalább 8 karakter hosszúnak kell lennie.", true);
            return;
        }
        if (newPw === "admin1234") {
            setPwMessage("Az új jelszó nem lehet az alapértelmezett (admin1234) jelszó.", true);
            return;
        }
        if (newPw !== confPw) {
            setPwMessage("Az új jelszó és a megerősítés nem egyezik.", true);
            return;
        }

        if (btn) {
            btn.disabled = true;
            btn.textContent = "⏳ Mentés...";
        }

        try {
            const res = await fetch("/api/auth/change-password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({
                    current_password: curPw,
                    new_password: newPw,
                    new_username: newUsername,
                }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                setPwMessage(data.detail || "Nem sikerült megváltoztatni a jelszót.", true);
                return;
            }

            if (curInp) curInp.value = "";
            if (newInp) newInp.value = "";
            if (confInp) confInp.value = "";

            setPwMessage("✅ A jelszó sikeresen megváltoztatva! A biztonsági kapcsolók feloldódtak.", false);
            if (typeof showToast === "function") {
                showToast("✅ Jelszó sikeresen megváltoztatva!");
            }
            await refreshSecurityStatus();
        } catch (err) {
            setPwMessage(`Hálózati hiba: ${err.message}`, true);
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = "🔑 Jelszó megváltoztatása";
            }
        }
    }

    function openSecurityModal(feature, targetEnabled) {
        ensureSecurityModalDom();
        pendingSecurityModal = { feature, targetEnabled: Boolean(targetEnabled) };

        const modal = document.getElementById("sys-sec-modal");
        const box = document.getElementById("sys-sec-modal-box");
        const titleEl = document.getElementById("sys-sec-modal-title");
        const warnEl = document.getElementById("sys-sec-modal-warning");
        const riskWrap = document.getElementById("sys-sec-modal-risk-wrap");
        const riskChk = document.getElementById("sys-sec-modal-risk-chk");
        const riskLbl = document.getElementById("sys-sec-modal-risk-label");
        const pwInp = document.getElementById("sys-sec-modal-pw");
        const errEl = document.getElementById("sys-sec-modal-err");
        const confirmBtn = document.getElementById("sys-sec-modal-confirm-btn");

        const isHighRisk =
            (feature === "auth" && !targetEnabled) ||
            (feature === "terminal" && targetEnabled);

        if (feature === "auth" && !targetEnabled) {
            titleEl.textContent = "⚠️ Biztonsági kockázat — Jelszóvédelem kikapcsolása";
            warnEl.innerHTML =
                "<strong>FIGYELEM! Ez jelentős biztonsági kockázattal jár.</strong><br>" +
                "Ha kikapcsolod a jelszavas beléptetést, bárki, aki eléri ezt a hálózati címet (helyi hálózaton vagy internetről), jelszó nélkül megtekintheti az adatokat és módosíthatja az alkalmazás beállításait.<br>" +
                "Csak teljesen zárt, megbízható hálózatban kapcsold ki!";
            riskLbl.textContent = "Megértettem a biztonsági kockázatot, és vállalom a jelszavas beléptetés kikapcsolását.";
            confirmBtn.textContent = "⚠️ Védelem kikapcsolása";
            confirmBtn.className = "btn btn-danger-solid";
        } else if (feature === "auth" && targetEnabled) {
            titleEl.textContent = "🔒 Jelszavas beléptetés bekapcsolása";
            warnEl.innerHTML =
                "A webes felület és az API végpontok ismét csak felhasználónévvel és jelszóval lesznek elérhetők.<br>" +
                "A bekapcsoláshoz erősítsd meg az aktuális jelszavad.";
            riskLbl.textContent = "Megerősítem a jelszavas védelem bekapcsolását.";
            confirmBtn.textContent = "🔒 Védelem bekapcsolása";
            confirmBtn.className = "btn";
        } else if (feature === "terminal" && targetEnabled) {
            titleEl.textContent = "🚨 Magas biztonsági kockázat — Terminál engedélyezése";
            warnEl.innerHTML =
                "<strong>FIGYELEM! A beépített terminál teljes parancssori (shell) hozzáférést ad a kiszolgáló géphez.</strong><br>" +
                "A Terminál fülről tetszőleges operációs rendszer parancs futtatható, amellyel fájlok törölhetők, módosíthatók vagy idegen programok indíthatók.<br>" +
                "Csak akkor engedélyezd, ha valóban szükséged van rá, és erős jelszó védi a felületet!";
            riskLbl.textContent = "Megértettem, hogy a terminál teljes hozzáférést ad a géphez, és vállalom a biztonsági kockázatot.";
            confirmBtn.textContent = "⚠️ Terminál engedélyezése";
            confirmBtn.className = "btn btn-danger-solid";
        } else {
            titleEl.textContent = "🛡️ Beépített terminál letiltása";
            warnEl.innerHTML =
                "A webes terminálparancsok futtatása le lesz tiltva (ajánlott alapállapot).<br>" +
                "A módosításhoz add meg az aktuális jelszavad.";
            riskLbl.textContent = "Megerősítem a terminál letiltását.";
            confirmBtn.textContent = "🛡️ Terminál letiltása";
            confirmBtn.className = "btn";
        }

        if (isHighRisk) {
            warnEl.style.background = "rgba(239,68,68,0.13)";
            warnEl.style.border = "1px solid rgba(239,68,68,0.45)";
            warnEl.style.color = "#fca5a5";
            if (box) box.style.borderColor = "rgba(239,68,68,0.55)";
            if (riskWrap) riskWrap.style.display = "flex";
        } else {
            warnEl.style.background = "rgba(14,165,233,0.10)";
            warnEl.style.border = "1px solid rgba(14,165,233,0.38)";
            warnEl.style.color = "var(--text, #e2e8f0)";
            if (box) box.style.borderColor = "var(--border, #2d3748)";
            if (riskWrap) riskWrap.style.display = "none";
        }

        if (riskChk) riskChk.checked = !isHighRisk;
        if (pwInp) pwInp.value = "";
        if (errEl) {
            errEl.style.display = "none";
            errEl.textContent = "";
        }
        if (modal) modal.style.display = "flex";
        setTimeout(() => {
            if (pwInp) pwInp.focus();
        }, 60);
    }

    function closeSecurityModal() {
        pendingSecurityModal = null;
        const modal = document.getElementById("sys-sec-modal");
        const pwInp = document.getElementById("sys-sec-modal-pw");
        if (pwInp) pwInp.value = "";
        if (modal) modal.style.display = "none";
        updateSecurityUiState();
    }

    async function confirmSecurityModal() {
        if (!pendingSecurityModal) return;
        const { feature, targetEnabled } = pendingSecurityModal;

        const riskChk = document.getElementById("sys-sec-modal-risk-chk");
        const pwInp = document.getElementById("sys-sec-modal-pw");
        const errEl = document.getElementById("sys-sec-modal-err");
        const btn = document.getElementById("sys-sec-modal-confirm-btn");

        const isHighRisk =
            (feature === "auth" && !targetEnabled) ||
            (feature === "terminal" && targetEnabled);
        const riskAck = Boolean(riskChk && riskChk.checked);
        const pw = pwInp ? pwInp.value : "";

        const showModalErr = (msg) => {
            if (!errEl) return;
            errEl.textContent = msg;
            errEl.style.display = "block";
        };

        if (isHighRisk && !riskAck) {
            showModalErr("A folytatáshoz pipáld be a biztonsági kockázat elfogadását!");
            return;
        }
        if (!pw) {
            showModalErr("Add meg az aktuális jelszavad a módosításhoz!");
            if (pwInp) pwInp.focus();
            return;
        }

        if (errEl) errEl.style.display = "none";
        const origText = btn ? btn.textContent : "";
        if (btn) {
            btn.disabled = true;
            btn.textContent = "⏳ Feldolgozás...";
        }

        const endpoint = feature === "auth" ? "/api/auth/toggle-auth" : "/api/auth/toggle-terminal";
        try {
            const res = await fetch(endpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({
                    enabled: targetEnabled,
                    current_password: pw,
                    risk_acknowledged: riskAck || !isHighRisk,
                }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                showModalErr(data.detail || "A módosítás sikertelen.");
                if (pwInp) {
                    pwInp.value = "";
                    pwInp.focus();
                }
                return;
            }

            closeSecurityModal();
            await refreshSecurityStatus();
            if (typeof showToast === "function") {
                showToast(`✅ ${data.message || "Beállítás frissítve."}`);
            }
        } catch (err) {
            showModalErr(`Hálózati hiba: ${err.message}`);
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = origText;
            }
        }
    }

    function onAuthToggleRequested(desiredChecked) {
        // Vizuálisan visszaállítjuk az aktuális szerverállapotra, amíg a modális megerősítés le nem zajlik
        updateSecurityUiState();
        if (securityState.is_default_password) {
            if (typeof showToast === "function") {
                showToast("⚠️ Előbb változtasd meg az alapértelmezett jelszót (admin1234)!");
            }
            return;
        }
        openSecurityModal("auth", Boolean(desiredChecked));
    }

    function onTerminalToggleRequested(desiredChecked) {
        updateSecurityUiState();
        if (securityState.is_default_password) {
            if (typeof showToast === "function") {
                showToast("⚠️ Előbb változtasd meg az alapértelmezett jelszót (admin1234)!");
            }
            return;
        }
        openSecurityModal("terminal", Boolean(desiredChecked));
    }

    function logoutSession() {
        if (window.AuthOverlayModule && typeof window.AuthOverlayModule.logout === "function") {
            window.AuthOverlayModule.logout();
            return;
        }
        fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).then(() => {
            window.location.reload();
        });
    }


    function setMetersMsg(msg, isError = false) {
        const el = document.getElementById("sys-meters-msg");
        if (!el) return;
        if (!msg) {
            el.style.display = "none";
            el.textContent = "";
            return;
        }
        el.style.display = "block";
        el.textContent = msg;
        if (isError) {
            el.style.background = "rgba(239,68,68,0.14)";
            el.style.border = "1px solid rgba(239,68,68,0.45)";
            el.style.color = "#f87171";
        } else {
            el.style.background = "rgba(16,185,129,0.14)";
            el.style.border = "1px solid rgba(16,185,129,0.45)";
            el.style.color = "#34d399";
        }
    }

    function buildMeterEntityOptionsHtml(spec, selectedEid, effectiveEid) {
        const avail = Array.isArray(meterConfigState.available_ha_entities)
            ? meterConfigState.available_ha_entities
            : [];
        const sel = String(selectedEid || "").trim();
        const eff = String(effectiveEid || "").trim();

        const isUnitMatch = (ent) => {
            const u = String(ent.unit || "").toLowerCase().replace(/\s+/g, "");
            if (ent.role && ent.role === spec.role) return true;
            if (spec.kind === "energy") {
                return ["kwh", "wh", "mwh", "mj"].includes(u);
            }
            return ["m³", "m3", "l", "liter", "ft³", "ccf"].includes(u);
        };

        const preferred = [];
        const others = [];
        avail.forEach((ent) => {
            if (isUnitMatch(ent)) preferred.push(ent);
            else others.push(ent);
        });

        const fmtOpt = (ent) => {
            const uTxt = ent.unit ? ` [${ent.unit}]` : "";
            const stTxt = (ent.state !== null && ent.state !== undefined && ent.state !== "") ? ` (${ent.state})` : "";
            const fname = ent.friendly_name && ent.friendly_name !== ent.entity_id
                ? `${ent.friendly_name} — ${ent.entity_id}`
                : ent.entity_id;
            return `<option value="${esc(ent.entity_id)}"${ent.entity_id === sel ? " selected" : ""}>${esc(fname + uTxt + stTxt)}</option>`;
        };

        const emptyLbl = (!sel && eff)
            ? `— Automatikus szerepkörből (${eff}) —`
            : "— Nincs entitás (havi kézi diktálás) —";
        let html = `<option value=""${!sel ? " selected" : ""}>${esc(emptyLbl)}</option>`;

        let foundSelected = !sel;
        if (preferred.length > 0) {
            html += `<optgroup label="Ajánlott (${spec.unit}) mérőentitások">`;
            preferred.forEach((ent) => {
                if (ent.entity_id === sel) foundSelected = true;
                html += fmtOpt(ent);
            });
            html += `</optgroup>`;
        }
        if (others.length > 0) {
            html += `<optgroup label="Egyéb mérő szenzorok">`;
            others.forEach((ent) => {
                if (ent.entity_id === sel) foundSelected = true;
                html += fmtOpt(ent);
            });
            html += `</optgroup>`;
        }
        if (sel && !foundSelected) {
            html += `<option value="${esc(sel)}" selected>${esc(sel)} (mentett)</option>`;
        }
        return html;
    }

    function renderMeterStatusCellHtml(stItem) {
        if (!stItem) return `<span class="badge">—</span>`;
        let badgeHtml = `<span class="badge">⏸️ Kikapcsolva</span>`;
        if (stItem.tracking_mode === "water_mirror") {
            badgeHtml = `<span class="badge badge-central">💧 Vízórát követi</span>`;
        } else if (stItem.tracking_mode === "ha_auto") {
            badgeHtml = stItem.recorded_this_cycle
                ? `<span class="badge badge-central">🤖 HA auto • ✅ Rögzítve</span>`
                : `<span class="badge badge-central">🤖 HA auto (${stItem.dictation_day}. nap)</span>`;
        } else if (stItem.tracking_mode === "manual_dictation") {
            if (stItem.is_due) {
                badgeHtml = `<span class="badge" style="background:rgba(249,115,22,0.2); border-color:rgba(249,115,22,0.55); color:#fb923c;">🔔 Diktálás esedékes!</span>`;
            } else if (stItem.recorded_this_cycle) {
                badgeHtml = `<span class="badge badge-central">✅ Kézi • Kész e hónapra</span>`;
            } else {
                badgeHtml = `<span class="badge badge-win">📝 Kézi (${stItem.dictation_day}. nap)</span>`;
            }
        }

        const lastTxt = (stItem.last_reading_value !== null && stItem.last_reading_value !== undefined)
            ? `${Number(stItem.last_reading_value).toLocaleString("hu-HU", { maximumFractionDigits: 2 })} ${esc(stItem.unit || "")} (${esc(stItem.last_reading_date || "—")})`
            : "Még nincs rögzített állás";

        return `
            <div style="display:flex; flex-direction:column; gap:3px;">
                <div>${badgeHtml}</div>
                <div style="font-size:0.73rem; color:var(--muted);">${lastTxt}</div>
            </div>
        `;
    }

    function updateMeterRowDisabledStates() {
        METER_ROWS_SPEC.forEach((spec) => {
            const k = spec.key;
            const enEl = document.getElementById(`sys-m-${k}-enabled`);
            const srcEl = document.getElementById(`sys-m-${k}-source`);
            const eidEl = document.getElementById(`sys-m-${k}-entity`);
            const dayEl = document.getElementById(`sys-m-${k}-day`);
            const rowEl = document.getElementById(`sys-m-row-${k}`);

            const enabled = Boolean(enEl && enEl.checked);
            let isMirror = false;
            if (k === "sewage") {
                const sewModeEl = document.getElementById("sys-m-sewage-mode");
                if (sewModeEl) {
                    sewModeEl.disabled = !enabled;
                    isMirror = sewModeEl.value === "water_mirror";
                }
            }
            if (k === "elec") {
                const pvModeEl = document.getElementById("sys-m-elec-pvmode");
                if (pvModeEl) pvModeEl.disabled = !enabled;
            }

            const disableMeterFields = (!enabled) || isMirror;
            if (srcEl) {
                srcEl.disabled = disableMeterFields;
                srcEl.style.opacity = disableMeterFields ? "0.45" : "1";
            }
            if (eidEl) {
                const manualOnly = srcEl && srcEl.value === "manual";
                eidEl.disabled = disableMeterFields || manualOnly;
                eidEl.style.opacity = (disableMeterFields || manualOnly) ? "0.45" : "1";
            }
            if (dayEl) {
                dayEl.disabled = disableMeterFields;
                dayEl.style.opacity = disableMeterFields ? "0.45" : "1";
            }
            if (rowEl) {
                rowEl.style.opacity = enabled ? "1" : "0.62";
            }
        });
    }

    function renderMeterConfigTable() {
        const tbody = document.getElementById("sys-meters-tbody");
        const sumBadge = document.getElementById("sys-meters-summary-badge");
        if (!tbody) return;

        const cfg = meterConfigState.settings;
        if (!cfg) {
            tbody.innerHTML = `<tr><td colspan="5" style="padding:12px; color:var(--muted);">Nem sikerült betölteni a közmű beállításokat.</td></tr>`;
            return;
        }

        const stByKey = {};
        (meterConfigState.meters_status || []).forEach((it) => {
            stByKey[it.utility_type] = it;
        });

        if (sumBadge) {
            const dueCnt = Number(meterConfigState.due_count || 0);
            if (dueCnt > 0) {
                sumBadge.className = "badge";
                sumBadge.style.background = "rgba(249,115,22,0.2)";
                sumBadge.style.color = "#fb923c";
                sumBadge.textContent = `🔔 ${dueCnt} diktálás esedékes`;
            } else {
                sumBadge.className = "badge badge-central";
                sumBadge.style.background = "";
                sumBadge.style.color = "";
                sumBadge.textContent = "✅ Minden mérő naprakész";
            }
        }

        tbody.innerHTML = METER_ROWS_SPEC.map((spec) => {
            const k = spec.key;
            const enabled = Boolean(cfg[`${k}_enabled`]);
            const srcMode = String(cfg[`${k}_source_mode`] || "hybrid");
            const normSrc = srcMode === "auto" ? "hybrid" : srcMode;
            const eid = String(cfg[`${k}_entity_id`] || "");
            const dayVal = Number(cfg[`${k}_dictation_day`] || 1);
            const stItem = stByKey[k] || null;
            const effEid = stItem ? (stItem.effective_entity_id || "") : "";

            let extraControlHtml = "";
            if (k === "elec") {
                const pvMode = String(cfg.elec_pv_billing_mode || "gross");
                extraControlHtml = `
                    <div style="margin-top:5px;">
                        <select id="sys-m-elec-pvmode" style="width:100%; padding:5px 7px; font-size:0.78rem;" title="Napelem elszámolási mód">
                            <option value="gross"${pvMode === "gross" ? " selected" : ""}>PV mód: Bruttó elszámolás</option>
                            <option value="net"${pvMode === "net" ? " selected" : ""}>PV mód: Szaldó (nettó)</option>
                        </select>
                    </div>
                `;
            } else if (k === "sewage") {
                const sewMode = String(cfg.sewage_mode || "water_mirror");
                extraControlHtml = `
                    <div style="margin-top:5px;">
                        <select id="sys-m-sewage-mode" onchange="SystemGeneralModule.onMeterRowInputChange()" style="width:100%; padding:5px 7px; font-size:0.78rem;" title="Szennyvíz mérés alapja">
                            <option value="water_mirror"${sewMode === "water_mirror" ? " selected" : ""}>💧 Bejövő vízmérő alapján</option>
                            <option value="separate_meter"${sewMode === "separate_meter" ? " selected" : ""}>🚰 Külön szennyvízmérő</option>
                        </select>
                    </div>
                `;
            }

            return `
                <tr id="sys-m-row-${k}" style="border-bottom:1px solid rgba(148,163,184,0.16); vertical-align:top;">
                    <td style="padding:9px 6px; white-space:nowrap;">
                        <label style="display:inline-flex; align-items:center; gap:7px; cursor:pointer; font-weight:600; color:var(--text);">
                            <input type="checkbox" id="sys-m-${k}-enabled"${enabled ? " checked" : ""} onchange="SystemGeneralModule.onMeterRowInputChange()" style="width:auto;">
                            <span>${spec.icon} ${esc(spec.label)}</span>
                        </label>
                    </td>
                    <td style="padding:9px 6px;">
                        <select id="sys-m-${k}-source" onchange="SystemGeneralModule.onMeterRowInputChange()" style="width:100%; padding:6px 8px; font-size:0.8rem;">
                            <option value="hybrid"${normSrc === "hybrid" ? " selected" : ""}>Hibrid (Kézi + HA)</option>
                            <option value="ha"${normSrc === "ha" ? " selected" : ""}>Csak HA mérés</option>
                            <option value="manual"${normSrc === "manual" ? " selected" : ""}>Csak kézi diktálás</option>
                        </select>
                        ${extraControlHtml}
                    </td>
                    <td style="padding:9px 6px;">
                        <select id="sys-m-${k}-entity" style="width:100%; max-width:300px; padding:6px 8px; font-size:0.8rem;">
                            ${buildMeterEntityOptionsHtml(spec, eid, effEid)}
                        </select>
                    </td>
                    <td style="padding:9px 6px; white-space:nowrap;">
                        <div style="display:inline-flex; align-items:center; gap:5px;">
                            <span style="font-size:0.76rem; color:var(--muted);">Hó</span>
                            <input type="number" id="sys-m-${k}-day" min="1" max="28" value="${dayVal}" style="width:62px; padding:5px 7px; font-size:0.82rem; text-align:center;">
                            <span style="font-size:0.76rem; color:var(--muted);">. nap</span>
                        </div>
                    </td>
                    <td style="padding:9px 6px;">
                        ${renderMeterStatusCellHtml(stItem)}
                    </td>
                </tr>
            `;
        }).join("");

        updateMeterRowDisabledStates();
    }

    function onMeterRowInputChange() {
        updateMeterRowDisabledStates();
    }

    async function refreshMeterConfig(showNotify = false) {
        try {
            const res = await fetch(`/api/energy-costs/meter-config?_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            if (!res.ok) return null;
            const data = await res.json();
            meterConfigState = {
                loaded: true,
                settings: data.settings || null,
                meters_status: data.meters_status || [],
                available_ha_entities: data.available_ha_entities || [],
                due_count: Number(data.due_count || 0),
            };
            renderMeterConfigTable();
            if (showNotify && typeof showToast === "function") {
                showToast("✅ Közmű mérő- és diktálási állapot frissítve.");
            }
            return data;
        } catch (err) {
            console.error("Közmű mérőbeállítások betöltési hiba:", err);
            return null;
        }
    }

    async function saveMeterConfig() {
        setMetersMsg("");
        const btn = document.getElementById("sys-meters-save-btn");
        if (btn) {
            btn.disabled = true;
            btn.textContent = "⏳ Mentés...";
        }

        const getBool = (id) => Boolean(document.getElementById(id) && document.getElementById(id).checked);
        const getVal = (id, fb = "") => {
            const el = document.getElementById(id);
            return el ? String(el.value || "") : fb;
        };
        const getDay = (id) => {
            const n = parseInt(getVal(id, "1"), 10);
            if (!Number.isFinite(n)) return 1;
            return Math.max(1, Math.min(28, n));
        };

        const payload = {
            gas_enabled: getBool("sys-m-gas-enabled"),
            gas_source_mode: getVal("sys-m-gas-source", "hybrid"),
            gas_entity_id: getVal("sys-m-gas-entity", ""),
            gas_dictation_day: getDay("sys-m-gas-day"),

            elec_enabled: getBool("sys-m-elec-enabled"),
            elec_source_mode: getVal("sys-m-elec-source", "hybrid"),
            elec_entity_id: getVal("sys-m-elec-entity", ""),
            elec_dictation_day: getDay("sys-m-elec-day"),
            elec_pv_billing_mode: getVal("sys-m-elec-pvmode", "gross"),

            elec_export_enabled: getBool("sys-m-elec_export-enabled"),
            elec_export_source_mode: getVal("sys-m-elec_export-source", "hybrid"),
            elec_export_entity_id: getVal("sys-m-elec_export-entity", ""),
            elec_export_dictation_day: getDay("sys-m-elec_export-day"),

            water_enabled: getBool("sys-m-water-enabled"),
            water_source_mode: getVal("sys-m-water-source", "hybrid"),
            water_entity_id: getVal("sys-m-water-entity", ""),
            water_dictation_day: getDay("sys-m-water-day"),

            sewage_enabled: getBool("sys-m-sewage-enabled"),
            sewage_mode: getVal("sys-m-sewage-mode", "water_mirror"),
            sewage_source_mode: getVal("sys-m-sewage-source", "hybrid"),
            sewage_entity_id: getVal("sys-m-sewage-entity", ""),
            sewage_dictation_day: getDay("sys-m-sewage-day"),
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
                setMetersMsg(data.detail || "Nem sikerült elmenteni a közmű beállításokat.", true);
                return;
            }

            if (data.settings) {
                meterConfigState.settings = data.settings;
            }
            if (data.alerts) {
                meterConfigState.meters_status = data.alerts.meters_status || [];
                meterConfigState.due_count = Number(data.alerts.due_count || 0);
                if (window.HaLayout && typeof window.HaLayout.applyDictationBadge === "function") {
                    window.HaLayout.applyDictationBadge(data.alerts);
                }
            }
            renderMeterConfigTable();
            window.dispatchEvent(new CustomEvent("ea-dictation-refresh"));

            setMetersMsg("✅ A közmű mérőentitás- és havi diktálási beállítások elmentve!", false);
            if (typeof showToast === "function") {
                showToast("✅ Közmű mérő- és diktálási beállítások elmentve!");
            }
        } catch (err) {
            setMetersMsg(`Hálózati hiba: ${err.message}`, true);
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = "💾 Mérő- és diktálási beállítások mentése";
            }
        }
    }

    function buildUpdatePanelHtml() {
        return `
            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:14px;">
                    <div>
                        <h2 style="margin:0; border:none; padding:0;">🔄 Rendszerfrissítés (GitHub Releases)</h2>
                        <div style="font-size:0.82rem; color:var(--muted); margin-top:4px;">
                            Repó: <a href="https://github.com/karolyia79/energetics-monitor/releases" target="_blank" rel="noopener noreferrer" style="color:var(--accent); text-decoration:none;">karolyia79/energetics-monitor</a> • Automatikus ellenőrzés: 15 percenként
                        </div>
                    </div>
                    <div id="sys-upd-status-pill" class="badge" style="padding:5px 11px; font-size:0.82rem;">⏳ Ellenőrzés...</div>
                </div>

                <div class="grid-3-eq" style="margin-bottom:16px;">
                    <div style="background:var(--ha-bg-subpanel, #151b23); border:1px solid var(--border); border-radius:8px; padding:12px;">
                        <div style="font-size:0.78rem; color:var(--muted); margin-bottom:4px;">Telepített verzió</div>
                        <div id="sys-upd-cur-ver" style="font-size:1.25rem; font-weight:700;">—</div>
                    </div>
                    <div style="background:var(--ha-bg-subpanel, #151b23); border:1px solid var(--border); border-radius:8px; padding:12px;">
                        <div style="font-size:0.78rem; color:var(--muted); margin-bottom:4px;">Legújabb GitHub Release</div>
                        <div id="sys-upd-latest-ver" style="font-size:1.25rem; font-weight:700; color:var(--accent);">—</div>
                    </div>
                    <div style="background:var(--ha-bg-subpanel, #151b23); border:1px solid var(--border); border-radius:8px; padding:12px;">
                        <div style="font-size:0.78rem; color:var(--muted); margin-bottom:4px;">Utolsó ellenőrzés</div>
                        <div id="sys-upd-checked-at" style="font-size:0.95rem; font-weight:600; margin-top:4px;">—</div>
                    </div>
                </div>

                <div id="sys-upd-message-box" style="margin-bottom:14px; padding:10px 14px; border-radius:7px; border:1px solid var(--border); background:rgba(14,165,233,0.08); font-size:0.88rem;">
                    Verzióadatok lekérése folyamatban...
                </div>

                <div class="form-row">
                    <button type="button" class="btn btn-secondary" id="sys-upd-check-btn" onclick="SystemGeneralModule.checkUpdatesManual()">
                        🔍 Frissítések keresése most
                    </button>
                    <button type="button" class="btn" id="sys-upd-apply-btn" disabled onclick="SystemGeneralModule.startUpdateApply()">
                        ⬇️ Frissítés indítása
                    </button>
                    <a id="sys-upd-release-link" href="https://github.com/karolyia79/energetics-monitor/releases" target="_blank" rel="noopener noreferrer" class="btn btn-secondary" style="text-decoration:none; display:inline-flex; align-items:center;">
                        🌐 Megnyitás GitHubon
                    </a>
                </div>
                <div style="font-size:0.78rem; color:var(--muted); margin-top:10px;">
                    🛡️ Frissítés előtt a rendszer automatikusan SQLite biztonsági mentést készít a <code>data/backups/</code> mappába; az adatbázis, a HA token, a mentések és a <code>venv</code> érintetlen marad.
                </div>
            </div>

            <div class="card" id="sys-upd-notes-card" style="display:none;">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:12px;">
                    <h2 id="sys-upd-notes-title" style="margin:0; border:none; padding:0;">📋 Kiadási jegyzet</h2>
                    <span id="sys-upd-published-at" style="font-size:0.8rem; color:var(--muted);"></span>
                </div>
                <div id="sys-upd-notes-body" style="white-space:pre-wrap; font-size:0.86rem; line-height:1.55; color:var(--text);"></div>
            </div>

            <div class="card" id="sys-upd-log-card" style="display:none;">
                <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border); padding-bottom:10px; margin-bottom:10px;">
                    <h2 style="margin:0; border:none; padding:0;">📟 Frissítési folyamat naplója</h2>
                    <span id="sys-upd-job-badge" class="badge">Készenlét</span>
                </div>
                <div id="sys-upd-log-box" class="console-box" style="height:240px;"></div>
            </div>
        `;
    }

    function renderUpdateTabBadge(data) {
        if (!updateBtnEl) return;
        const available = Boolean(data && data.update_available);
        const latestVer = (data && data.latest_version) ? String(data.latest_version) : "";
        if (available) {
            updateBtnEl.innerHTML = `🔄 Frissítés <span class="badge badge-central" style="margin:0 0 0 4px; padding:1px 6px; font-size:0.7rem;">${esc(latestVer || "Új")}</span>`;
        } else {
            updateBtnEl.textContent = "🔄 Frissítés";
        }
    }

    function renderUpdateInfo(data) {
        if (!data) return;
        lastUpdateInfo = data;
        renderUpdateTabBadge(data);

        const curEl = document.getElementById("sys-upd-cur-ver");
        const latEl = document.getElementById("sys-upd-latest-ver");
        const chkEl = document.getElementById("sys-upd-checked-at");
        const pillEl = document.getElementById("sys-upd-status-pill");
        const msgEl = document.getElementById("sys-upd-message-box");
        const applyBtn = document.getElementById("sys-upd-apply-btn");
        const relLink = document.getElementById("sys-upd-release-link");
        const notesCard = document.getElementById("sys-upd-notes-card");
        const notesTitle = document.getElementById("sys-upd-notes-title");
        const notesBody = document.getElementById("sys-upd-notes-body");
        const pubEl = document.getElementById("sys-upd-published-at");

        if (curEl) {
            curEl.textContent = data.current_version || "v0.0.0";
        }
        if (latEl) {
            latEl.textContent = data.latest_version || "Nincs kiadás";
        }
        if (chkEl) {
            const cacheTxt = data.cached ? " (cache)" : "";
            chkEl.textContent = `${data.checked_at || "—"}${cacheTxt}`;
        }
        if (relLink && data.release_url) {
            relLink.href = data.release_url;
        }

        const jobState = (data.update_state && data.update_state.state) || "idle";
        const isBusy = jobState === "running" || jobState === "restarting";

        if (pillEl) {
            if (isBusy) {
                pillEl.className = "badge badge-win";
                pillEl.textContent = jobState === "restarting" ? "🔄 Újraindítás..." : "⏳ Frissítés folyamatban...";
            } else if (data.update_available) {
                pillEl.className = "badge badge-central";
                pillEl.textContent = `⬆️ Új verzió: ${data.latest_version}`;
            } else if (data.status === "no_release") {
                pillEl.className = "badge";
                pillEl.textContent = "ℹ️ Még nincs release";
            } else if (data.status === "error") {
                pillEl.className = "badge";
                pillEl.style.background = "rgba(239,68,68,0.18)";
                pillEl.style.color = "#f87171";
                pillEl.textContent = "⚠️ Ellenőrzési hiba";
            } else {
                pillEl.className = "badge badge-central";
                pillEl.textContent = "✅ Naprakész";
            }
            if (data.status !== "error") {
                pillEl.style.background = "";
                pillEl.style.color = "";
            }
        }

        if (msgEl) {
            msgEl.textContent = data.message || "—";
            if (data.update_available) {
                msgEl.style.borderColor = "rgba(16,185,129,0.45)";
                msgEl.style.background = "rgba(16,185,129,0.12)";
            } else if (data.status === "error") {
                msgEl.style.borderColor = "rgba(239,68,68,0.45)";
                msgEl.style.background = "rgba(239,68,68,0.12)";
            } else {
                msgEl.style.borderColor = "var(--border)";
                msgEl.style.background = "rgba(14,165,233,0.08)";
            }
        }

        if (applyBtn) {
            const canApply = Boolean(data.update_available && data.tarball_url && !isBusy);
            applyBtn.disabled = !canApply;
            applyBtn.style.opacity = canApply ? "1" : "0.5";
            applyBtn.textContent = isBusy
                ? "⏳ Frissítés folyamatban..."
                : (data.update_available ? `⬇️ Frissítés indítása (${data.latest_version})` : "✅ Nincs újabb verzió");
        }

        if (notesCard && notesBody && notesTitle) {
            if (data.latest_version && (data.release_notes || data.release_name)) {
                notesCard.style.display = "block";
                notesTitle.textContent = `📋 Kiadási jegyzet — ${data.release_name || data.latest_version}`;
                notesBody.textContent = data.release_notes || "Ehhez a kiadáshoz nincs részletes leírás megadva.";
                if (pubEl) {
                    pubEl.textContent = data.published_at ? `Kiadva: ${String(data.published_at).replace("T", " ").replace("Z", " UTC")}` : "";
                }
            } else {
                notesCard.style.display = "none";
            }
        }

        if (data.update_state && Array.isArray(data.update_state.logs) && data.update_state.logs.length > 0) {
            renderUpdateJobStatus(data.update_state);
            if (isBusy && !updateStatusTimer) {
                startPollingUpdateJob();
            }
        }
    }

    function renderUpdateJobStatus(st) {
        const logCard = document.getElementById("sys-upd-log-card");
        const logBox = document.getElementById("sys-upd-log-box");
        const badge = document.getElementById("sys-upd-job-badge");
        if (!logCard || !logBox) return;

        logCard.style.display = "block";
        logBox.textContent = (st.logs || []).join("\n") || "Folyamat indítása...";
        logBox.scrollTop = logBox.scrollHeight;

        if (badge) {
            const state = st.state || "idle";
            if (state === "running") {
                badge.className = "badge badge-win";
                badge.textContent = "⏳ Folyamatban";
            } else if (state === "restarting") {
                badge.className = "badge badge-central";
                badge.textContent = "🔄 Újraindítás...";
            } else if (state === "error") {
                badge.className = "badge";
                badge.style.background = "rgba(239,68,68,0.18)";
                badge.style.color = "#f87171";
                badge.textContent = "❌ Hiba";
            } else {
                badge.className = "badge badge-central";
                badge.textContent = "✅ Kész";
            }
        }
    }

    function waitForServerReconnect() {
        if (reconnectTimer) clearInterval(reconnectTimer);
        let attempts = 0;
        const maxAttempts = 30; // ~60 másodperc

        const logBox = document.getElementById("sys-upd-log-box");
        if (logBox) {
            logBox.textContent += "\n⏳ Várakozás a szolgáltatás újraindulására...";
            logBox.scrollTop = logBox.scrollHeight;
        }

        reconnectTimer = setInterval(async () => {
            attempts += 1;
            try {
                const res = await fetch(`/api/system/update/status?_t=${Date.now()}`, { cache: "no-store" });
                if (res.ok) {
                    const st = await res.json();
                    // Újraindulás után a friss folyamat állapota ismét "idle"
                    if (st.state === "idle") {
                        clearInterval(reconnectTimer);
                        reconnectTimer = null;
                        if (logBox) {
                            logBox.textContent += `\n✅ Szolgáltatás újra elérhető (${st.current_version || ""})! Oldal újratöltése...`;
                            logBox.scrollTop = logBox.scrollHeight;
                        }
                        if (typeof showToast === "function") {
                            showToast(`✅ Frissítés sikeres (${st.current_version || ""})! Újratöltés...`);
                        }
                        setTimeout(() => window.location.reload(), 1500);
                        return;
                    }
                }
            } catch (_) {
                // Amíg újraindul a szerver, a hálózati hiba természetes
            }

            if (attempts >= maxAttempts) {
                clearInterval(reconnectTimer);
                reconnectTimer = null;
                if (logBox) {
                    logBox.textContent += "\n⚠️ A szolgáltatás újraindulása elhúzódott — frissítsd manuálisan a böngészőt (Ctrl+F5).";
                }
            }
        }, 2000);
    }

    function startPollingUpdateJob() {
        if (updateStatusTimer) clearInterval(updateStatusTimer);
        updateStatusTimer = setInterval(async () => {
            try {
                const res = await fetch(`/api/system/update/status?_t=${Date.now()}`, { cache: "no-store" });
                if (!res.ok) return;
                const st = await res.json();
                renderUpdateJobStatus(st);

                if (st.state === "restarting") {
                    clearInterval(updateStatusTimer);
                    updateStatusTimer = null;
                    waitForServerReconnect();
                } else if (st.state === "error" || st.state === "done" || st.state === "idle") {
                    clearInterval(updateStatusTimer);
                    updateStatusTimer = null;
                    await checkUpdatesManual(true);
                }
            } catch (_) {
                // Ha a szerver épp leállt az újraindításhoz, átváltunk újracsatlakozás figyelésre
                clearInterval(updateStatusTimer);
                updateStatusTimer = null;
                waitForServerReconnect();
            }
        }, 1200);
    }

    async function checkUpdatesManual(silent = false) {
        const btn = document.getElementById("sys-upd-check-btn");
        if (btn) {
            btn.disabled = true;
            btn.textContent = "⏳ Ellenőrzés...";
        }
        try {
            let data = null;
            if (window.HaLayout && typeof window.HaLayout.checkForUpdates === "function") {
                data = await window.HaLayout.checkForUpdates(true);
            } else {
                const res = await fetch(`/api/system/update/check?force=1&_t=${Date.now()}`, { cache: "no-store" });
                if (res.ok) data = await res.json();
            }
            if (data) {
                renderUpdateInfo(data);
                if (!silent && typeof showToast === "function") {
                    showToast(data.message || "Frissítés-ellenőrzés kész.");
                }
            }
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = "🔍 Frissítések keresése most";
            }
        }
    }

    async function startUpdateApply() {
        const ver = (lastUpdateInfo && lastUpdateInfo.latest_version) || "legújabb verzió";
        if (!confirm(`Elindítod a frissítést a(z) ${ver} verzióra?\n\nA rendszer előtte biztonsági mentést készít az adatbázisról, frissíti a kódokat, majd automatikusan újraindítja a szolgáltatást (~10 mp).`)) {
            return;
        }

        const applyBtn = document.getElementById("sys-upd-apply-btn");
        if (applyBtn) {
            applyBtn.disabled = true;
            applyBtn.textContent = "⏳ Frissítés indítása...";
        }

        try {
            const res = await fetch("/api/system/update/apply", { method: "POST" });
            const data = await res.json();
            if (!res.ok) {
                if (typeof showToast === "function") {
                    showToast(`❌ ${data.detail || "Nem sikerült elindítani a frissítést."}`);
                }
                await checkUpdatesManual(true);
                return;
            }
            if (data.update_state) {
                renderUpdateJobStatus(data.update_state);
            }
            startPollingUpdateJob();
        } catch (err) {
            if (typeof showToast === "function") {
                showToast(`❌ Hálózati hiba: ${err.message}`);
            }
            if (applyBtn) {
                applyBtn.disabled = false;
                applyBtn.textContent = "⬇️ Frissítés indítása";
            }
        }
    }

    function setTabButtonActive(btn, active) {
        if (!btn) return;
        btn.classList.toggle("active", Boolean(active));
        if (!usesSubTabClass) {
            btn.classList.toggle("btn-secondary", !active);
        }
    }

    function showGeneralTab() {
        if (!generalBtnEl || !generalPanelEl) return;

        setTabButtonActive(generalBtnEl, true);
        setTabButtonActive(updateBtnEl, false);
        otherTabButtons.forEach((btn) => setTabButtonActive(btn, false));

        otherTabPanels.forEach((panel) => {
            panel.style.display = "none";
        });
        if (updatePanelEl) updatePanelEl.style.display = "none";

        generalPanelEl.style.display = "block";
        updateLiveUiState();
        renderSkinCards();
        updateSecurityUiState(window.__eaAuthStatus || null);
        refreshSecurityStatus();
        refreshMeterConfig(false);
    }

    function hideGeneralTab() {
        if (!generalBtnEl || !generalPanelEl) return;
        setTabButtonActive(generalBtnEl, false);
        generalPanelEl.style.display = "none";
    }

    function showUpdateTab() {
        if (!updateBtnEl || !updatePanelEl) return;

        setTabButtonActive(updateBtnEl, true);
        setTabButtonActive(generalBtnEl, false);
        otherTabButtons.forEach((btn) => setTabButtonActive(btn, false));

        otherTabPanels.forEach((panel) => {
            panel.style.display = "none";
        });
        if (generalPanelEl) generalPanelEl.style.display = "none";

        updatePanelEl.style.display = "block";

        if (window.__eaUpdateStatus) {
            renderUpdateInfo(window.__eaUpdateStatus);
        } else {
            checkUpdatesManual(true);
        }
    }

    function hideUpdateTab() {
        if (!updateBtnEl || !updatePanelEl) return;
        setTabButtonActive(updateBtnEl, false);
        updatePanelEl.style.display = "none";
    }

    function injectTabsIntoSystemView() {
        if (initialized) return;

        const sysView = document.getElementById("view-system");
        if (!sysView) return;
        initialized = true;

        const candidateBars = Array.from(sysView.querySelectorAll("div")).filter((div) => {
            if (div.closest(".card")) return false;
            const btns = Array.from(div.children).filter((ch) => ch.tagName === "BUTTON");
            return btns.length >= 1 && btns.length <= 8;
        });

        let tabBar = candidateBars[0] || null;

        if (tabBar) {
            otherTabButtons = Array.from(tabBar.querySelectorAll("button"));
            usesSubTabClass = otherTabButtons.some((b) => b.classList.contains("sub-tab-btn"));
            otherTabPanels = Array.from(sysView.children).filter(
                (el) => el !== tabBar && el.tagName !== "H1" && el.tagName !== "H2"
            );
        } else {
            tabBar = document.createElement("div");
            tabBar.style.cssText = "display:flex; gap:8px; flex-wrap:wrap; margin-bottom:16px;";

            const existingBlocks = Array.from(sysView.children).filter(
                (el) => el.tagName !== "H1" && el.tagName !== "H2"
            );

            const advWrapper = document.createElement("div");
            advWrapper.id = "sys-tab-advanced-legacy";
            existingBlocks.forEach((el) => advWrapper.appendChild(el));

            const advBtn = document.createElement("button");
            advBtn.type = "button";
            advBtn.className = "btn btn-secondary";
            advBtn.textContent = "🔧 Rendszer & Kapcsolat";
            advBtn.addEventListener("click", () => {
                hideGeneralTab();
                hideUpdateTab();
                setTabButtonActive(advBtn, true);
                advWrapper.style.display = "block";
            });

            tabBar.appendChild(advBtn);
            sysView.appendChild(tabBar);
            sysView.appendChild(advWrapper);

            otherTabButtons = [advBtn];
            otherTabPanels = [advWrapper];
            usesSubTabClass = false;
        }

        // 1. Első fül: ⚙️ Általános
        generalBtnEl = document.createElement("button");
        generalBtnEl.type = "button";
        generalBtnEl.id = "sys-subbtn-general";
        generalBtnEl.className = usesSubTabClass ? "sub-tab-btn" : "btn";
        generalBtnEl.textContent = "⚙️ Általános";
        generalBtnEl.addEventListener("click", showGeneralTab);
        tabBar.insertBefore(generalBtnEl, tabBar.firstChild);

        // 2. Utolsó fül: 🔄 Frissítés
        updateBtnEl = document.createElement("button");
        updateBtnEl.type = "button";
        updateBtnEl.id = "sys-subbtn-update";
        updateBtnEl.className = usesSubTabClass ? "sub-tab-btn" : "btn btn-secondary";
        updateBtnEl.textContent = "🔄 Frissítés";
        updateBtnEl.addEventListener("click", showUpdateTab);
        tabBar.appendChild(updateBtnEl);

        // Meglévő fülek kattintására mindkét egyedi panel elrejtése
        otherTabButtons.forEach((btn) => {
            btn.addEventListener("click", () => {
                hideGeneralTab();
                hideUpdateTab();
            });
        });

        // Általános panel
        generalPanelEl = document.createElement("div");
        generalPanelEl.id = "sys-tab-general";
        generalPanelEl.innerHTML = buildGeneralPanelHtml();

        // Frissítés panel
        updatePanelEl = document.createElement("div");
        updatePanelEl.id = "sys-tab-update";
        updatePanelEl.style.display = "none";
        updatePanelEl.innerHTML = buildUpdatePanelHtml();

        if (tabBar.nextSibling) {
            sysView.insertBefore(generalPanelEl, tabBar.nextSibling);
            sysView.insertBefore(updatePanelEl, generalPanelEl.nextSibling);
        } else {
            sysView.appendChild(generalPanelEl);
            sysView.appendChild(updatePanelEl);
        }

        // Szinkron a ha_layout.js 15 perces háttérellenőrzésével
        window.addEventListener("ea-update-status", (ev) => {
            if (ev && ev.detail) {
                renderUpdateInfo(ev.detail);
            }
        });

        if (window.__eaUpdateStatus) {
            renderUpdateInfo(window.__eaUpdateStatus);
        }

        // Szinkron az auth_overlay.js biztonsági állapotával
        window.addEventListener("ea-auth-status", (ev) => {
            if (ev && ev.detail) {
                updateSecurityUiState(ev.detail);
                if (ev.detail.authenticated && generalPanelEl && generalPanelEl.style.display !== "none") {
                    refreshMeterConfig(false);
                }
            }
        });
        window.addEventListener("ea-dictation-alerts", (ev) => {
            if (ev && ev.detail && meterConfigState.loaded) {
                meterConfigState.meters_status = ev.detail.meters_status || meterConfigState.meters_status;
                meterConfigState.due_count = Number(ev.detail.due_count || 0);
                renderMeterConfigTable();
            }
        });
        if (window.__eaAuthStatus) {
            updateSecurityUiState(window.__eaAuthStatus);
        }

        showGeneralTab();
    }

    // Azonnali skin alkalmazás már betöltéskor
    applySkin(getSavedSkin(), true);

    function init() {
        hookDashboardPolling();
        if (!isLiveRefreshEnabled() && window.DashboardShell && typeof window.DashboardShell.stopPolling === "function") {
            window.DashboardShell.stopPolling();
        }
        injectTabsIntoSystemView();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }

    return {
        applySkin,
        setLiveRefresh,
        showGeneralTab,
        showUpdateTab,
        checkUpdatesManual,
        startUpdateApply,
        getSavedSkin,
        isLiveRefreshEnabled,
        refreshSecurityStatus,
        submitPasswordChange,
        onAuthToggleRequested,
        onTerminalToggleRequested,
        confirmSecurityModal,
        closeSecurityModal,
        logoutSession,
        refreshMeterConfig,
        saveMeterConfig,
        onMeterRowInputChange,
    };
})();
