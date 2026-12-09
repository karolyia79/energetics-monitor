window.I18n = (() => {
    const STORAGE_KEY = "ea_ui_lang";
    const CURRENCY_STORAGE_KEY = "ea_ui_currency";
    const COOKIE_NAME = "ea_lang";
    const DEFAULT_LANG = "hu";
    const DEFAULT_CURRENCY = "Ft";

    let currentLang = DEFAULT_LANG;
    let currentCurrency = (() => {
        try {
            const saved = String(localStorage.getItem(CURRENCY_STORAGE_KEY) || "").trim();
            if (saved && saved.length <= 12) return saved;
        } catch (_) {}
        return DEFAULT_CURRENCY;
    })();
    let currentMeta = {
        code: "hu",
        name: "Hungarian",
        native_name: "Magyar",
        flag: "🇭🇺",
        locale: "hu-HU",
    };
    let availableLanguages = [
        { code: "hu", name: "Hungarian", native_name: "Magyar", flag: "🇭🇺", locale: "hu-HU" },
        { code: "en", name: "English", native_name: "English", flag: "🇬🇧", locale: "en-US" },
    ];
    let strings = {};
    let loaded = false;
    let readyResolve = null;
    const readyPromise = new Promise((resolve) => {
        readyResolve = resolve;
    });

    const nativeFetch = window.fetch.bind(window);

    function readCookie(name) {
        try {
            const parts = String(document.cookie || "").split(";");
            for (const part of parts) {
                const [k, ...rest] = part.trim().split("=");
                if (k === name) return decodeURIComponent(rest.join("="));
            }
        } catch (_) {}
        return "";
    }

    function saveLanguagePreference(code) {
        try {
            localStorage.setItem(STORAGE_KEY, code);
        } catch (_) {}
        try {
            const secureAttr = window.location.protocol === "https:" ? "; Secure" : "";
            document.cookie = `${COOKIE_NAME}=${encodeURIComponent(code)}; path=/; max-age=31536000; SameSite=Lax${secureAttr}`;
        } catch (_) {}
    }

    function detectInitialLanguage() {
        try {
            const ls = localStorage.getItem(STORAGE_KEY);
            if (ls && /^[a-zA-Z]{2,5}(?:[-_][a-zA-Z0-9]{2,8})?$/.test(ls)) {
                return ls.toLowerCase();
            }
        } catch (_) {}
        const ck = readCookie(COOKIE_NAME);
        if (ck && /^[a-zA-Z]{2,5}(?:[-_][a-zA-Z0-9]{2,8})?$/.test(ck)) {
            return ck.toLowerCase();
        }
        try {
            const navLang = String(navigator.language || "").toLowerCase();
            if (navLang.startsWith("en")) return "en";
        } catch (_) {}
        return DEFAULT_LANG;
    }

    function interpolate(template, params) {
        if (!params || typeof params !== "object") return template;
        return String(template).replace(/\{([a-zA-Z0-9_]+)\}/g, (match, key) => {
            return Object.prototype.hasOwnProperty.call(params, key) && params[key] !== undefined && params[key] !== null
                ? String(params[key])
                : match;
        });
    }

    function saveCurrencyCache(val) {
        const clean = String(val || "").trim();
        if (!clean) return;
        currentCurrency = clean;
        try {
            localStorage.setItem(CURRENCY_STORAGE_KEY, clean);
        } catch (_) {}
    }

    function t(key, params = null, fallback = null) {
        let raw = Object.prototype.hasOwnProperty.call(strings, key) ? strings[key] : null;
        if (raw === null || raw === undefined) {
            raw = fallback !== null && fallback !== undefined ? fallback : key;
        }
        let effParams = params;
        if (typeof raw === "string" && raw.indexOf("{cur}") !== -1) {
            if (!effParams || typeof effParams !== "object") {
                effParams = { cur: currentCurrency };
            } else if (!Object.prototype.hasOwnProperty.call(effParams, "cur")) {
                effParams = Object.assign({ cur: currentCurrency }, effParams);
            }
        }
        return interpolate(raw, effParams);
    }

    function syncSidebarLabels() {
        const sidebarNav = document.getElementById("ha-sidebar-nav");
        if (!sidebarNav) return;
        const map = {
            dashboard: t("nav.dashboard", null, "Dashboard"),
            entities: t("nav.entities", null, "HA Entitások"),
            "ha-publish": t("nav.ha_publish", null, "HA Publikálás"),
            analysis: t("nav.analysis", null, "Elemzés"),
            roi: t("nav.roi", null, "Megtérülés (ROI)"),
            "energy-costs": t("nav.energy_costs", null, "Energiaköltségek"),
            charts: t("nav.charts", null, "Diagramok"),
            settings: t("nav.settings", null, "Beállítások"),
            system: t("nav.system", null, "Rendszerbeállítások"),
        };
        const buttons = Array.from(sidebarNav.children);
        buttons.forEach((btn) => {
            const viewKey = String(btn.dataset.haViewKey || "").toLowerCase();
            if (!map[viewKey]) return;
            const labelEl = btn.querySelector(".ha-nav-label, .nav-label");
            if (labelEl) {
                labelEl.textContent = map[viewKey];
                return;
            }
            const plainSpan = Array.from(btn.querySelectorAll("span")).find(
                (sp) => !sp.classList.contains("ha-nav-icon") && !sp.classList.contains("hap-nav-dot")
            );
            if (plainSpan) {
                plainSpan.textContent = map[viewKey];
                return;
            }
            const textNodes = Array.from(btn.childNodes).filter((n) => n.nodeType === Node.TEXT_NODE && n.textContent.trim().length > 0);
            if (textNodes.length > 0) {
                const lastNode = textNodes[textNodes.length - 1];
                const leadingSpace = /^\s/.test(lastNode.textContent) ? " " : "";
                lastNode.textContent = leadingSpace + map[viewKey];
            }
        });
    }

    function apply(root = document) {
        if (!root || typeof root.querySelectorAll !== "function") return;

        root.querySelectorAll("[data-i18n]").forEach((el) => {
            const key = el.getAttribute("data-i18n");
            if (!key) return;
            const val = t(key, null, null);
            if (val !== key || Object.prototype.hasOwnProperty.call(strings, key)) {
                el.textContent = val;
            }
        });

        root.querySelectorAll("[data-i18n-html]").forEach((el) => {
            const key = el.getAttribute("data-i18n-html");
            if (!key) return;
            const val = t(key, null, null);
            if (val !== key || Object.prototype.hasOwnProperty.call(strings, key)) {
                el.innerHTML = val;
            }
        });

        root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
            const key = el.getAttribute("data-i18n-placeholder");
            if (!key) return;
            const val = t(key, null, null);
            if (val !== key || Object.prototype.hasOwnProperty.call(strings, key)) {
                el.setAttribute("placeholder", val);
            }
        });

        root.querySelectorAll("[data-i18n-title]").forEach((el) => {
            const key = el.getAttribute("data-i18n-title");
            if (!key) return;
            const val = t(key, null, null);
            if (val !== key || Object.prototype.hasOwnProperty.call(strings, key)) {
                el.setAttribute("title", val);
            }
        });

        root.querySelectorAll("[data-i18n-aria-label]").forEach((el) => {
            const key = el.getAttribute("data-i18n-aria-label");
            if (!key) return;
            const val = t(key, null, null);
            if (val !== key || Object.prototype.hasOwnProperty.call(strings, key)) {
                el.setAttribute("aria-label", val);
            }
        });

        if (root === document) {
            syncSidebarLabels();
        }
    }

    function broadcastChange() {
        const detail = {
            lang: currentLang,
            currency: currentCurrency,
            locale: currentMeta.locale || "hu-HU",
            meta: Object.assign({}, currentMeta),
            languages: availableLanguages.slice(),
        };
        window.__eaI18n = detail;
        try {
            window.dispatchEvent(new CustomEvent("ea-lang-changed", { detail }));
        } catch (_) {}
    }

    async function setLanguage(langCode, options = {}) {
        const silent = Boolean(options.silent);
        const persist = options.persist !== false;
        const target = String(langCode || DEFAULT_LANG).trim().toLowerCase();

        try {
            const res = await nativeFetch(`/api/i18n/${encodeURIComponent(target)}?_t=${Date.now()}`, {
                cache: "no-store",
            });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();

            currentLang = data.lang || target || DEFAULT_LANG;
            if (data.meta && typeof data.meta === "object") {
                currentMeta = Object.assign({}, currentMeta, data.meta);
            }
            if (Array.isArray(data.available) && data.available.length > 0) {
                availableLanguages = data.available;
            }
            if (data.strings && typeof data.strings === "object") {
                strings = data.strings;
            }
            if (typeof data.currency === "string" && data.currency.trim()) {
                saveCurrencyCache(data.currency.trim());
            }
            loaded = true;

            document.documentElement.setAttribute("lang", currentLang);
            if (persist) {
                saveLanguagePreference(currentLang);
            }

            apply(document);
            broadcastChange();

            if (!silent && typeof showToast === "function") {
                showToast(
                    t("system.language.toast_changed", { name: currentMeta.native_name || currentLang }, `🌐 ${currentMeta.native_name || currentLang}`)
                );
            }
        } catch (err) {
            console.error("i18n betöltési hiba:", err);
            loaded = true;
            broadcastChange();
        }
        return currentLang;
    }

    function getLang() {
        return currentLang;
    }

    function getCurrency() {
        return currentCurrency || DEFAULT_CURRENCY;
    }

    async function setCurrency(rawVal, options = {}) {
        const silent = Boolean(options.silent);
        const cleaned = String(rawVal || "").trim();
        if (!cleaned) {
            throw new Error(t("system.currency.err_empty", null, "Add meg a pénznem jelölését!"));
        }
        const res = await nativeFetch("/api/i18n/currency", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ currency: cleaned }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(data.detail || `HTTP ${res.status}`);
        }
        const saved = String(data.currency || cleaned).trim() || DEFAULT_CURRENCY;
        saveCurrencyCache(saved);
        apply(document);
        broadcastChange();
        if (!silent && typeof showToast === "function") {
            showToast(data.message || t("system.currency.toast_saved", { cur: saved }, `💱 ${saved}`));
        }
        return saved;
    }

    function getLocale() {
        return (currentMeta && currentMeta.locale) || (currentLang === "en" ? "en-US" : "hu-HU");
    }

    function getMeta() {
        return Object.assign({}, currentMeta);
    }

    function getLanguages() {
        return availableLanguages.slice();
    }

    function isLoaded() {
        return loaded;
    }

    function formatNumber(val, opts = {}) {
        const num = Number(val || 0);
        try {
            return num.toLocaleString(getLocale(), opts);
        } catch (_) {
            return String(num);
        }
    }

    // Azonnali indítás már a <head> végrehajtásakor
    currentLang = detectInitialLanguage();
    document.documentElement.setAttribute("lang", currentLang);

    const initBoot = async () => {
        await setLanguage(currentLang, { silent: true, persist: false });
        if (typeof readyResolve === "function") {
            readyResolve(currentLang);
            readyResolve = null;
        }
    };

    initBoot();

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => {
            apply(document);
            // A ha_layout.js esetleges késleltetett sidebar felépítése után is szinkronizál
            setTimeout(() => apply(document), 250);
            setTimeout(() => syncSidebarLabels(), 700);
        });
    } else {
        setTimeout(() => apply(document), 120);
    }

    return {
        t,
        apply,
        setLanguage,
        getLang,
        getCurrency,
        setCurrency,
        getLocale,
        getMeta,
        getLanguages,
        isLoaded,
        formatNumber,
        syncSidebarLabels,
        ready: readyPromise,
    };
})();

window.t = function (key, params = null, fallback = null) {
    if (window.I18n && typeof window.I18n.t === "function") {
        return window.I18n.t(key, params, fallback);
    }
    return fallback !== null && fallback !== undefined ? fallback : key;
};

window.getUiCurrency = function () {
    if (window.I18n && typeof window.I18n.getCurrency === "function") {
        return window.I18n.getCurrency();
    }
    return "Ft";
};
