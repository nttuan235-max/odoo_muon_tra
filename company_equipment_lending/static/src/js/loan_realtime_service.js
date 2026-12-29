/** @odoo-module **/

import { registry } from "@web/core/registry";

/**
 * Listens for `equipment_loan_updated` / `equipment_incident_paid` WebSocket bus notifications,
 * refreshes active views, and renders red notification badges on `Đang cho mượn` and `Thanh toán`
 * menus (including collapsing into the NavBar `More` button on narrow screens).
 */
export const equipmentLoanRealtimeService = {
    dependencies: ["bus_service", "action", "notification", "orm", "user"],
    start(env, { bus_service, action, notification, orm, user }) {
        let reloadTimer = null;
        let badgeTimer = null;

        const MENU_CONFIGS = [
            {
                key: "borrowed",
                xmlId: "company_equipment_lending.menu_equipment_currently_borrowed",
                actionXmlId: "company_equipment_lending.action_equipment_currently_borrowed",
                model: "equipment.loan.line",
                domain: [["loan_state", "in", ["borrowed", "overdue", "return_requested"]]],
            },
            {
                key: "payment",
                xmlId: "company_equipment_lending.menu_equipment_payments",
                actionXmlId: "company_equipment_lending.action_equipment_payment",
                model: "equipment.incident",
                domain: [["estimated_cost", ">", 0], ["payment_status", "!=", "paid"]],
            },
        ];

        const currentIdsMap = { borrowed: [], payment: [] };
        const newCountMap = { borrowed: 0, payment: 0 };

        function storageKey(menuKey) {
            return `eq_menu_seen_${user.userId || 0}_${menuKey}`;
        }

        function getSeenSet(menuKey) {
            try {
                const raw = window.localStorage.getItem(storageKey(menuKey));
                if (raw === null) {
                    return null;
                }
                const arr = JSON.parse(raw);
                return new Set(Array.isArray(arr) ? arr : []);
            } catch {
                return new Set();
            }
        }

        function saveSeenIds(menuKey, ids) {
            try {
                window.localStorage.setItem(storageKey(menuKey), JSON.stringify(ids || []));
            } catch {
                // Ignore storage quota errors
            }
        }

        function markMenuSeen(menuKey) {
            const ids = currentIdsMap[menuKey] || [];
            saveSeenIds(menuKey, ids);
            newCountMap[menuKey] = 0;
            renderMenuBadges();
        }

        function setBadgeOnElement(el, count) {
            if (!el) {
                return;
            }
            let badge = el.querySelector(":scope > .o_eq_menu_badge");
            if (count > 0) {
                if (!badge) {
                    badge = document.createElement("span");
                    badge.className = "o_eq_menu_badge";
                    el.appendChild(badge);
                }
                badge.textContent = count > 99 ? "99+" : String(count);
            } else if (badge) {
                badge.remove();
            }
        }

        function renderMenuBadges() {
            const navbar = document.querySelector(".o_main_navbar");
            if (!navbar) {
                return;
            }
            const sections = navbar.querySelector(".o_menu_sections");
            const moreContainer = navbar.querySelector(".o_menu_sections_more");
            const moreBtn = moreContainer
                ? moreContainer.querySelector(":scope > button, :scope > a")
                : null;

            let moreTotal = 0;
            for (const cfg of MENU_CONFIGS) {
                const count = newCountMap[cfg.key] || 0;
                const menuEls = navbar.querySelectorAll(`[data-menu-xmlid="${cfg.xmlId}"]`);
                let isTopVisible = false;
                for (const el of menuEls) {
                    setBadgeOnElement(el, count);
                    if (sections && sections.contains(el) && (!moreContainer || !moreContainer.contains(el))) {
                        isTopVisible = true;
                    }
                }
                if (!isTopVisible && count > 0) {
                    moreTotal += count;
                }
            }
            if (moreBtn) {
                setBadgeOnElement(moreBtn, moreTotal);
            }
        }

        async function refreshMenuCounts() {
            const navbar = document.querySelector(".o_main_navbar");
            if (!navbar) {
                return;
            }
            const hasAnyMenu = MENU_CONFIGS.some((cfg) =>
                navbar.querySelector(`[data-menu-xmlid="${cfg.xmlId}"]`)
            );
            if (!hasAnyMenu) {
                return;
            }

            await Promise.all(
                MENU_CONFIGS.map(async (cfg) => {
                    try {
                        const ids = await orm.search(cfg.model, cfg.domain, { order: "id desc" });
                        currentIdsMap[cfg.key] = ids;
                        const seenSet = getSeenSet(cfg.key);
                        if (seenSet === null) {
                            // Lần đầu tiên: hiển thị số lượng đang có để người dùng biết, bấm vào sẽ xóa chấm đỏ
                            newCountMap[cfg.key] = ids.length;
                        } else {
                            // Giữ lại các ID còn tồn tại trong danh sách hiện hành
                            const prunedSeen = ids.filter((id) => seenSet.has(id));
                            if (prunedSeen.length !== seenSet.size) {
                                saveSeenIds(cfg.key, prunedSeen);
                            }
                            const newIds = ids.filter((id) => !seenSet.has(id));
                            newCountMap[cfg.key] = newIds.length;
                        }
                    } catch {
                        // Ignore permission/transient errors if user is outside module
                    }
                })
            );
            renderMenuBadges();
        }

        function scheduleRefreshMenuCounts(delay = 200) {
            clearTimeout(badgeTimer);
            badgeTimer = setTimeout(() => {
                refreshMenuCounts();
            }, delay);
        }

        document.addEventListener(
            "click",
            (ev) => {
                const target = ev.target?.closest?.("[data-menu-xmlid]");
                if (!target) {
                    return;
                }
                const xmlId = target.getAttribute("data-menu-xmlid");
                const cfg = MENU_CONFIGS.find((c) => c.xmlId === xmlId);
                if (cfg) {
                    markMenuSeen(cfg.key);
                }
            },
            true
        );

        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", () => {
            document.body.classList.toggle(
                "o_eq_readonly_calendar",
                action.currentController?.props?.resModel === "equipment.booking.calendar"
            );
            const currentActionXmlId = action.currentController?.action?.xml_id;
            const activeCfg = MENU_CONFIGS.find((c) => c.actionXmlId === currentActionXmlId);
            if (activeCfg) {
                markMenuSeen(activeCfg.key);
            }
            scheduleRefreshMenuCounts(250);
        });

        window.addEventListener("resize", () => {
            setTimeout(renderMenuBadges, 100);
        });

        scheduleRefreshMenuCounts(700);
        setInterval(() => refreshMenuCounts(), 25000);

        function shouldRefreshCurrentView(payload) {
            const controller = action.currentController;
            if (!controller) {
                return false;
            }
            const resModel = controller.props?.resModel;
            const viewType = controller.view?.type;
            const resId = controller.props?.resId;

            if (resModel === "equipment.loan") {
                if (viewType === "form") {
                    // After saving a "New" record, controller.props.resId may stay undefined while URL hash updates to #id=...
                    const hashId = Number(
                        new URLSearchParams((window.location.hash || "").replace(/^#/, "")).get("id")
                    );
                    const currentId = resId || hashId || 0;
                    return Boolean(currentId && currentId === payload.loan_id);
                }
                return true;
            }
            if (resModel === "equipment.item") {
                return viewType !== "form" || Boolean(resId);
            }
            if (resModel === "equipment.incident") {
                if (viewType === "form") {
                    const hashId = Number(
                        new URLSearchParams((window.location.hash || "").replace(/^#/, "")).get("id")
                    );
                    const currentId = resId || hashId || 0;
                    return Boolean(currentId && currentId === payload.incident_id);
                }
                return true;
            }
            return false;
        }

        bus_service.addEventListener("notification", ({ detail: notifications }) => {
            const loanUpdates = (notifications || []).filter(
                (n) => n && n.type === "equipment_loan_updated" && n.payload
            );
            const incidentUpdates = (notifications || []).filter(
                (n) => n && n.type === "equipment_incident_paid" && n.payload
            );

            if (loanUpdates.length) {
                const lastPayload = loanUpdates[loanUpdates.length - 1].payload;
                notification.add(
                    `Phiếu ${lastPayload.name} vừa chuyển sang: ${lastPayload.state_label}`,
                    { type: "info", sticky: false }
                );
            }
            if (incidentUpdates.length) {
                const lastInc = incidentUpdates[incidentUpdates.length - 1].payload;
                notification.add(
                    `Biên bản ${lastInc.name}: ${lastInc.payment_status_label} (${Number(lastInc.paid_amount || 0).toLocaleString("vi-VN")} đ)`,
                    { type: "success", sticky: false }
                );
            }

            const allUpdates = [...loanUpdates, ...incidentUpdates];
            if (allUpdates.length) {
                scheduleRefreshMenuCounts(200);
            }
            if (allUpdates.some((n) => shouldRefreshCurrentView(n.payload))) {
                clearTimeout(reloadTimer);
                reloadTimer = setTimeout(() => {
                    action.doAction({ type: "ir.actions.client", tag: "soft_reload" });
                }, 150);
            }
        });
    },
};

registry.category("services").add("equipment_loan_realtime", equipmentLoanRealtimeService);
