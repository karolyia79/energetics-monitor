window.AuthOverlayModule = (() => {
    const OVERLAY_ID = "ea-auth-overlay";
    const STYLE_ID = "ea-auth-overlay-styles";
    const BANNER_ID = "ea-default-pw-banner";
    const RECOVERY_MODAL_ID = "ea-recovery-key-modal";

    let initialized = false;
    let overlayEl = null;
    let bannerEl = null;
    let wasLocked = false;
    let redirectDoneOnLoad = false;
    let currentViewMode = "login"; // "login" | "setup" | "recover"
    let recoveryModalResolve = null;

    let authStatus = {
        auth_enabled: true,
        authenticated: false,
        setup_required: false,
        is_default_password: false,
        has_recovery_key: false,
        username: "",
        terminal_enabled: false,
        terminal_mode: "off",
        terminal_remaining_sec: 0,
        terminal_timeout_sec: 600,
        terminal_can_unlock: false,
        terminal_db_enabled: false,
        terminal_env_override: false,
        updated_at: "",
    };

    const nativeFetch = window.fetch.bind(window);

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

    function ensureStyles() {
        if (document.getElementById(STYLE_ID)) return;
        const style = document.createElement("style");
        style.id = STYLE_ID;
        style.textContent = `
            body.ea-auth-locked {
                overflow: hidden !important;
            }
            body.ea-auth-locked > *:not(#${OVERLAY_ID}):not(#${RECOVERY_MODAL_ID}):not(#toast):not(script):not(style) {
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
                background: rgba(9, 13, 22, 0.68);
                backdrop-filter: blur(8px);
                -webkit-backdrop-filter: blur(8px);
            }
            #${OVERLAY_ID}.ea-open {
                display: flex;
            }
            .ea-auth-card {
                width: 100%;
                max-width: 430px;
                background: var(--card, #1c232d);
                border: 1px solid var(--border, #2d3748);
                border-radius: 14px;
                padding: 24px 24px 22px 24px;
                box-shadow: 0 22px 60px rgba(0, 0, 0, 0.58);
                color: var(--text, #e2e8f0);
            }
            .ea-auth-header-row {
                display: flex;
                align-items: flex-start;
                justify-content: space-between;
                gap: 10px;
                margin-bottom: 6px;
            }
            .ea-auth-brand {
                display: flex;
                align-items: center;
                gap: 10px;
                min-width: 0;
            }
            .ea-auth-lang-select {
                background: var(--bg, #11161d);
                border: 1px solid var(--border, #2d3748);
                color: var(--text, #e2e8f0);
                border-radius: 7px;
                padding: 5px 8px;
                font-size: 0.78rem;
                font-weight: 600;
                cursor: pointer;
                flex-shrink: 0;
            }
            .ea-auth-lang-select:focus {
                outline: none;
                border-color: var(--accent, #0ea5e9);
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
                flex-shrink: 0;
            }
            .ea-auth-title {
                margin: 0;
                font-size: 1.18rem;
                font-weight: 700;
                color: var(--text, #e2e8f0);
            }
            .ea-auth-subtitle {
                margin: 2px 0 0 0;
                font-size: 0.8rem;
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
            .ea-auth-hint-info {
                background: rgba(14, 165, 233, 0.13);
                border-color: rgba(14, 165, 233, 0.42);
                color: #7dd3fc;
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
            .ea-auth-link-row {
                margin-top: 12px;
                text-align: center;
            }
            .ea-auth-link-btn {
                background: none;
                border: none;
                color: var(--accent, #38bdf8);
                font-size: 0.8rem;
                cursor: pointer;
                padding: 4px 6px;
                text-decoration: underline;
            }
            .ea-auth-link-btn:hover {
                opacity: 0.85;
            }
            #${RECOVERY_MODAL_ID} {
                position: fixed;
                inset: 0;
                z-index: 10300;
                display: none;
                align-items: center;
                justify-content: center;
                padding: 18px;
                background: rgba(9, 13, 22, 0.82);
                backdrop-filter: blur(7px);
                -webkit-backdrop-filter: blur(7px);
            }
            #${RECOVERY_MODAL_ID}.ea-open {
                display: flex;
            }
            .ea-rec-key-box {
                font-family: 'Cascadia Code', 'Consolas', monospace;
                font-size: 1.12rem;
                font-weight: 700;
                letter-spacing: 1px;
                text-align: center;
                padding: 14px 12px;
                margin: 12px 0;
                border-radius: 8px;
                background: #0a0e14;
                border: 1px solid rgba(14, 165, 233, 0.5);
                color: #38bdf8;
                user-select: all;
                word-break: break-all;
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

    function populateAuthLanguageSelector() {
        const sel = document.getElementById("ea-auth-lang-select");
        if (!sel) return;
        const langs = (window.I18n && typeof window.I18n.getLanguages === "function")
            ? window.I18n.getLanguages()
            : [
                { code: "hu", native_name: "Magyar", flag: "🇭🇺" },
                { code: "en", native_name: "English", flag: "🇬🇧" },
            ];
        const cur = (window.I18n && typeof window.I18n.getLang === "function")
            ? window.I18n.getLang()
            : "hu";

        sel.innerHTML = langs.map((l) => {
            const selected = l.code === cur ? " selected" : "";
            return `<option value="${esc(l.code)}"${selected}>${esc(l.flag || "🌐")} ${esc(l.native_name || l.code.toUpperCase())}</option>`;
        }).join("");
        sel.value = cur;
        sel.title = tr("auth.lang_label", null, "Nyelv");
        sel.setAttribute("aria-label", tr("auth.lang_label", null, "Nyelv"));
    }

    function applyOverlayTranslations() {
        populateAuthLanguageSelector();
        if (window.I18n && typeof window.I18n.apply === "function") {
            if (overlayEl) window.I18n.apply(overlayEl);
            if (bannerEl) window.I18n.apply(bannerEl);
            const recModal = document.getElementById(RECOVERY_MODAL_ID);
            if (recModal) window.I18n.apply(recModal);
        }
        const subEl = document.getElementById("ea-auth-subtitle");
        if (subEl) {
            if (currentViewMode === "setup") {
                subEl.textContent = tr("auth.subtitle.setup", null, "Első indítás — admin fiók inicializálása");
            } else if (currentViewMode === "recover") {
                subEl.textContent = tr("auth.subtitle.recover", null, "Jelszó visszaállítása helyreállító kulccsal");
            } else {
                subEl.textContent = tr("auth.subtitle.login", null, "Bejelentkezés a vezérlőpulthoz");
            }
        }
    }

    function ensureRecoveryModalDom() {
        ensureStyles();
        let modal = document.getElementById(RECOVERY_MODAL_ID);
        if (modal) return modal;

        modal = document.createElement("div");
        modal.id = RECOVERY_MODAL_ID;
        modal.setAttribute("role", "dialog");
        modal.setAttribute("aria-modal", "true");
        modal.innerHTML = `
            <div class="ea-auth-card" style="max-width:460px;">
                <h3 id="ea-rec-modal-title" style="margin:0 0 6px 0; font-size:1.1rem; color:var(--text, #e2e8f0);" data-i18n="auth.recovery_modal.title">🔑 Egyszer használatos helyreállító kulcs</h3>
                <p id="ea-rec-modal-sub" style="margin:0 0 10px 0; font-size:0.82rem; color:var(--muted, #94a3b8); line-height:1.45;" data-i18n-html="auth.recovery_modal.sub_default_html">
                    Mentsd el biztonságos helyre (pl. jelszókezelőbe vagy papírra)! Ezzel a kulccsal e-mail nélkül, offline visszaállíthatod az elfelejtett jelszavad. <strong>Ez a kulcs csak most látható!</strong>
                </p>
                <div id="ea-rec-key-value" class="ea-rec-key-box"></div>
                <div style="display:flex; gap:8px; margin-bottom:14px;">
                    <button type="button" id="ea-rec-copy-btn" class="btn btn-secondary" style="flex:1;" data-i18n="auth.recovery_modal.copy_btn">📋 Másolás vágólapra</button>
                </div>
                <label style="display:flex; align-items:flex-start; gap:8px; font-size:0.82rem; color:var(--text, #e2e8f0); cursor:pointer; user-select:none; margin-bottom:14px;">
                    <input type="checkbox" id="ea-rec-saved-chk" style="margin-top:3px; width:auto;">
                    <span data-i18n="auth.recovery_modal.saved_chk">Elmentettem a helyreállító kulcsot biztonságos helyre.</span>
                </label>
                <button type="button" id="ea-rec-close-btn" class="btn ea-auth-submit" style="margin-top:0;" disabled data-i18n="auth.recovery_modal.continue_btn">
                    ✅ Tovább az alkalmazásba
                </button>
            </div>
        `;
        document.body.appendChild(modal);

        const copyBtn = modal.querySelector("#ea-rec-copy-btn");
        const chk = modal.querySelector("#ea-rec-saved-chk");
        const closeBtn = modal.querySelector("#ea-rec-close-btn");

        if (copyBtn) {
            copyBtn.addEventListener("click", async () => {
                const keyText = (document.getElementById("ea-rec-key-value")?.textContent || "").trim();
                if (!keyText) return;
                try {
                    await navigator.clipboard.writeText(keyText);
                    copyBtn.textContent = tr("auth.recovery_modal.copied", null, "✅ Másolva!");
                    setTimeout(() => {
                        copyBtn.textContent = tr("auth.recovery_modal.copy_btn", null, "📋 Másolás vágólapra");
                    }, 1800);
                } catch (_) {
                    if (typeof showToast === "function") {
                        showToast(tr("auth.recovery_modal.copy_manual", null, "Jelöld ki és másold ki kézzel a kulcsot!"));
                    }
                }
            });
        }
        if (chk && closeBtn) {
            chk.addEventListener("change", () => {
                closeBtn.disabled = !chk.checked;
            });
        }
        if (closeBtn) {
            closeBtn.addEventListener("click", () => {
                modal.classList.remove("ea-open");
                if (typeof recoveryModalResolve === "function") {
                    const fn = recoveryModalResolve;
                    recoveryModalResolve = null;
                    fn();
                }
            });
        }
        if (window.I18n && typeof window.I18n.apply === "function") {
            window.I18n.apply(modal);
        }
        return modal;
    }

    function showRecoveryKeyModal(recoveryKey, title = "", subtitle = "") {
        return new Promise((resolve) => {
            if (!recoveryKey) {
                resolve();
                return;
            }
            const modal = ensureRecoveryModalDom();
            const titleEl = modal.querySelector("#ea-rec-modal-title");
            const subEl = modal.querySelector("#ea-rec-modal-sub");
            const valEl = modal.querySelector("#ea-rec-key-value");
            const chk = modal.querySelector("#ea-rec-saved-chk");
            const closeBtn = modal.querySelector("#ea-rec-close-btn");

            if (titleEl) {
                titleEl.textContent = title || tr("auth.recovery_modal.title", null, "🔑 Egyszer használatos helyreállító kulcs");
            }
            if (subEl) {
                subEl.innerHTML = subtitle || tr("auth.recovery_modal.sub_default_html", null, "Mentsd el biztonságos helyre!");
            }
            if (valEl) valEl.textContent = recoveryKey;
            if (chk) chk.checked = false;
            if (closeBtn) {
                closeBtn.disabled = true;
                closeBtn.textContent = tr("auth.recovery_modal.continue_btn", null, "✅ Tovább az alkalmazásba");
            }

            recoveryModalResolve = resolve;
            modal.classList.add("ea-open");
        });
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
                    <div class="ea-auth-header-row">
                        <div class="ea-auth-brand">
                            <span class="ea-auth-brand-icon">⚡</span>
                            <div>
                                <h2 id="ea-auth-dialog-title" class="ea-auth-title" data-i18n="auth.title">Energetics Monitor</h2>
                                <p id="ea-auth-subtitle" class="ea-auth-subtitle" data-i18n="auth.subtitle.login">Bejelentkezés a vezérlőpulthoz</p>
                            </div>
                        </div>
                        <select id="ea-auth-lang-select" class="ea-auth-lang-select" aria-label="Language" title="Language"></select>
                    </div>

                    <div id="ea-auth-default-hint" class="ea-auth-hint" style="display:none;" data-i18n-html="auth.hint.default_pw_html">
                        🔐 <strong>Régi alapértelmezett jelszó aktív:</strong><br>
                        Felhasználónév: <code>admin</code> &nbsp;|&nbsp; Jelszó: <code>admin1234</code><br>
                        Belépés után a <strong>Rendszerbeállítások → Általános</strong> fülön cseréld le egyedi jelszóra!
                    </div>

                    <div id="ea-auth-setup-hint" class="ea-auth-hint ea-auth-hint-info" style="display:none;" data-i18n-html="auth.hint.setup_html">
                        🛡️ <strong>Első indítás — Admin fiók létrehozása</strong><br>
                        Nincs gyenge alapértelmezett jelszó. Adj meg egy egyedi felhasználónevet és legalább 8 karakteres jelszót! Mentés után kapsz egy egyszer használatos offline helyreállító kulcsot is.
                    </div>

                    <div id="ea-auth-recover-hint" class="ea-auth-hint ea-auth-hint-info" style="display:none;" data-i18n-html="auth.hint.recover_html">
                        🔑 <strong>Offline jelszó-visszaállítás</strong><br>
                        Add meg a mentett helyreállító kulcsodat (<code>EM-XXXX-...</code>) és az új jelszót. Ha nincs meg a kulcs, a szerveren SSH-n futtasd: <code>./venv/bin/python -m web_ui.reset_password</code>
                    </div>

                    <!-- 1. BEJELENTKEZÉS -->
                    <form id="ea-auth-login-form" autocomplete="on">
                        <div class="ea-auth-field">
                            <label for="ea-auth-username" data-i18n="auth.field.username">Felhasználónév</label>
                            <input type="text" id="ea-auth-username" name="username" autocomplete="username" placeholder="admin" required>
                        </div>
                        <div class="ea-auth-field">
                            <label for="ea-auth-password" data-i18n="auth.field.password">Jelszó</label>
                            <div class="ea-auth-pw-wrap">
                                <input type="password" id="ea-auth-password" name="password" autocomplete="current-password" placeholder="Add meg a jelszót..." data-i18n-placeholder="auth.placeholder.password" required>
                                <button type="button" id="ea-auth-eye-btn" class="ea-auth-eye-btn" title="Jelszó megjelenítése / elrejtése" data-i18n-title="auth.toggle_pw_visibility" data-i18n-aria-label="auth.toggle_pw_visibility" aria-label="Jelszó megjelenítése">👁️</button>
                            </div>
                        </div>

                        <div id="ea-auth-error" class="ea-auth-error"></div>

                        <button type="submit" id="ea-auth-submit-btn" class="btn ea-auth-submit" data-i18n="auth.btn.login">
                            🔓 Belépés
                        </button>
                        <div class="ea-auth-link-row">
                            <button type="button" id="ea-auth-goto-recover-btn" class="ea-auth-link-btn" data-i18n="auth.btn.forgot_pw">🔑 Elfelejtett jelszó (helyreállító kulccsal)</button>
                        </div>
                    </form>

                    <!-- 2. ELSŐ INDÍTÁS (SETUP) -->
                    <form id="ea-auth-setup-form" style="display:none;" autocomplete="off">
                        <div class="ea-auth-field">
                            <label for="ea-setup-username" data-i18n="auth.field.admin_username">Admin felhasználónév</label>
                            <input type="text" id="ea-setup-username" value="admin" minlength="3" maxlength="40" required>
                        </div>
                        <div class="ea-auth-field">
                            <label for="ea-setup-pw1" data-i18n="auth.field.new_password">Új jelszó (min. 8 karakter)</label>
                            <input type="password" id="ea-setup-pw1" autocomplete="new-password" minlength="8" placeholder="Erős egyedi jelszó..." data-i18n-placeholder="auth.placeholder.new_password" required>
                        </div>
                        <div class="ea-auth-field">
                            <label for="ea-setup-pw2" data-i18n="auth.field.confirm_password">Új jelszó megerősítése</label>
                            <input type="password" id="ea-setup-pw2" autocomplete="new-password" minlength="8" placeholder="Jelszó újra..." data-i18n-placeholder="auth.placeholder.confirm_password" required>
                        </div>

                        <div id="ea-setup-error" class="ea-auth-error"></div>

                        <button type="submit" id="ea-setup-submit-btn" class="btn ea-auth-submit" data-i18n="auth.btn.create_admin">
                            🛡️ Admin fiók létrehozása és belépés
                        </button>
                    </form>

                    <!-- 3. JELSZÓ-VISSZAÁLLÍTÁS HELYREÁLLÍTÓ KULCCSAL -->
                    <form id="ea-auth-recover-form" style="display:none;" autocomplete="off">
                        <div class="ea-auth-field">
                            <label for="ea-rec-username" data-i18n="auth.field.username">Felhasználónév</label>
                            <input type="text" id="ea-rec-username" placeholder="admin" required>
                        </div>
                        <div class="ea-auth-field">
                            <label for="ea-rec-key" data-i18n="auth.field.recovery_key">Helyreállító kulcs</label>
                            <input type="text" id="ea-rec-key" placeholder="EM-XXXX-XXXX-XXXX-XXXX" data-i18n-placeholder="auth.placeholder.recovery_key" style="font-family:monospace; text-transform:uppercase;" required>
                        </div>
                        <div class="ea-auth-field">
                            <label for="ea-rec-pw1" data-i18n="auth.field.new_password">Új jelszó (min. 8 karakter)</label>
                            <input type="password" id="ea-rec-pw1" autocomplete="new-password" minlength="8" placeholder="Új egyedi jelszó..." data-i18n-placeholder="auth.placeholder.new_password" required>
                        </div>
                        <div class="ea-auth-field">
                            <label for="ea-rec-pw2" data-i18n="auth.field.confirm_password">Új jelszó megerősítése</label>
                            <input type="password" id="ea-rec-pw2" autocomplete="new-password" minlength="8" placeholder="Új jelszó újra..." data-i18n-placeholder="auth.placeholder.confirm_password" required>
                        </div>

                        <div id="ea-rec-error" class="ea-auth-error"></div>

                        <button type="submit" id="ea-rec-submit-btn" class="btn ea-auth-submit" data-i18n="auth.btn.recover">
                            🔑 Jelszó visszaállítása
                        </button>
                        <div class="ea-auth-link-row">
                            <button type="button" id="ea-auth-back-login-btn" class="ea-auth-link-btn" data-i18n="auth.btn.back_login">← Vissza a bejelentkezéshez</button>
                        </div>
                    </form>
                </div>
            `;
            document.body.appendChild(overlayEl);

            const langSel = document.getElementById("ea-auth-lang-select");
            if (langSel) {
                langSel.addEventListener("change", () => {
                    if (window.I18n && typeof window.I18n.setLanguage === "function") {
                        window.I18n.setLanguage(langSel.value, { silent: true });
                    }
                });
            }

            const loginForm = document.getElementById("ea-auth-login-form");
            if (loginForm) loginForm.addEventListener("submit", handleLoginSubmit);

            const setupForm = document.getElementById("ea-auth-setup-form");
            if (setupForm) setupForm.addEventListener("submit", handleSetupSubmit);

            const recForm = document.getElementById("ea-auth-recover-form");
            if (recForm) recForm.addEventListener("submit", handleRecoverSubmit);

            const gotoRec = document.getElementById("ea-auth-goto-recover-btn");
            if (gotoRec) gotoRec.addEventListener("click", () => setOverlayViewMode("recover"));

            const backLogin = document.getElementById("ea-auth-back-login-btn");
            if (backLogin) backLogin.addEventListener("click", () => setOverlayViewMode("login"));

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
                <span data-i18n-html="auth.banner.default_pw_html">⚠️ Az alapértelmezett jelszó (<code>admin1234</code>) van használatban! A biztonsági kapcsolók feloldásához változtasd meg a jelszót a <strong>Rendszerbeállítások → Általános</strong> fülön.</span>
                <button type="button" class="btn btn-warning" style="padding:5px 12px; font-size:0.8rem;" onclick="AuthOverlayModule.redirectToSecuritySettings()" data-i18n="auth.banner.change_pw_btn">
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

        applyOverlayTranslations();
    }

    function setOverlayViewMode(mode) {
        currentViewMode = mode;
        const subEl = document.getElementById("ea-auth-subtitle");
        const loginForm = document.getElementById("ea-auth-login-form");
        const setupForm = document.getElementById("ea-auth-setup-form");
        const recForm = document.getElementById("ea-auth-recover-form");
        const defHint = document.getElementById("ea-auth-default-hint");
        const setupHint = document.getElementById("ea-auth-setup-hint");
        const recHint = document.getElementById("ea-auth-recover-hint");

        if (loginForm) loginForm.style.display = mode === "login" ? "block" : "none";
        if (setupForm) setupForm.style.display = mode === "setup" ? "block" : "none";
        if (recForm) recForm.style.display = mode === "recover" ? "block" : "none";

        if (defHint) defHint.style.display = (mode === "login" && authStatus.is_default_password && !authStatus.setup_required) ? "block" : "none";
        if (setupHint) setupHint.style.display = mode === "setup" ? "block" : "none";
        if (recHint) recHint.style.display = mode === "recover" ? "block" : "none";

        if (subEl) {
            if (mode === "setup") subEl.textContent = tr("auth.subtitle.setup", null, "Első indítás — admin fiók inicializálása");
            else if (mode === "recover") subEl.textContent = tr("auth.subtitle.recover", null, "Jelszó visszaállítása helyreállító kulccsal");
            else subEl.textContent = tr("auth.subtitle.login", null, "Bejelentkezés a vezérlőpulthoz");
        }

        ["ea-auth-error", "ea-setup-error", "ea-rec-error"].forEach((id) => {
            const el = document.getElementById(id);
            if (el) { el.style.display = "none"; el.textContent = ""; }
        });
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
        const show = Boolean(authStatus.authenticated && authStatus.is_default_password && !authStatus.setup_required);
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

        const mode = authStatus.setup_required ? "setup" : "login";
        setOverlayViewMode(mode);
        applyOverlayTranslations();

        if (mode === "login") {
            const userInp = document.getElementById("ea-auth-username");
            const pwInp = document.getElementById("ea-auth-password");
            if (userInp && !userInp.value && authStatus.is_default_password) {
                userInp.value = "admin";
            }
            const errEl = document.getElementById("ea-auth-error");
            if (errEl && errorMsg) {
                errEl.textContent = errorMsg;
                errEl.style.display = "block";
            }
            setTimeout(() => {
                if (userInp && !userInp.value) userInp.focus();
                else if (pwInp) pwInp.focus();
            }, 60);
        } else {
            setTimeout(() => {
                const p1 = document.getElementById("ea-setup-pw1");
                if (p1) p1.focus();
            }, 60);
        }
    }

    function hideLogin() {
        document.body.classList.remove("ea-auth-locked");
        if (overlayEl) {
            overlayEl.classList.remove("ea-open");
        }
        ["ea-auth-password", "ea-setup-pw1", "ea-setup-pw2", "ea-rec-key", "ea-rec-pw1", "ea-rec-pw2"].forEach((id) => {
            const inp = document.getElementById(id);
            if (inp) inp.value = "";
        });
        ["ea-auth-error", "ea-setup-error", "ea-rec-error"].forEach((id) => {
            const el = document.getElementById(id);
            if (el) { el.textContent = ""; el.style.display = "none"; }
        });
    }

    function activateSidebarSystemButton() {
        const sidebarNav = document.getElementById("ha-sidebar-nav");
        if (!sidebarNav) return;
        const buttons = Array.from(sidebarNav.children);
        const sysBtn = buttons.find((b) => {
            const k = (b.dataset.haViewKey || "").toLowerCase();
            const txt = (b.textContent || "").toLowerCase();
            return k === "system" || txt.includes("rendszerbeállítás") || txt.includes("system settings");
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
            if (secCard) secCard.scrollIntoView({ behavior: "smooth", block: "start" });
            const curPwInp = document.getElementById("sys-sec-cur-pw");
            if (curPwInp) curPwInp.focus();
        }, 260);
    }

    function completeUnlockReload() {
        const shouldReloadData = wasLocked;
        wasLocked = false;
        if (typeof window.initAll === "function" && shouldReloadData) {
            try { window.initAll(); } catch (_) {}
        }
        if (shouldReloadData) {
            if (typeof window.switchTopNav === "function") {
                window.switchTopNav("dashboard");
            } else if (window.DashboardShell && typeof window.DashboardShell.init === "function") {
                window.DashboardShell.init();
            }
        }
    }

    async function handleSetupSubmit(ev) {
        ev.preventDefault();
        const userInp = document.getElementById("ea-setup-username");
        const pw1Inp = document.getElementById("ea-setup-pw1");
        const pw2Inp = document.getElementById("ea-setup-pw2");
        const errEl = document.getElementById("ea-setup-error");
        const btn = document.getElementById("ea-setup-submit-btn");

        const showErr = (m) => {
            if (errEl) { errEl.textContent = m; errEl.style.display = "block"; }
        };

        const username = (userInp ? userInp.value : "").trim();
        const pw1 = pw1Inp ? pw1Inp.value : "";
        const pw2 = pw2Inp ? pw2Inp.value : "";

        if (username.length < 3 || username.length > 40) return showErr(tr("auth.err.username_len", null, "A felhasználónév hossza 3 és 40 karakter között legyen."));
        if (pw1.length < 8) return showErr(tr("auth.err.pw_min_len", null, "A jelszó legalább 8 karakter hosszú legyen."));
        if (pw1 === "admin1234") return showErr(tr("auth.err.pw_default_forbidden", null, "A jelszó nem lehet 'admin1234'."));
        if (pw1 !== pw2) return showErr(tr("auth.err.pw_mismatch", null, "A két jelszó nem egyezik."));

        if (errEl) errEl.style.display = "none";
        if (btn) { btn.disabled = true; btn.textContent = tr("auth.btn.creating_admin", null, "⏳ Fiók létrehozása..."); }

        try {
            const res = await nativeFetch("/api/auth/setup", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ username, password: pw1 }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                showErr(data.detail || tr("auth.err.setup_failed", null, "Nem sikerült létrehozni az admin fiókot."));
                return;
            }

            await refreshStatus(false);
            hideLogin();
            updateDefaultPasswordBanner();

            if (data.recovery_key) {
                await showRecoveryKeyModal(
                    data.recovery_key,
                    tr("auth.recovery_modal.title_setup", null, "🔑 Mentsd el a helyreállító kulcsodat!"),
                    tr("auth.recovery_modal.sub_setup_html", null, "Az admin fiók elkészült. Mentsd el ezt az egyszer használatos kulcsot!")
                );
            }
            if (typeof showToast === "function") {
                showToast(tr("auth.toast.setup_ok", { username: esc(username) }, `✅ Admin fiók létrehozva (${esc(username)}).`));
            }
            completeUnlockReload();
        } catch (_) {
            showErr(tr("common.server_connect_error", null, "Nem sikerült kapcsolódni a szerverhez."));
        } finally {
            if (btn) { btn.disabled = false; btn.textContent = tr("auth.btn.create_admin", null, "🛡️ Admin fiók létrehozása és belépés"); }
        }
    }

    async function handleRecoverSubmit(ev) {
        ev.preventDefault();
        const userInp = document.getElementById("ea-rec-username");
        const keyInp = document.getElementById("ea-rec-key");
        const pw1Inp = document.getElementById("ea-rec-pw1");
        const pw2Inp = document.getElementById("ea-rec-pw2");
        const errEl = document.getElementById("ea-rec-error");
        const btn = document.getElementById("ea-rec-submit-btn");

        const showErr = (m) => {
            if (errEl) { errEl.textContent = m; errEl.style.display = "block"; }
        };

        const username = (userInp ? userInp.value : "").trim();
        const recKey = (keyInp ? keyInp.value : "").trim();
        const pw1 = pw1Inp ? pw1Inp.value : "";
        const pw2 = pw2Inp ? pw2Inp.value : "";

        if (!username || !recKey) return showErr(tr("auth.err.missing_recovery", null, "Add meg a felhasználónevet és a helyreállító kulcsot!"));
        if (pw1.length < 8) return showErr(tr("auth.err.pw_min_len", null, "Az új jelszó legalább 8 karakter hosszú legyen."));
        if (pw1 === "admin1234") return showErr(tr("auth.err.pw_default_forbidden", null, "Az új jelszó nem lehet 'admin1234'."));
        if (pw1 !== pw2) return showErr(tr("auth.err.pw_mismatch", null, "Az új jelszó és a megerősítés nem egyezik."));

        if (errEl) errEl.style.display = "none";
        if (btn) { btn.disabled = true; btn.textContent = tr("common.checking", null, "⏳ Ellenőrzés..."); }

        try {
            const res = await nativeFetch("/api/auth/recover", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ username, recovery_key: recKey, new_password: pw1 }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                showErr(data.detail || tr("auth.err.recover_failed", null, "Hibás adatok vagy helyreállító kulcs."));
                return;
            }

            await refreshStatus(false);
            hideLogin();
            updateDefaultPasswordBanner();

            if (data.recovery_key) {
                await showRecoveryKeyModal(
                    data.recovery_key,
                    tr("auth.recovery_modal.title_recover", null, "🔑 Új helyreállító kulcs generálva"),
                    tr("auth.recovery_modal.sub_recover_html", null, "A jelszavad visszaállítva, a régi kulcs érvénytelenné vált. Mentsd el az újat!")
                );
            }
            if (typeof showToast === "function") {
                showToast(tr("auth.toast.recover_ok", null, "✅ Jelszó visszaállítva!"));
            }
            completeUnlockReload();
        } catch (_) {
            showErr(tr("common.server_connect_error", null, "Nem sikerült kapcsolódni a szerverhez."));
        } finally {
            if (btn) { btn.disabled = false; btn.textContent = tr("auth.btn.recover", null, "🔑 Jelszó visszaállítása"); }
        }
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
                errEl.textContent = tr("auth.err.missing_creds", null, "Add meg a felhasználónevet és a jelszót!");
                errEl.style.display = "block";
            }
            return;
        }

        if (btn) {
            btn.disabled = true;
            btn.textContent = tr("auth.btn.logging_in", null, "⏳ Bejelentkezés...");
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
                    errEl.textContent = data.detail || tr("auth.err.invalid_creds", null, "Hibás felhasználónév vagy jelszó.");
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
            if (mustChange) {
                const shouldReloadData = wasLocked;
                wasLocked = false;
                if (typeof window.initAll === "function" && shouldReloadData) {
                    try { window.initAll(); } catch (_) {}
                }
                if (typeof showToast === "function") {
                    showToast(tr("auth.toast.must_change", null, "⚠️ Alapértelmezett jelszó aktív — kérjük változtasd meg!"));
                }
                redirectToSecuritySettings();
            } else {
                if (typeof showToast === "function") {
                    showToast(tr("auth.toast.login_ok", { username: esc(authStatus.username || username) }, `✅ Sikeres bejelentkezés (${esc(authStatus.username || username)}).`));
                }
                completeUnlockReload();
            }
        } catch (_) {
            if (errEl) {
                errEl.textContent = tr("common.server_connect_error", null, "Nem sikerült kapcsolódni a szerverhez.");
                errEl.style.display = "block";
            }
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = tr("auth.btn.login", null, "🔓 Belépés");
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
                if (authStatus.setup_required || (authStatus.auth_enabled && !authStatus.authenticated)) {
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
        if (authStatus.setup_required || (authStatus.auth_enabled && !authStatus.authenticated)) {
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
        authStatus.terminal_enabled = false;
        authStatus.terminal_mode = "off";
        authStatus.terminal_remaining_sec = 0;
        broadcastStatus();
        updateDefaultPasswordBanner();

        if (authStatus.auth_enabled || authStatus.is_default_password || authStatus.setup_required) {
            showLogin();
        }
        if (typeof showToast === "function") {
            showToast(tr("auth.toast.logged_out", null, "🔒 Kijelentkeztél."));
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
                const isAuthEndpoint = rawUrl.includes("/api/auth/") || rawUrl.includes("/api/i18n/");

                if (response && response.status === 401 && isApi && !isAuthEndpoint) {
                    let body = null;
                    try {
                        body = await response.clone().json();
                    } catch (_) {}
                    if (body && typeof body.setup_required === "boolean") {
                        authStatus.setup_required = body.setup_required;
                    }
                    if (body && typeof body.is_default_password === "boolean") {
                        authStatus.is_default_password = body.is_default_password;
                    }
                    authStatus.auth_enabled = true;
                    authStatus.authenticated = false;
                    authStatus.terminal_enabled = false;
                    authStatus.terminal_remaining_sec = 0;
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
        window.addEventListener("ea-lang-changed", () => {
            applyOverlayTranslations();
        });
        refreshStatus(true);
    }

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
        showRecoveryKeyModal,
    };
})();
