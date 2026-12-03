window.AuthOverlayModule = (() => {
    const OVERLAY_ID = "ea-auth-overlay";
    const STYLE_ID = "ea-auth-overlay-styles";
    const BANNER_ID = "ea-default-pw-banner";

    let initialized = false;
    let overlayEl = null;
    let bannerEl = null;
    let wasLocked = false;
    let redirectDoneOnLoad = false;
    let authStatus = {
        auth_enabled: true,
        authenticated: false,
        is_default_password: true,
        username: "",
        terminal_enabled: false,
        terminal_db_enabled: false,
        terminal_env_override: false,
        updated_at: "",
    };

    const nativeFetch = window.fetch.bind(window);

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function ensureStyles() {
        if (document.getElementById(STYLE_ID)) return;
        const style = document.createElement("style");
        style.id = STYLE_ID;
        style.textContent = `
            body.ea-auth-locked {
                overflow: hidden !important;
            }
            body.ea-auth-locked > *:not(#${OVERLAY_ID}):not(#toast):not(script):not(style) {
                filter: blur(11px) saturate(0.75) !important;
                pointer-events: none !important;
                user-select: none !important;
                transition: filter 0.22s ease !important;
            }
            #${OVERLAY_ID} {
                position: fixed;
                inset: 0;
                z-index: 10050;
                display: none;
                align-items: center;
                justify-content: center;
                padding: 18px;
                background: rgba(9, 13, 22, 0.62);
                backdrop-filter: blur(8px);
                -webkit-backdrop-filter: blur(8px);
            }
            #${OVERLAY_ID}.ea-open {
                display: flex;
            }
            .ea-auth-card {
                width: 100%;
                max-width: 410px;
                background: var(--card, #1c232d);
                border: 1px solid var(--border, #2d3748);
                border-radius: 14px;
                padding: 26px 24px 22px 24px;
                box-shadow: 0 22px 60px rgba(0, 0, 0, 0.58);
                color: var(--text, #e2e8f0);
            }
            .ea-auth-brand {
                display: flex;
                align-items: center;
                gap: 10px;
                margin-bottom: 6px;
            }
            .ea-auth-brand-icon {
                width: 40px;
                height: 40px;
                border-radius: 10px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                font-size: 1.25rem;
                background: rgba(14, 165, 233, 0.16);
                border: 1px solid rgba(14, 165, 233, 0.35);
                color: var(--accent, #0ea5e9);
            }
            .ea-auth-title {
                margin: 0;
                font-size: 1.2rem;
                font-weight: 700;
                color: var(--text, #e2e8f0);
            }
            .ea-auth-subtitle {
                margin: 2px 0 0 0;
                font-size: 0.82rem;
                color: var(--muted, #94a3b8);
            }
            .ea-auth-hint {
                margin: 14px 0 12px 0;
                padding: 10px 12px;
                border-radius: 8px;
                background: rgba(245, 158, 11, 0.13);
                border: 1px solid rgba(245, 158, 11, 0.42);
                color: #fbbf24;
                font-size: 0.8rem;
                line-height: 1.45;
            }
            .ea-auth-field {
                display: flex;
                flex-direction: column;
                gap: 5px;
                margin-top: 12px;
            }
            .ea-auth-field label {
                font-size: 0.8rem;
                font-weight: 600;
                color: var(--muted, #94a3b8);
            }
            .ea-auth-pw-wrap {
                position: relative;
                display: flex;
                align-items: center;
            }
            .ea-auth-pw-wrap input {
                width: 100%;
                padding-right: 40px;
            }
            .ea-auth-eye-btn {
                position: absolute;
                right: 6px;
                background: transparent;
                border: none;
                color: var(--muted, #94a3b8);
                cursor: pointer;
                padding: 4px 6px;
                font-size: 0.95rem;
                line-height: 1;
            }
            .ea-auth-eye-btn:hover {
                color: var(--text, #e2e8f0);
            }
            .ea-auth-error {
                display: none;
                margin-top: 12px;
                padding: 9px 11px;
                border-radius: 7px;
                background: rgba(239, 68, 68, 0.14);
                border: 1px solid rgba(239, 68, 68, 0.45);
                color: #f87171;
                font-size: 0.82rem;
                font-weight: 600;
            }
            .ea-auth-submit {
                width: 100%;
                margin-top: 16px;
                padding: 10px 14px;
                font-size: 0.94rem;
                font-weight: 700;
            }
            #${BANNER_ID} {
                display: none;
                align-items: center;
                justify-content: space-between;
                flex-wrap: wrap;
                gap: 10px;
                padding: 10px 18px;
                background: rgba(245, 158, 11, 0.16);
                border-bottom: 1px solid rgba(245, 158, 11, 0.45);
                color: #fbbf24;
                font-size: 0.85rem;
                font-weight: 600;
                position: relative;
                z-index: 950;
            }
            #${BANNER_ID}.ea-visible {
                display: flex;
            }
        `;
        document.head.appendChild(style);
    }

    function ensureOverlayDom() {
        ensureStyles();

        if (!document.getElementById(OVERLAY_ID)) {
            overlayEl = document.createElement("div");
            overlayEl.id = OVERLAY_ID;
            overlayEl.setAttribute("role", "dialog");
            overlayEl.setAttribute("aria-modal", "true");
            overlayEl.setAttribute("aria-labelledby", "ea-auth-dialog-title");
            overlayEl.innerHTML = `
                <div class="ea-auth-card">
                    <div class="ea-auth-brand">
                        <span class="ea-auth-brand-icon">⚡</span>
                        <div>
                            <h2 id="ea-auth-dialog-title" class="ea-auth-title">Energy Analyzer</h2>
                            <p class="ea-auth-subtitle">Bejelentkezés a vezérlőpulthoz</p>
                        </div>
                    </div>

                    <div id="ea-auth-default-hint" class="ea-auth-hint" style="display:none;">
                        🔐 <strong>Első indulás — alapértelmezett jelszó aktív:</strong><br>
                        Felhasználónév: <code>admin</code> &nbsp;|&nbsp; Jelszó: <code>admin1234</code><br>
                        Belépés után automatikusan a <strong>Rendszerbeállítások → Általános</strong> fülre irányítunk a kötelező jelszócseréhez.
                    </div>

                    <form id="ea-auth-login-form" autocomplete="on">
                        <div class="ea-auth-field">
                            <label for="ea-auth-username">Felhasználónév</label>
                            <input type="text" id="ea-auth-username" name="username" autocomplete="username" placeholder="admin" required>
                        </div>
                        <div class="ea-auth-field">
                            <label for="ea-auth-password">Jelszó</label>
                            <div class="ea-auth-pw-wrap">
                                <input type="password" id="ea-auth-password" name="password" autocomplete="current-password" placeholder="Add meg a jelszót..." required>
                                <button type="button" id="ea-auth-eye-btn" class="ea-auth-eye-btn" title="Jelszó megjelenítése / elrejtése" aria-label="Jelszó megjelenítése">👁️</button>
                            </div>
                        </div>

                        <div id="ea-auth-error" class="ea-auth-error"></div>

                        <button type="submit" id="ea-auth-submit-btn" class="btn ea-auth-submit">
                            🔓 Belépés
                        </button>
                    </form>
                </div>
            `;
            document.body.appendChild(overlayEl);

            const form = document.getElementById("ea-auth-login-form");
            if (form) {
                form.addEventListener("submit", handleLoginSubmit);
            }
            const eyeBtn = document.getElementById("ea-auth-eye-btn");
            if (eyeBtn) {
                eyeBtn.addEventListener("click", () => {
                    const pwInp = document.getElementById("ea-auth-password");
                    if (!pwInp) return;
                    const isPw = pwInp.type === "password";
                    pwInp.type = isPw ? "text" : "password";
                    eyeBtn.textContent = isPw ? "🙈" : "👁️";
                });
            }
        } else {
            overlayEl = document.getElementById(OVERLAY_ID);
        }

        if (!document.getElementById(BANNER_ID)) {
            bannerEl = document.createElement("div");
            bannerEl.id = BANNER_ID;
            bannerEl.innerHTML = `
                <span>⚠️ Az alapértelmezett jelszó (<code>admin1234</code>) van használatban! A biztonsági kapcsolók feloldásához változtasd meg a jelszót a <strong>Rendszerbeállítások → Általános</strong> fülön.</span>
                <button type="button" class="btn btn-warning" style="padding:5px 12px; font-size:0.8rem;" onclick="AuthOverlayModule.redirectToSecuritySettings()">
                    🔑 Jelszó megváltoztatása
                </button>
            `;
            const navEl = document.querySelector("nav");
            if (navEl && navEl.nextSibling) {
                document.body.insertBefore(bannerEl, navEl.nextSibling);
            } else {
                document.body.insertBefore(bannerEl, document.body.firstChild);
            }
        } else {
            bannerEl = document.getElementById(BANNER_ID);
        }
    }

    function broadcastStatus() {
        window.__eaAuthStatus = Object.assign({}, authStatus);
        try {
            window.dispatchEvent(new CustomEvent("ea-auth-status", { detail: Object.assign({}, authStatus) }));
        } catch (_) {}
    }

    function updateDefaultPasswordBanner() {
        ensureOverlayDom();
        if (!bannerEl) return;
        const show = Boolean(authStatus.authenticated && authStatus.is_default_password);
        bannerEl.classList.toggle("ea-visible", show);
    }

    function showLogin(errorMsg = "") {
        ensureOverlayDom();
        wasLocked = true;

        if (window.DashboardShell && typeof window.DashboardShell.stopPolling === "function") {
            window.DashboardShell.stopPolling();
        }

        document.body.classList.add("ea-auth-locked");
        if (overlayEl) {
            overlayEl.classList.add("ea-open");
        }

        const hintEl = document.getElementById("ea-auth-default-hint");
        if (hintEl) {
            hintEl.style.display = authStatus.is_default_password ? "block" : "none";
        }

        const userInp = document.getElementById("ea-auth-username");
        const pwInp = document.getElementById("ea-auth-password");
        if (userInp && !userInp.value) {
            userInp.value = authStatus.is_default_password ? "admin" : "";
        }

        const errEl = document.getElementById("ea-auth-error");
        if (errEl) {
            if (errorMsg) {
                errEl.textContent = errorMsg;
                errEl.style.display = "block";
            } else {
                errEl.textContent = "";
                errEl.style.display = "none";
            }
        }

        setTimeout(() => {
            if (userInp && !userInp.value) {
                userInp.focus();
            } else if (pwInp) {
                pwInp.focus();
            }
        }, 60);
    }

    function hideLogin() {
        document.body.classList.remove("ea-auth-locked");
        if (overlayEl) {
            overlayEl.classList.remove("ea-open");
        }
        const pwInp = document.getElementById("ea-auth-password");
        if (pwInp) pwInp.value = "";
        const errEl = document.getElementById("ea-auth-error");
        if (errEl) {
            errEl.textContent = "";
            errEl.style.display = "none";
        }
    }

    function activateSidebarSystemButton() {
        const sidebarNav = document.getElementById("ha-sidebar-nav");
        if (!sidebarNav) return;
        const buttons = Array.from(sidebarNav.children);
        const sysBtn = buttons.find((b) => {
            const k = (b.dataset.haViewKey || "").toLowerCase();
            const txt = (b.textContent || "").toLowerCase();
            return k === "system" || txt.includes("rendszerbeállítás");
        });
        if (sysBtn) {
            buttons.forEach((b) => {
                b.classList.remove("ha-nav-active", "active");
                b.classList.add("btn-secondary");
            });
            sysBtn.classList.add("ha-nav-active");
            sysBtn.classList.remove("btn-secondary");
        }
    }

    function redirectToSecuritySettings() {
        const doRedirect = () => {
            if (typeof window.switchTopNav === "function") {
                window.switchTopNav("system");
            } else {
                const sysView = document.getElementById("view-system");
                if (sysView) sysView.style.display = "block";
            }
            activateSidebarSystemButton();

            if (window.SystemGeneralModule && typeof window.SystemGeneralModule.showGeneralTab === "function") {
                window.SystemGeneralModule.showGeneralTab();
            } else {
                setTimeout(() => {
                    if (window.SystemGeneralModule && typeof window.SystemGeneralModule.showGeneralTab === "function") {
                        window.SystemGeneralModule.showGeneralTab();
                    }
                }, 220);
            }

            setTimeout(() => {
                const secCard = document.getElementById("sys-gen-security-card");
                if (secCard) {
                    secCard.scrollIntoView({ behavior: "smooth", block: "start" });
                }
                const curPwInp = document.getElementById("sys-sec-cur-pw");
                if (curPwInp) curPwInp.focus();
            }, 260);
        };

        doRedirect();
    }

    async function handleLoginSubmit(ev) {
        ev.preventDefault();
        const userInp = document.getElementById("ea-auth-username");
        const pwInp = document.getElementById("ea-auth-password");
        const errEl = document.getElementById("ea-auth-error");
        const btn = document.getElementById("ea-auth-submit-btn");

        const username = (userInp ? userInp.value : "").trim();
        const password = pwInp ? pwInp.value : "";

        if (!username || !password) {
            if (errEl) {
                errEl.textContent = "Add meg a felhasználónevet és a jelszót!";
                errEl.style.display = "block";
            }
            return;
        }

        if (btn) {
            btn.disabled = true;
            btn.textContent = "⏳ Bejelentkezés...";
        }
        if (errEl) {
            errEl.style.display = "none";
        }

        try {
            const res = await nativeFetch("/api/auth/login", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ username, password }),
            });
            const data = await res.json().catch(() => ({}));

            if (!res.ok) {
                if (errEl) {
                    errEl.textContent = data.detail || "Hibás felhasználónév vagy jelszó.";
                    errEl.style.display = "block";
                }
                if (pwInp) {
                    pwInp.value = "";
                    pwInp.focus();
                }
                return;
            }

            await refreshStatus(false);
            hideLogin();
            updateDefaultPasswordBanner();

            const mustChange = Boolean(data.must_change_password || data.is_default_password || authStatus.is_default_password);
            const shouldReloadData = wasLocked;
            wasLocked = false;

            if (typeof window.initAll === "function" && shouldReloadData) {
                try {
                    window.initAll();
                } catch (_) {}
            }

            if (mustChange) {
                if (typeof showToast === "function") {
                    showToast("⚠️ Alapértelmezett jelszó aktív — kérjük változtasd meg!");
                }
                redirectToSecuritySettings();
            } else {
                if (typeof showToast === "function") {
                    showToast(`✅ Sikeres bejelentkezés (${esc(authStatus.username || username)}).`);
                }
                if (shouldReloadData) {
                    if (typeof window.switchTopNav === "function") {
                        window.switchTopNav("dashboard");
                    } else if (window.DashboardShell && typeof window.DashboardShell.init === "function") {
                        window.DashboardShell.init();
                    }
                }
            }
        } catch (err) {
            if (errEl) {
                errEl.textContent = "Nem sikerült kapcsolódni a szerverhez.";
                errEl.style.display = "block";
            }
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = "🔓 Belépés";
            }
        }
    }

    async function refreshStatus(enforceUi = true) {
        try {
            const res = await nativeFetch(`/api/auth/status?_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            if (!res.ok) return authStatus;
            const data = await res.json();
            authStatus = Object.assign({}, authStatus, data);
            broadcastStatus();

            if (enforceUi) {
                if (authStatus.auth_enabled && !authStatus.authenticated) {
                    showLogin();
                } else {
                    hideLogin();
                    updateDefaultPasswordBanner();
                    if (authStatus.is_default_password && !redirectDoneOnLoad) {
                        redirectDoneOnLoad = true;
                        setTimeout(() => {
                            if (authStatus.authenticated && authStatus.is_default_password) {
                                redirectToSecuritySettings();
                            }
                        }, 320);
                    }
                }
            } else {
                updateDefaultPasswordBanner();
            }
        } catch (err) {
            console.error("Auth állapot lekérdezési hiba:", err);
        }
        return authStatus;
    }

    function applyStatusUpdate(partial) {
        if (!partial || typeof partial !== "object") return;
        authStatus = Object.assign({}, authStatus, partial);
        broadcastStatus();
        updateDefaultPasswordBanner();
        if (authStatus.auth_enabled && !authStatus.authenticated) {
            showLogin();
        }
    }

    async function logout() {
        try {
            await nativeFetch("/api/auth/logout", {
                method: "POST",
                credentials: "same-origin",
            });
        } catch (_) {}

        authStatus.authenticated = false;
        broadcastStatus();
        updateDefaultPasswordBanner();

        if (authStatus.auth_enabled || authStatus.is_default_password) {
            showLogin();
        }
        if (typeof showToast === "function") {
            showToast("🔒 Kijelentkeztél.");
        }
    }

    function installFetchInterceptor() {
        if (window.__eaFetchAuthWrapped) return;
        window.__eaFetchAuthWrapped = true;

        window.fetch = async function (input, init) {
            const response = await nativeFetch(input, init);
            try {
                const rawUrl = typeof input === "string"
                    ? input
                    : (input && typeof input.url === "string" ? input.url : "");
                const isApi = rawUrl.startsWith("/api/") || rawUrl.includes("/api/");
                const isAuthEndpoint = rawUrl.includes("/api/auth/");

                if (response && response.status === 401 && isApi && !isAuthEndpoint) {
                    let body = null;
                    try {
                        body = await response.clone().json();
                    } catch (_) {}
                    if (body && typeof body.is_default_password === "boolean") {
                        authStatus.is_default_password = body.is_default_password;
                    }
                    authStatus.auth_enabled = true;
                    authStatus.authenticated = false;
                    broadcastStatus();
                    updateDefaultPasswordBanner();
                    showLogin();
                }
            } catch (_) {}
            return response;
        };
    }

    function getStatus() {
        return Object.assign({}, authStatus);
    }

    function init() {
        if (initialized) return;
        initialized = true;
        installFetchInterceptor();
        ensureOverlayDom();
        refreshStatus(true);
    }

    // Fetch elfogó már a lehető legkorábban aktív legyen
    installFetchInterceptor();

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }

    return {
        init,
        getStatus,
        refreshStatus,
        applyStatusUpdate,
        showLogin,
        hideLogin,
        logout,
        redirectToSecuritySettings,
    };
})();
