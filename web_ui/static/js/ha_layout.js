window.HaLayout = (() => {
    const STORAGE_KEY = "ea_ha_sidebar_collapsed";
    const UPDATE_POLL_MS = 15 * 60 * 1000; // 15 perc
    const HEADER_POLL_MS = 5 * 60 * 1000;  // 5 perc (fejléc + diktálás)
    let initialized = false;
    let navButtons = [];
    let updateBannerEl = null;
    let updatePollTimer = null;
    let latestUpdateData = null;
    let dictationBannerEl = null;
    let headerPollTimer = null;
    let latestDictationData = null;
    let latestHeaderData = null;
    let clockTimer = null;

    const ICONS = {
        menu: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>`,
        bolt: `<svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor"><path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"/></svg>`,
        dashboard: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>`,
        entities: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><circle cx="4" cy="6" r="1.5"/><circle cx="4" cy="12" r="1.5"/><circle cx="4" cy="18" r="1.5"/></svg>`,
        publish: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9"/><path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5"/><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5"/><path d="M19.1 4.9C23 8.8 23 15.1 19.1 19"/></svg>`,
        settings: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>`,
        system: `<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l-.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`,
        update: `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5"/><polyline points="5 12 12 5 19 12"/></svg>`,
        tag: `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><line x1="7" y1="7" x2="7.01" y2="7"/></svg>`,
        dictation: `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>`,
        logout: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>`,
        collapse: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"/></svg>`,
    };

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

    function fmtHuNum(val, digits = 1) {
        const n = Number(val);
        if (!Number.isFinite(n)) return "0";
        return n.toLocaleString(getUiLocale(), {
            minimumFractionDigits: digits,
            maximumFractionDigits: digits,
        });
    }

    function formatReleaseDate(isoStr, includeTime = false) {
        if (!isoStr) return "";
        const d = new Date(isoStr);
        if (Number.isNaN(d.getTime())) {
            const m = String(isoStr).match(/^(\d{4})-(\d{2})-(\d{2})/);
            return m ? `${m[1]}. ${m[2]}. ${m[3]}.` : String(isoStr);
        }
        const y = d.getFullYear();
        const mo = String(d.getMonth() + 1).padStart(2, "0");
        const day = String(d.getDate()).padStart(2, "0");
        if (!includeTime) {
            return `${y}. ${mo}. ${day}.`;
        }
        const hh = String(d.getHours()).padStart(2, "0");
        const mm = String(d.getMinutes()).padStart(2, "0");
        return `${y}. ${mo}. ${day}. ${hh}:${mm}`;
    }

    function renderMarkdownSafe(mdText) {
        const raw = String(mdText || "").trim();
        if (!raw) {
            return `<p style="color:var(--muted, var(--ha-text-muted)); margin:0;">${esc(tr("layout.rn.empty", null, "Ehhez a kiadáshoz nem tartozik részletes kiadási jegyzet."))}</p>`;
        }

        const lines = raw.replace(/\r\n/g, "\n").split("\n");
        const out = [];
        let inList = false;

        function inlineFmt(text) {
            let s = esc(text);
            s = s.replace(/`([^`]+)`/g, `<code class="ha-rn-code">$1</code>`);
            s = s.replace(/\*\*([^*]+)\*\*/g, `<strong>$1</strong>`);
            s = s.replace(/\*([^*]+)\*/g, `<em>$1</em>`);
            return s;
        }

        lines.forEach((line) => {
            const trimmed = line.trim();
            if (!trimmed) {
                if (inList) {
                    out.push("</ul>");
                    inList = false;
                }
                return;
            }
            if (trimmed.startsWith("### ")) {
                if (inList) {
                    out.push("</ul>");
                    inList = false;
                }
                out.push(`<h4 class="ha-rn-h4">${inlineFmt(trimmed.slice(4))}</h4>`);
            } else if (trimmed.startsWith("## ")) {
                if (inList) {
                    out.push("</ul>");
                    inList = false;
                }
                out.push(`<h3 class="ha-rn-h3">${inlineFmt(trimmed.slice(3))}</h3>`);
            } else if (trimmed.startsWith("# ")) {
                if (inList) {
                    out.push("</ul>");
                    inList = false;
                }
                out.push(`<h3 class="ha-rn-h3">${inlineFmt(trimmed.slice(2))}</h3>`);
            } else if (/^[-*]\s+/.test(trimmed)) {
                if (!inList) {
                    out.push(`<ul class="ha-rn-ul">`);
                    inList = true;
                }
                out.push(`<li>${inlineFmt(trimmed.replace(/^[-*]\s+/, ""))}</li>`);
            } else {
                if (inList) {
                    out.push("</ul>");
                    inList = false;
                }
                out.push(`<p class="ha-rn-p">${inlineFmt(trimmed)}</p>`);
            }
        });

        if (inList) {
            out.push("</ul>");
        }
        return out.join("");
    }

    function ensureUpdateStyles() {
        if (document.getElementById("ha-update-banner-styles")) return;
        const style = document.createElement("style");
        style.id = "ha-update-banner-styles";
        style.textContent = `
            #ha-top-header .ha-header-left {
                min-width: 0;
                flex: 1 1 auto;
                overflow: hidden;
            }
            #ha-header-right {
                flex-shrink: 0;
            }
            #ha-header-meta-strip {
                display: flex;
                align-items: center;
                gap: 8px;
                margin-left: 10px;
                min-width: 0;
                overflow: hidden;
                flex-wrap: nowrap;
            }
            .ha-hdr-pill {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 4px 10px;
                border-radius: var(--ha-radius-badge, 999px);
                font-size: 0.76rem;
                font-weight: 600;
                line-height: 1.25;
                white-space: nowrap;
                background: var(--ha-bg-subpanel, rgba(148, 163, 184, 0.12));
                border: 1px solid var(--ha-border-strong, rgba(148, 163, 184, 0.25));
                color: var(--ha-text, #e2e8f0);
                box-sizing: border-box;
                flex-shrink: 0;
            }
            .ha-hdr-pill.is-clickable {
                cursor: pointer;
                transition: filter 0.15s ease, border-color 0.15s ease, background-color 0.15s ease;
            }
            .ha-hdr-pill.is-clickable:hover {
                filter: brightness(1.1);
                border-color: var(--ha-primary, #03a9f4);
            }
            .ha-hdr-rating-dot {
                display: inline-block;
                width: 8px;
                height: 8px;
                border-radius: 50%;
                flex-shrink: 0;
            }
            .ha-hdr-rating {
                background: rgba(16, 185, 129, 0.14);
                border-color: rgba(16, 185, 129, 0.45);
                color: var(--ha-text-strong, #ffffff);
            }
            .ha-hdr-usage {
                overflow: hidden;
                text-overflow: ellipsis;
                max-width: 520px;
                flex-shrink: 1;
            }
            .ha-hdr-clock {
                background: var(--ha-primary-tint, rgba(14, 165, 233, 0.14));
                border-color: var(--ha-primary, rgba(14, 165, 233, 0.42));
                color: var(--ha-primary-light, #38bdf8);
                font-variant-numeric: tabular-nums;
            }
            html[data-skin="light"] .ha-hdr-pill {
                background: #f1f5f9;
                border-color: rgba(15, 23, 42, 0.16);
                color: #0f172a;
            }
            html[data-skin="light"] .ha-hdr-rating {
                background: #ecfdf5;
                border-color: rgba(5, 150, 105, 0.4);
                color: #065f46;
            }
            html[data-skin="light"] .ha-hdr-clock {
                background: #e0f2fe;
                border-color: rgba(2, 132, 199, 0.42);
                color: #0369a1;
            }
            @media (max-width: 1180px) {
                #ha-header-meta-strip .ha-hdr-usage {
                    display: none !important;
                }
            }
            @media (max-width: 860px) {
                #ha-header-meta-strip .ha-hdr-rating {
                    display: none !important;
                }
            }

            #ha-sidebar-bottom-stack {
                margin-top: auto;
                width: 100%;
                min-width: 247px;
                padding: 10px 0 0 0;
                border-top: 1px solid var(--ha-border);
                display: flex;
                flex-direction: column;
                gap: 7px;
                box-sizing: border-box;
            }
            #ha-sidebar-update-banner {
                display: none;
                width: 100%;
                align-items: center;
                gap: 9px;
                padding: 9px 11px;
                border-radius: var(--ha-radius-btn, 8px);
                border: 1px solid transparent;
                cursor: pointer;
                font-size: 0.82rem;
                font-weight: 600;
                text-align: left;
                transition: background 0.15s ease, border-color 0.15s ease, transform 0.12s ease;
                box-sizing: border-box;
            }
            #ha-sidebar-update-banner:hover {
                filter: brightness(1.06);
            }
            #ha-sidebar-update-banner.is-update {
                border-color: rgba(16, 185, 129, 0.48);
                background: rgba(16, 185, 129, 0.14);
                color: #34d399;
            }
            #ha-sidebar-update-banner.is-current {
                border-color: rgba(245, 158, 11, 0.52);
                background: rgba(245, 158, 11, 0.14);
                color: #fbbf24;
            }
            html[data-skin="light"] #ha-sidebar-update-banner.is-update {
                border-color: rgba(5, 150, 105, 0.45);
                background: rgba(16, 185, 129, 0.13);
                color: #047857;
            }
            html[data-skin="light"] #ha-sidebar-update-banner.is-current {
                border-color: rgba(217, 119, 6, 0.52);
                background: rgba(245, 158, 11, 0.16);
                color: #92400e;
            }
            #ha-sidebar-dictation-banner {
                display: none;
                position: relative;
                width: 100%;
                align-items: flex-start;
                gap: 9px;
                padding: 9px 11px;
                border-radius: var(--ha-radius-btn, 8px);
                border: 1px solid rgba(249, 115, 22, 0.56);
                background: rgba(249, 115, 22, 0.16);
                color: #fb923c;
                cursor: pointer;
                font-size: 0.81rem;
                font-weight: 600;
                text-align: left;
                transition: background 0.15s ease, border-color 0.15s ease, transform 0.12s ease;
                box-sizing: border-box;
            }
            #ha-sidebar-dictation-banner:hover {
                filter: brightness(1.08);
            }
            html[data-skin="light"] #ha-sidebar-dictation-banner {
                border-color: rgba(234, 88, 12, 0.55);
                background: rgba(249, 115, 22, 0.14);
                color: #c2410c;
            }
            #ha-sidebar-dictation-count {
                display: none;
                position: absolute;
                top: -5px;
                right: -5px;
                min-width: 17px;
                height: 17px;
                padding: 0 4px;
                border-radius: 999px;
                background: #ea580c;
                color: #ffffff;
                font-size: 0.68rem;
                font-weight: 700;
                line-height: 17px;
                text-align: center;
                box-sizing: border-box;
            }
            #ha-sidebar-logout-btn {
                width: 100%;
                display: none;
                align-items: center;
                justify-content: flex-start;
                gap: 10px;
                padding: 8px 12px;
                border-radius: var(--ha-radius-btn, 8px);
                border: 1px solid rgba(239, 68, 68, 0.45);
                background: rgba(239, 68, 68, 0.13);
                color: #f87171;
                font-size: 0.82rem;
                font-weight: 600;
                cursor: pointer;
                transition: background-color 0.15s ease, border-color 0.15s ease;
                box-sizing: border-box;
            }
            #ha-sidebar-logout-btn:hover {
                background: rgba(239, 68, 68, 0.24);
                border-color: rgba(239, 68, 68, 0.7);
            }
            html[data-skin="light"] #ha-sidebar-logout-btn {
                border-color: rgba(220, 38, 38, 0.42);
                background: rgba(239, 68, 68, 0.09);
                color: #b91c1c;
            }
            html[data-skin="light"] #ha-sidebar-logout-btn:hover {
                background: rgba(239, 68, 68, 0.18);
            }
            body.ha-sidebar-collapsed #ha-sidebar-update-banner,
            body.ha-sidebar-collapsed #ha-sidebar-dictation-banner,
            body.ha-sidebar-collapsed #ha-sidebar-logout-btn {
                justify-content: center;
                align-items: center;
                padding: 8px 6px;
            }
            body.ha-sidebar-collapsed #ha-sidebar-update-banner .ha-upd-text,
            body.ha-sidebar-collapsed #ha-sidebar-dictation-banner .ha-dict-text,
            body.ha-sidebar-collapsed #ha-sidebar-logout-btn .ha-logout-text {
                display: none !important;
            }
            body.ha-sidebar-collapsed #ha-sidebar-dictation-count {
                display: inline-block;
            }

            #ha-release-notes-modal {
                display: none;
                position: fixed;
                inset: 0;
                z-index: 2500;
                background: rgba(0, 0, 0, 0.62);
                backdrop-filter: blur(3px);
                align-items: center;
                justify-content: center;
                padding: 18px;
                box-sizing: border-box;
            }
            #ha-release-notes-modal .ha-rn-card {
                width: 100%;
                max-width: 680px;
                max-height: 85vh;
                display: flex;
                flex-direction: column;
                margin: 0;
                padding: 20px;
                box-sizing: border-box;
                overflow: hidden;
            }
            #ha-release-notes-modal .ha-rn-body {
                overflow-y: auto;
                padding: 4px 2px 10px 2px;
                font-size: 0.87rem;
                line-height: 1.55;
            }
            #ha-release-notes-modal .ha-rn-h3 {
                margin: 12px 0 6px 0;
                font-size: 1rem;
                color: var(--ha-text-strong, var(--text));
            }
            #ha-release-notes-modal .ha-rn-h3:first-child {
                margin-top: 2px;
            }
            #ha-release-notes-modal .ha-rn-h4 {
                margin: 10px 0 4px 0;
                font-size: 0.91rem;
                color: var(--accent, var(--ha-primary, #03a9f4));
            }
            #ha-release-notes-modal .ha-rn-ul {
                margin: 4px 0 8px 0;
                padding-left: 20px;
            }
            #ha-release-notes-modal .ha-rn-ul li {
                margin-bottom: 4px;
            }
            #ha-release-notes-modal .ha-rn-p {
                margin: 0 0 8px 0;
            }
            #ha-release-notes-modal .ha-rn-code {
                padding: 1px 5px;
                border-radius: 4px;
                font-size: 0.82rem;
                background: rgba(148, 163, 184, 0.18);
            }
        `;
        document.head.appendChild(style);
    }

    function pickIconForLabel(text, viewKey = "") {
        const vk = String(viewKey || "").toLowerCase();
        if (vk === "dashboard") return ICONS.dashboard;
        if (vk === "ha-publish") return ICONS.publish;
        if (vk === "entities") return ICONS.entities;
        if (vk === "system") return ICONS.system;
        if (vk === "settings") return ICONS.settings;
        const low = String(text || "").toLowerCase();
        if (low.includes("dashboard") || low.includes("áttekint")) return ICONS.dashboard;
        if (low.includes("publikál") || low.includes("publika") || low.includes("publish")) return ICONS.publish;
        if (low.includes("entit")) return ICONS.entities;
        if (low.includes("rendszer") || low.includes("system")) return ICONS.system;
        if (low.includes("beállít") || low.includes("beallit") || low.includes("settings")) return ICONS.settings;
        return ICONS.dashboard;
    }

    function detectViewKeyFromButton(btn) {
        if (btn && btn.dataset && btn.dataset.haViewKey) {
            return String(btn.dataset.haViewKey);
        }
        const onclickAttr = String(btn.getAttribute("onclick") || "");
        const dataView = String(btn.dataset.view || btn.dataset.tab || "");
        const combined = `${onclickAttr} ${dataView} ${btn.id || ""} ${btn.textContent || ""}`.toLowerCase();

        if (combined.includes("ha-publish") || combined.includes("publikál") || combined.includes("publika") || combined.includes("publish")) return "ha-publish";
        if (combined.includes("energy-costs") || combined.includes("energy costs") || combined.includes("energiaköltség") || combined.includes("energiakoltseg")) return "energy-costs";
        if (combined.includes("charts") || combined.includes("diagram")) return "charts";
        if (combined.includes("roi") || combined.includes("megtérülés") || combined.includes("megterules")) return "roi";
        if (combined.includes("analysis") || combined.includes("elemzés") || combined.includes("elemzes")) return "analysis";
        if (combined.includes("dashboard")) return "dashboard";
        if (combined.includes("entit")) return "entities";
        if (combined.includes("rendszer") || combined.includes("system")) return "system";
        if (combined.includes("beállít") || combined.includes("beallit") || combined.includes("settings")) return "settings";
        return "";
    }

    function setCollapsed(collapsed) {
        document.body.classList.toggle("ha-sidebar-collapsed", Boolean(collapsed));
        try {
            localStorage.setItem(STORAGE_KEY, collapsed ? "1" : "0");
        } catch (_) {}
    }

    function toggleSidebar() {
        const isCurrentlyCollapsed = document.body.classList.contains("ha-sidebar-collapsed");
        setCollapsed(!isCurrentlyCollapsed);
    }

    function syncActiveNav() {
        const sidebarNav = document.getElementById("ha-sidebar-nav");
        const allNavBtns = sidebarNav
            ? Array.from(sidebarNav.querySelectorAll("button, a"))
            : navButtons;
        if (!allNavBtns.length) return;

        let matchedByView = null;
        for (const btn of allNavBtns) {
            const vKey = detectViewKeyFromButton(btn);
            if (!vKey) continue;
            if (!btn.dataset.haViewKey) btn.dataset.haViewKey = vKey;
            const viewEl = document.getElementById(`view-${vKey}`);
            if (viewEl && viewEl.style.display !== "none" && viewEl.offsetParent !== null) {
                matchedByView = btn;
                break;
            }
        }

        allNavBtns.forEach((btn) => {
            let isActive = false;
            if (matchedByView) {
                isActive = btn === matchedByView;
            } else {
                const cls = btn.className || "";
                isActive =
                    cls.includes("ha-nav-active") ||
                    cls.includes("active") ||
                    (cls.includes("btn") && !cls.includes("btn-secondary"));
            }
            btn.classList.toggle("ha-nav-active", isActive);
            if (!isActive) {
                btn.classList.remove("active");
                btn.classList.add("btn-secondary");
            } else {
                btn.classList.remove("btn-secondary");
            }
        });
    }

    function findLegacyHeaderAndButtons() {
        const allButtons = Array.from(document.querySelectorAll("button, a.tab-btn, a.nav-item"));
        const primaryNavBtns = allButtons.filter((el) => {
            if (el.closest("#ha-sidebar-nav") || el.closest("#ha-top-header")) return false;
            const id = String(el.id || "").toLowerCase();
            if (id === "top-btn-dashboard" || id === "top-btn-entities" || id === "top-btn-settings" || id === "top-btn-system") {
                return true;
            }
            const txt = (el.textContent || "").trim().toLowerCase();
            return (
                txt === "dashboard" ||
                txt.includes("ha entit") ||
                txt === "beállítások" ||
                txt === "settings" ||
                txt === "rendszerbeállítások" ||
                txt === "system settings"
            );
        });

        if (primaryNavBtns.length === 0) {
            return { headerEl: null, buttons: [] };
        }

        const firstBtn = primaryNavBtns[0];
        let navContainer = firstBtn.parentElement;
        while (navContainer && navContainer !== document.body) {
            const containedCount = primaryNavBtns.filter((b) => navContainer.contains(b)).length;
            if (containedCount === primaryNavBtns.length) {
                break;
            }
            navContainer = navContainer.parentElement;
        }

        let headerEl = navContainer;
        while (headerEl && headerEl.parentElement && headerEl.parentElement !== document.body) {
            const tag = headerEl.tagName.toLowerCase();
            const cls = (headerEl.className || "").toLowerCase();
            if (tag === "header" || tag === "nav" || cls.includes("header") || cls.includes("navbar") || cls.includes("topbar")) {
                break;
            }
            if (headerEl.parentElement.classList.contains("container")) {
                break;
            }
            headerEl = headerEl.parentElement;
        }

        const orderedBtns = navContainer
            ? Array.from(navContainer.querySelectorAll("button, a")).filter((el) => {
                  const txt = (el.textContent || "").trim();
                  return txt.length > 0 && primaryNavBtns.includes(el);
              })
            : primaryNavBtns;

        return { headerEl, buttons: orderedBtns };
    }

    function moveStatusAndRefreshToHeader(headerRightEl, workspaceEl) {
        if (!headerRightEl) return;

        const statusEl = document.getElementById("dash-status-indicator");
        const oldStatusParent = statusEl ? statusEl.parentElement : null;

        let refreshBtn = null;
        if (oldStatusParent) {
            refreshBtn = Array.from(oldStatusParent.querySelectorAll("button")).find((b) => {
                const txt = (b.textContent || "").toLowerCase();
                const oc = String(b.getAttribute("onclick") || "").toLowerCase();
                return txt.includes("frissít") || oc.includes("refreshcurrenttab");
            }) || null;
        }

        if (!refreshBtn && workspaceEl) {
            const dashScope = document.getElementById("view-dashboard") || workspaceEl;
            refreshBtn = Array.from(dashScope.querySelectorAll("button")).find((b) => {
                const txt = (b.textContent || "").toLowerCase();
                const oc = String(b.getAttribute("onclick") || "").toLowerCase();
                return txt.includes("frissít") || oc.includes("refreshcurrenttab");
            }) || null;
        }

        const oldBtnParent = refreshBtn ? refreshBtn.parentElement : null;

        if (statusEl) {
            statusEl.style.cssText += "; font-size:0.82rem; font-weight:500; padding:5px 11px; border-radius:999px; background:rgba(255,255,255,0.05); border:1px solid var(--ha-border); white-space:nowrap;";
            headerRightEl.appendChild(statusEl);
        }

        if (refreshBtn) {
            refreshBtn.style.padding = "6px 12px";
            refreshBtn.style.fontSize = "0.82rem";
            refreshBtn.style.whiteSpace = "nowrap";
            headerRightEl.appendChild(refreshBtn);
        }

        [oldStatusParent, oldBtnParent].forEach((parentEl) => {
            if (
                parentEl &&
                parentEl !== headerRightEl &&
                parentEl.id !== "view-dashboard" &&
                parentEl.children.length === 0 &&
                (parentEl.textContent || "").trim() === ""
            ) {
                parentEl.style.display = "none";
            }
        });
    }

    function openUpdateTab() {
        closeReleaseNotesModal();
        if (typeof window.switchTopNav === "function") {
            window.switchTopNav("system");
        } else {
            const sysBtn = document.getElementById("top-btn-system");
            if (sysBtn) sysBtn.click();
        }
        setTimeout(() => {
            if (window.SystemGeneralModule && typeof window.SystemGeneralModule.showUpdateTab === "function") {
                window.SystemGeneralModule.showUpdateTab();
            }
            syncActiveNav();
        }, 40);
    }

    function ensureReleaseNotesModal() {
        let modal = document.getElementById("ha-release-notes-modal");
        if (modal) return modal;

        modal = document.createElement("div");
        modal.id = "ha-release-notes-modal";
        modal.addEventListener("click", (e) => {
            if (e.target === modal) closeReleaseNotesModal();
        });

        modal.innerHTML = `
            <div class="card ha-rn-card" role="dialog" aria-modal="true" aria-labelledby="ha-rn-title">
                <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px; padding-bottom:10px; margin-bottom:10px; border-bottom:1px solid var(--border, var(--ha-border));">
                    <div>
                        <h2 id="ha-rn-title" style="margin:0; border:none; padding:0; font-size:1.1rem;" data-i18n="layout.rn.title_default">📋 Kiadási jegyzet</h2>
                        <div id="ha-rn-subtitle" style="font-size:0.8rem; color:var(--muted, var(--ha-text-muted)); margin-top:4px;"></div>
                    </div>
                    <button type="button" class="btn btn-secondary" style="padding:4px 10px;" onclick="HaLayout.closeReleaseNotesModal()" data-i18n-aria-label="common.close" aria-label="Bezárás">✕</button>
                </div>
                <div id="ha-rn-body" class="ha-rn-body"></div>
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; padding-top:12px; margin-top:8px; border-top:1px solid var(--border, var(--ha-border));">
                    <div style="display:flex; gap:8px; flex-wrap:wrap;">
                        <button type="button" class="btn btn-secondary" style="padding:6px 11px; font-size:0.8rem;" onclick="HaLayout.openUpdateTab()" data-i18n="layout.rn.btn_settings">🔄 Frissítés beállítások</button>
                        <a id="ha-rn-gh-link" href="https://github.com/karolyia79/energetics-monitor/releases" target="_blank" rel="noopener noreferrer" class="btn btn-secondary" style="padding:6px 11px; font-size:0.8rem; text-decoration:none; display:inline-flex; align-items:center;" data-i18n="layout.rn.btn_github">🌐 Megnyitás GitHubon</a>
                    </div>
                    <button type="button" class="btn" style="padding:6px 14px; font-size:0.82rem;" onclick="HaLayout.closeReleaseNotesModal()" data-i18n="layout.rn.btn_close">Bezárás</button>
                </div>
            </div>
        `;
        document.body.appendChild(modal);

        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && modal.style.display === "flex") {
                closeReleaseNotesModal();
            }
        });
        return modal;
    }

    function openReleaseNotesModal() {
        const modal = ensureReleaseNotesModal();
        const data = latestUpdateData || window.__eaUpdateStatus || {};

        const curVer = String(data.current_version || "v0.0.0");
        const relName = String(data.current_release_name || curVer);
        const pubAt = data.current_published_at || "";
        const pubSource = data.current_published_source || "none";
        const notes = String(data.current_release_notes || "").trim();
        const relUrl = String(data.current_release_url || data.release_url || "https://github.com/karolyia79/energetics-monitor/releases");

        const titleEl = document.getElementById("ha-rn-title");
        const subEl = document.getElementById("ha-rn-subtitle");
        const bodyEl = document.getElementById("ha-rn-body");
        const linkEl = document.getElementById("ha-rn-gh-link");

        if (window.I18n && typeof window.I18n.apply === "function") {
            window.I18n.apply(modal);
        }
        if (titleEl) {
            titleEl.textContent = relName && relName !== curVer
                ? `📋 ${relName}`
                : tr("layout.rn.title_ver", { ver: curVer }, `📋 Kiadási jegyzet — ${curVer}`);
        }
        if (subEl) {
            const parts = [tr("layout.rn.installed_ver", { ver: curVer }, `Telepített verzió: ${curVer}`)];
            if (pubAt) {
                const dateStr = formatReleaseDate(pubAt, true);
                parts.push(
                    pubSource === "local_file"
                        ? tr("layout.rn.local_date", { date: dateStr }, `Helyi fájl dátuma: ${dateStr}`)
                        : tr("layout.rn.release_date", { date: dateStr }, `Kiadás dátuma: ${dateStr}`)
                );
            }
            subEl.textContent = parts.join(" • ");
        }
        if (bodyEl) {
            if (notes) {
                bodyEl.innerHTML = renderMarkdownSafe(notes);
            } else {
                bodyEl.innerHTML = `<p class="ha-rn-p" style="color:var(--muted, var(--ha-text-muted));">${tr("layout.rn.empty_ver_html", { ver: esc(curVer) }, `Ehhez a verzióhoz (<strong>${esc(curVer)}</strong>) jelenleg nincs közzétett kiadási jegyzet a GitHubon.`)}</p>`;
            }
        }
        if (linkEl) {
            linkEl.href = relUrl;
        }

        modal.style.display = "flex";
    }

    function closeReleaseNotesModal() {
        const modal = document.getElementById("ha-release-notes-modal");
        if (modal) modal.style.display = "none";
    }

    function handleBannerClick() {
        const data = latestUpdateData || window.__eaUpdateStatus || {};
        if (data && data.update_available) {
            openUpdateTab();
        } else {
            openReleaseNotesModal();
        }
    }

    function applyUpdateBadge(data) {
        if (!data || !updateBannerEl) return;
        latestUpdateData = data;

        const available = Boolean(data.update_available);
        const curVer = String(data.current_version || "v0.0.0");
        const latestVer = String(data.latest_version || "");
        const pubDateShort = formatReleaseDate(data.current_published_at, false);

        const iconSpan = updateBannerEl.querySelector("#ha-sidebar-update-icon");
        const line1Span = updateBannerEl.querySelector("#ha-sidebar-update-line1");
        const line2Span = updateBannerEl.querySelector("#ha-sidebar-update-line2");

        updateBannerEl.style.display = "flex";

        if (available) {
            updateBannerEl.classList.remove("is-current");
            updateBannerEl.classList.add("is-update");
            if (iconSpan) iconSpan.innerHTML = ICONS.update;
            if (line1Span) line1Span.textContent = tr("layout.update.new_title", null, "Új frissítés");
            if (line2Span) line2Span.textContent = latestVer || tr("layout.update.available", null, "Elérhető");
            updateBannerEl.title = tr("layout.update.tooltip_new", { ver: latestVer }, `Új GitHub release érhető el (${latestVer}) — kattints a frissítéshez`);
        } else {
            updateBannerEl.classList.remove("is-update");
            updateBannerEl.classList.add("is-current");
            if (iconSpan) iconSpan.innerHTML = ICONS.tag;
            if (line1Span) line1Span.textContent = curVer;
            if (line2Span) line2Span.textContent = pubDateShort || tr("layout.update.up_to_date", null, "Naprakész");
            updateBannerEl.title = pubDateShort
                ? tr("layout.update.tooltip_current_date", { ver: curVer, date: pubDateShort }, `Telepített verzió: ${curVer} (${pubDateShort}) — kattints a kiadási jegyzethez`)
                : tr("layout.update.tooltip_current", { ver: curVer }, `Telepített verzió: ${curVer} — kattints a kiadási jegyzethez`);
        }
    }

    async function checkForUpdates(force = false) {
        try {
            const url = `/api/system/update/check?force=${force ? "1" : "0"}&_t=${Date.now()}`;
            const res = await fetch(url, { cache: "no-store", credentials: "same-origin" });
            if (!res.ok) return null;
            const data = await res.json();
            window.__eaUpdateStatus = data;
            applyUpdateBadge(data);
            window.dispatchEvent(new CustomEvent("ea-update-status", { detail: data }));
            return data;
        } catch (_) {
            return null;
        }
    }

    function startUpdateAutoCheck() {
        if (updatePollTimer) clearInterval(updatePollTimer);
        setTimeout(() => checkForUpdates(false), 300);
        updatePollTimer = setInterval(() => {
            checkForUpdates(false);
        }, UPDATE_POLL_MS);
    }

    function openDictationEntry(utilityType = "") {
        const dueItems = (latestDictationData && Array.isArray(latestDictationData.due_items))
            ? latestDictationData.due_items
            : [];
        const targetUtility = utilityType || (dueItems[0] ? dueItems[0].utility_type : "");

        if (window.EnergyCostsViewModule && typeof window.EnergyCostsViewModule.showEnergyCostsView === "function") {
            window.EnergyCostsViewModule.showEnergyCostsView(targetUtility, "dictation");
            setTimeout(syncActiveNav, 40);
            return;
        }
        const ecBtn = document.getElementById("nav-btn-energy-costs");
        if (ecBtn) {
            ecBtn.click();
        }
    }

    function applyDictationBadge(data) {
        if (!dictationBannerEl) return;
        latestDictationData = data || null;

        const dueItems = (data && Array.isArray(data.due_items)) ? data.due_items : [];
        const dueCount = Number((data && data.due_count) || dueItems.length || 0);

        const line1El = dictationBannerEl.querySelector("#ha-sidebar-dictation-line1");
        const line2El = dictationBannerEl.querySelector("#ha-sidebar-dictation-line2");
        const countEl = dictationBannerEl.querySelector("#ha-sidebar-dictation-count");

        if (dueCount <= 0 || dueItems.length === 0) {
            dictationBannerEl.style.display = "none";
            if (countEl) countEl.textContent = "0";
            return;
        }

        const labels = dueItems.map((it) => String(it.label || it.utility_type || "").trim()).filter(Boolean);
        const tooltipLines = dueItems.map((it) => {
            const lbl = it.label || it.utility_type || "";
            const dueDt = it.due_date ? tr("layout.dictation.due_date_suffix", { date: it.due_date }, ` (esedékes: ${it.due_date})`) : "";
            return `• ${lbl}${dueDt}`;
        });

        dictationBannerEl.style.display = "flex";
        if (line1El) {
            line1El.textContent = dueCount === 1
                ? tr("layout.dictation.due_one", null, "Diktálás esedékes (1)")
                : tr("layout.dictation.due_many", { count: dueCount }, `Diktálás esedékes (${dueCount})`);
        }
        if (line2El) {
            line2El.textContent = labels.join(", ");
        }
        if (countEl) {
            countEl.textContent = String(dueCount);
        }
        dictationBannerEl.title = tr("layout.dictation.tooltip", { lines: tooltipLines.join("\n") }, `Manuális havi óraállás-diktálás szükséges:\n${tooltipLines.join("\n")}\n\nKattints az óraállás rögzítéséhez!`);
    }

    async function checkDictationAlerts() {
        try {
            const res = await fetch(`/api/energy-costs/dictation-alerts?_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            if (!res.ok) {
                if (res.status === 401 && dictationBannerEl) {
                    dictationBannerEl.style.display = "none";
                }
                return null;
            }
            const data = await res.json();
            window.__eaDictationAlerts = data;
            applyDictationBadge(data);
            window.dispatchEvent(new CustomEvent("ea-dictation-alerts", { detail: data }));
            return data;
        } catch (_) {
            return null;
        }
    }

    function formatHuDateClock(now = new Date()) {
        const y = now.getFullYear();
        const m = String(now.getMonth() + 1).padStart(2, "0");
        const d = String(now.getDate()).padStart(2, "0");
        const hh = String(now.getHours()).padStart(2, "0");
        const mm = String(now.getMinutes()).padStart(2, "0");
        const ss = String(now.getSeconds()).padStart(2, "0");
        return `${y}.${m}.${d}. ${hh}:${mm}:${ss}`;
    }

    function updateClockPill() {
        const el = document.getElementById("ha-hdr-clock-pill");
        if (el) el.textContent = `🕒 ${formatHuDateClock(new Date())}`;
    }

    function startHeaderClock() {
        updateClockPill();
        if (clockTimer) clearInterval(clockTimer);
        clockTimer = setInterval(updateClockPill, 1000);
    }

    function renderHeaderMeta(data) {
        const strip = document.getElementById("ha-header-meta-strip");
        if (!strip) return;

        if (data && typeof data === "object") {
            latestHeaderData = Object.assign({}, latestHeaderData || {}, data);
        }
        const merged = latestHeaderData || {};

        const ratingEl = strip.querySelector("#ha-hdr-rating-pill");
        const usageEl = strip.querySelector("#ha-hdr-usage-pill");

        const ratingObj = merged.rating || (window.__eaLatestAnalysis && window.__eaLatestAnalysis.rating) || null;
        if (ratingEl) {
            const code = ratingObj
                ? String(ratingObj.code || (ratingObj.overall && ratingObj.overall.code) || "").trim()
                : "";
            const color = ratingObj
                ? String(ratingObj.color || (ratingObj.overall && ratingObj.overall.color) || "#10b981")
                : "#10b981";
            const label = ratingObj
                ? String(ratingObj.label || (ratingObj.overall && ratingObj.overall.label) || "")
                : "";
            const specVal = (ratingObj && ratingObj.specific_primary_kwh_m2y != null)
                ? Number(ratingObj.specific_primary_kwh_m2y)
                : null;
            const envCode = ratingObj
                ? String(ratingObj.envelope_code || (ratingObj.envelope_only && ratingObj.envelope_only.code) || "")
                : "";

            if (code) {
                ratingEl.style.display = "inline-flex";
                ratingEl.style.borderColor = color;
                const ratingUnit = tr("layout.header.rating_unit", null, "kWh/m²é");
                const specTxt = (specVal !== null && Number.isFinite(specVal))
                    ? ` (${Math.round(specVal)} ${ratingUnit})`
                    : "";
                ratingEl.innerHTML = `<span class="ha-hdr-rating-dot" style="background:${esc(color)};"></span><span>${tr("layout.header.rating_pill_html", { code: esc(code), spec: esc(specTxt) }, `Besorolás: <strong>${esc(code)}</strong>${esc(specTxt)}`)}</span>`;
                const tipParts = [tr("layout.header.rating_tip_main", { code, label: label ? " — " + label : "" }, `Épület energetikai besorolás: ${code}${label ? " — " + label : ""}`)];
                if (envCode) tipParts.push(tr("layout.header.rating_tip_env", { code: envCode }, `Csak épületburok: ${envCode}`));
                tipParts.push(tr("layout.header.rating_tip_click", null, "Kattints az Elemzés megnyitásához."));
                ratingEl.title = tipParts.join("\n");
            } else {
                ratingEl.style.display = "none";
            }
        }

        const cm = merged.current_month || (window.__eaEnergyCostsSummary && window.__eaEnergyCostsSummary.current_month) || null;
        if (usageEl) {
            if (cm && Array.isArray(cm.items) && cm.items.length > 0) {
                const parts = [];
                const tipLines = [tr("layout.header.usage_tip_header", { start: cm.start_date || cm.month_key, end: cm.end_date || tr("layout.header.today", null, "ma") }, `Aktuális havi fogyasztás (${cm.start_date || cm.month_key} – ${cm.end_date || "ma"}):`)];

                cm.items.forEach((it) => {
                    const icon = it.icon || "";
                    const unit = it.unit || "";
                    const digits = it.key === "elec" ? 0 : 1;
                    const valStr = fmtHuNum(it.value || 0, digits);
                    parts.push(`${icon} ${valStr} ${unit}`);

                    if (it.key === "elec") {
                        const sub = [];
                        if (Number(it.heating_kwh || 0) > 0.05) {
                            sub.push(tr("layout.header.usage_heating_elec", { val: fmtHuNum(it.heating_kwh, 1) }, `fűtési áram: ${fmtHuNum(it.heating_kwh, 1)} kWh`));
                        }
                        if (it.import_kwh != null) {
                            sub.push(tr("layout.header.usage_import", { val: fmtHuNum(it.import_kwh, 1) }, `bejövő: ${fmtHuNum(it.import_kwh, 1)} kWh`));
                        }
                        if (it.export_kwh != null) {
                            sub.push(tr("layout.header.usage_export", { val: fmtHuNum(it.export_kwh, 1) }, `kimenő PV: ${fmtHuNum(it.export_kwh, 1)} kWh`));
                        }
                        tipLines.push(`• ${it.label}: ${fmtHuNum(it.value || 0, 1)} ${unit}${sub.length ? " (" + sub.join(", ") + ")" : ""}`);
                    } else {
                        tipLines.push(`• ${it.label}: ${fmtHuNum(it.value || 0, 2)} ${unit}`);
                    }
                });

                tipLines.push(tr("layout.header.usage_tip_click", null, "Kattints az Energiaköltségek megnyitásához."));
                const monthLbl = cm.month_key ? String(cm.month_key).replace("-", ".") : tr("layout.header.month_fallback", null, "Havi");
                usageEl.style.display = "inline-flex";
                usageEl.textContent = `📅 ${monthLbl}: ${parts.join(" • ")}`;
                usageEl.title = tipLines.join("\n");
            } else {
                usageEl.style.display = "none";
            }
        }
    }

    async function refreshHeaderStatus() {
        try {
            const res = await fetch(`/api/energy-costs/header-status?_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            if (!res.ok) {
                if (res.status === 401) {
                    if (dictationBannerEl) dictationBannerEl.style.display = "none";
                    const ratingEl = document.getElementById("ha-hdr-rating-pill");
                    const usageEl = document.getElementById("ha-hdr-usage-pill");
                    if (ratingEl) ratingEl.style.display = "none";
                    if (usageEl) usageEl.style.display = "none";
                }
                return null;
            }
            const data = await res.json();
            renderHeaderMeta(data);
            if (data.dictation) {
                window.__eaDictationAlerts = data.dictation;
                applyDictationBadge(data.dictation);
                window.dispatchEvent(new CustomEvent("ea-dictation-alerts", { detail: data.dictation }));
            }
            return data;
        } catch (_) {
            return null;
        }
    }

    function startHeaderAutoCheck() {
        if (headerPollTimer) clearInterval(headerPollTimer);
        setTimeout(() => refreshHeaderStatus(), 350);
        headerPollTimer = setInterval(() => {
            refreshHeaderStatus();
        }, HEADER_POLL_MS);
    }

    function updateSidebarLogoutVisibility(authDetail) {
        const btn = document.getElementById("ha-sidebar-logout-btn");
        if (!btn) return;
        const st = authDetail || window.__eaAuthStatus || null;
        const show = Boolean(st && st.auth_enabled && st.authenticated);
        btn.style.display = show ? "flex" : "none";
    }

    async function ensureAuthLogoutState() {
        if (window.__eaAuthStatus) {
            updateSidebarLogoutVisibility(window.__eaAuthStatus);
            return;
        }
        try {
            const res = await fetch(`/api/auth/status?_t=${Date.now()}`, {
                cache: "no-store",
                credentials: "same-origin",
            });
            if (res.ok) {
                const st = await res.json();
                window.__eaAuthStatus = st;
                updateSidebarLogoutVisibility(st);
            }
        } catch (_) {}
    }

    function triggerLogout() {
        if (window.AuthOverlayModule && typeof window.AuthOverlayModule.logout === "function") {
            window.AuthOverlayModule.logout();
            return;
        }
        if (window.SystemGeneralModule && typeof window.SystemGeneralModule.logoutSession === "function") {
            window.SystemGeneralModule.logoutSession();
            return;
        }
        fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).then(() => {
            window.location.reload();
        });
    }

    function ensureHaPublishScriptLoaded() {
        if (window.HaPublishViewModule) return;
        if (document.querySelector('script[src*="ha_publish_view.js"]')) return;
        const s = document.createElement("script");
        s.src = "/static/js/ha_publish_view.js";
        s.async = true;
        document.body.appendChild(s);
    }

    function buildLayout() {
        if (initialized || document.getElementById("ha-app-shell")) return;
        initialized = true;

        ensureUpdateStyles();
        document.title = "Energetics monitor";

        const { headerEl, buttons } = findLegacyHeaderAndButtons();

        const topHeader = document.createElement("header");
        topHeader.id = "ha-top-header";
        topHeader.innerHTML = `
            <div class="ha-header-left">
                <button type="button" id="ha-sidebar-toggle" title="Oldalsáv nyitása / bezárása" data-i18n-title="layout.sidebar_toggle_title" data-i18n-aria-label="layout.sidebar_toggle_aria" aria-label="Menü váltása">
                    ${ICONS.menu}
                </button>
                <div class="ha-brand-wrap">
                    <span class="ha-brand-logo">${ICONS.bolt}</span>
                    <span class="ha-brand-title" data-i18n="layout.app_title">Energetics monitor</span>
                </div>
                <div id="ha-header-meta-strip" data-i18n-aria-label="layout.header_meta_aria" aria-label="Energetikai állapotsáv">
                    <span id="ha-hdr-rating-pill" class="ha-hdr-pill ha-hdr-rating is-clickable" style="display:none;" role="button" tabindex="0"></span>
                    <span id="ha-hdr-usage-pill" class="ha-hdr-pill ha-hdr-usage is-clickable" style="display:none;" role="button" tabindex="0"></span>
                    <span id="ha-hdr-clock-pill" class="ha-hdr-pill ha-hdr-clock">🕒 —</span>
                </div>
            </div>
            <div id="ha-header-right" style="display:flex; align-items:center; gap:10px; flex-wrap:nowrap;"></div>
        `;

        const appShell = document.createElement("div");
        appShell.id = "ha-app-shell";

        const sidebar = document.createElement("aside");
        sidebar.id = "ha-sidebar";
        sidebar.innerHTML = `
            <nav id="ha-sidebar-nav" aria-label="Főmenü"></nav>
            <div id="ha-sidebar-bottom-stack">
                <button type="button" id="ha-sidebar-dictation-banner" aria-label="Esedékes havi diktálások">
                    <span id="ha-sidebar-dictation-icon" class="ha-nav-icon" style="display:inline-flex; flex-shrink:0; margin-top:1px;">${ICONS.dictation}</span>
                    <span class="ha-dict-text" style="display:flex; flex-direction:column; line-height:1.25; overflow:hidden; min-width:0;">
                        <span id="ha-sidebar-dictation-line1" style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;"></span>
                        <span id="ha-sidebar-dictation-line2" style="font-size:0.74rem; opacity:0.92; font-weight:500; white-space:normal; word-break:break-word; margin-top:2px;"></span>
                    </span>
                    <span id="ha-sidebar-dictation-count">0</span>
                </button>
                <button type="button" id="ha-sidebar-update-banner" class="is-current">
                    <span id="ha-sidebar-update-icon" class="ha-nav-icon" style="display:inline-flex; flex-shrink:0;">${ICONS.tag}</span>
                    <span class="ha-upd-text" style="display:flex; flex-direction:column; line-height:1.25; overflow:hidden;">
                        <span id="ha-sidebar-update-line1" style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;"></span>
                        <span id="ha-sidebar-update-line2" style="font-size:0.74rem; opacity:0.88; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;"></span>
                    </span>
                </button>
                <div class="ha-sidebar-footer" style="padding:0; border:none;">
                    <button type="button" class="ha-collapse-hint-btn" id="ha-sidebar-collapse-footer">
                        ${ICONS.collapse}
                        <span data-i18n="layout.collapse_menu">Menü elrejtése</span>
                    </button>
                </div>
                <button type="button" id="ha-sidebar-logout-btn" title="Kilépés a munkamenetből" data-i18n-title="layout.logout_title" data-i18n-aria-label="layout.logout" aria-label="Kilépés">
                    <span class="ha-nav-icon" style="display:inline-flex; flex-shrink:0;">${ICONS.logout}</span>
                    <span class="ha-logout-text" data-i18n="layout.logout">Kilépés</span>
                </button>
            </div>
        `;

        const workspace = document.createElement("main");
        workspace.id = "ha-main-workspace";

        const sidebarNav = sidebar.querySelector("#ha-sidebar-nav");
        dictationBannerEl = sidebar.querySelector("#ha-sidebar-dictation-banner");
        if (dictationBannerEl) {
            dictationBannerEl.addEventListener("click", () => openDictationEntry());
        }
        updateBannerEl = sidebar.querySelector("#ha-sidebar-update-banner");
        if (updateBannerEl) {
            updateBannerEl.addEventListener("click", handleBannerClick);
        }

        navButtons = buttons;
        buttons.forEach((btn) => {
            const viewKey = detectViewKeyFromButton(btn);
            const labelText = (btn.textContent || "").replace(/^[^\p{L}\p{N}]+/u, "").trim() || btn.textContent.trim();
            const iconSvg = pickIconForLabel(labelText, viewKey);
            btn.removeAttribute("data-i18n");
            btn.dataset.haViewKey = viewKey;
            btn.innerHTML = `<span class="ha-nav-icon">${iconSvg}</span><span class="ha-nav-label">${esc(labelText)}</span>`;
            btn.addEventListener("click", () => {
                setTimeout(syncActiveNav, 25);
            });
            sidebarNav.appendChild(btn);
        });

        if (headerEl && headerEl !== document.body) {
            headerEl.style.display = "none";
        }

        const bodyChildren = Array.from(document.body.children);
        bodyChildren.forEach((el) => {
            const tag = el.tagName.toLowerCase();
            if (tag === "script" || tag === "style" || tag === "datalist") return;
            if (el === headerEl) return;
            const compPos = window.getComputedStyle(el).position;
            if (compPos === "fixed") return;
            workspace.appendChild(el);
        });

        appShell.appendChild(sidebar);
        appShell.appendChild(workspace);

        document.body.insertBefore(appShell, document.body.firstChild);
        document.body.insertBefore(topHeader, appShell);

        const headerRight = topHeader.querySelector("#ha-header-right");
        moveStatusAndRefreshToHeader(headerRight, workspace);

        topHeader.querySelector("#ha-sidebar-toggle").addEventListener("click", toggleSidebar);
        sidebar.querySelector("#ha-sidebar-collapse-footer").addEventListener("click", () => setCollapsed(true));

        const logoutBtn = sidebar.querySelector("#ha-sidebar-logout-btn");
        if (logoutBtn) {
            logoutBtn.addEventListener("click", triggerLogout);
        }

        const ratingPill = topHeader.querySelector("#ha-hdr-rating-pill");
        if (ratingPill) {
            const goAnalysis = () => {
                if (window.AnalysisViewModule && typeof window.AnalysisViewModule.showAnalysisView === "function") {
                    window.AnalysisViewModule.showAnalysisView();
                    setTimeout(syncActiveNav, 40);
                } else {
                    const anBtn = document.getElementById("nav-btn-analysis");
                    if (anBtn) anBtn.click();
                }
            };
            ratingPill.addEventListener("click", goAnalysis);
            ratingPill.addEventListener("keydown", (e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    goAnalysis();
                }
            });
        }

        const usagePill = topHeader.querySelector("#ha-hdr-usage-pill");
        if (usagePill) {
            const goCosts = () => {
                if (window.EnergyCostsViewModule && typeof window.EnergyCostsViewModule.showEnergyCostsView === "function") {
                    window.EnergyCostsViewModule.showEnergyCostsView();
                    setTimeout(syncActiveNav, 40);
                } else {
                    const ecBtn = document.getElementById("nav-btn-energy-costs");
                    if (ecBtn) ecBtn.click();
                }
            };
            usagePill.addEventListener("click", goCosts);
            usagePill.addEventListener("keydown", (e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    goCosts();
                }
            });
        }

        try {
            if (localStorage.getItem(STORAGE_KEY) === "1") {
                setCollapsed(true);
            }
        } catch (_) {}

        syncActiveNav();

        const viewObserver = new MutationObserver(() => {
            syncActiveNav();
        });
        viewObserver.observe(workspace, {
            attributes: true,
            attributeFilter: ["style", "class"],
            subtree: true,
        });

        startHeaderClock();
        startUpdateAutoCheck();
        startHeaderAutoCheck();
        ensureHaPublishScriptLoaded();

        window.addEventListener("ea-dictation-refresh", () => {
            refreshHeaderStatus();
        });
        window.addEventListener("ea-energy-summary-updated", (ev) => {
            if (ev && ev.detail) {
                renderHeaderMeta({ current_month: ev.detail.current_month });
                if (ev.detail.dictation) {
                    applyDictationBadge(ev.detail.dictation);
                }
            }
        });
        window.addEventListener("ea-auth-status", (ev) => {
            const st = ev && ev.detail ? ev.detail : null;
            updateSidebarLogoutVisibility(st);
            if (st && st.authenticated) {
                refreshHeaderStatus();
                if (!latestUpdateData) {
                    checkForUpdates(false);
                }
            } else if (st && st.auth_enabled && !st.authenticated) {
                if (dictationBannerEl) dictationBannerEl.style.display = "none";
            }
        });

        window.addEventListener("ea-lang-changed", () => {
            if (window.I18n && typeof window.I18n.apply === "function") {
                window.I18n.apply(topHeader);
                window.I18n.apply(sidebar);
                window.I18n.syncSidebarLabels();
            }
            if (latestUpdateData) applyUpdateBadge(latestUpdateData);
            if (latestDictationData) applyDictationBadge(latestDictationData);
            if (latestHeaderData) renderHeaderMeta(latestHeaderData);
        });

        if (window.I18n && typeof window.I18n.apply === "function") {
            window.I18n.apply(topHeader);
            window.I18n.apply(sidebar);
            window.I18n.syncSidebarLabels();
        }

        updateSidebarLogoutVisibility(window.__eaAuthStatus || null);
        setTimeout(ensureAuthLogoutState, 800);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", buildLayout);
    } else {
        buildLayout();
    }

    return {
        toggleSidebar,
        setCollapsed,
        syncActiveNav,
        checkForUpdates,
        applyUpdateBadge,
        openUpdateTab,
        openReleaseNotesModal,
        closeReleaseNotesModal,
        checkDictationAlerts,
        applyDictationBadge,
        openDictationEntry,
        refreshHeaderStatus,
        renderHeaderMeta,
        triggerLogout,
    };
})();
