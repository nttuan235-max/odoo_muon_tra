/** @odoo-module **/

import { Component, useState, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class EquipmentAiChatSystray extends Component {
    setup() {
        this.rpc = useService("rpc");
        this.action = useService("action");
        this.messagesEndRef = useRef("messagesEnd");
        this.state = useState({
            open: false,
            loading: false,
            aiEnabled: true,
            isAdmin: false,
            input: "",
            messages: [
                {
                    role: "assistant",
                    content:
                        "Xin chào! Mình là Trợ lý AI Thiết bị (Gemini). Bạn có thể hỏi tồn kho, kiểm tra phiếu quá hạn / hóa đơn nợ, hoặc nhờ mình tạo nháp phiếu mượn.",
                    draft_action: null,
                },
            ],
        });
    }

    async toggleOpen() {
        this.state.open = !this.state.open;
        if (this.state.open) {
            await this.refreshStatus();
        }
    }

    async refreshStatus() {
        try {
            const st = await this.rpc("/company_equipment_lending/ai/status", {});
            if (st) {
                this.state.aiEnabled = Boolean(st.ai_enabled);
                this.state.isAdmin = Boolean(st.is_admin);
            }
        } catch (_err) {
            // Keep current status on transient network failure
        }
    }

    async toggleAiEnabled() {
        try {
            const res = await this.rpc("/company_equipment_lending/ai/toggle", {
                enabled: !this.state.aiEnabled,
            });
            if (res && res.ok) {
                this.state.aiEnabled = Boolean(res.ai_enabled);
            }
        } catch (_err) {
            // Ignore toggle error
        }
    }

    onKeyDown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.sendMessage();
        }
    }

    useQuickPrompt(text) {
        this.state.input = text;
        this.sendMessage();
    }

    async sendMessage() {
        const text = (this.state.input || "").trim();
        if (!text || this.state.loading || !this.state.aiEnabled) {
            return;
        }
        const history = this.state.messages.map((m) => ({
            role: m.role,
            content: m.content,
        }));
        this.state.messages.push({ role: "user", content: text, draft_action: null });
        this.state.input = "";
        this.state.loading = true;

        try {
            const res = await this.rpc("/company_equipment_lending/ai/chat", {
                message: text,
                history,
            });
            if (res && typeof res.ai_enabled === "boolean") {
                this.state.aiEnabled = res.ai_enabled;
            }
            if (res && res.ok) {
                this.state.messages.push({
                    role: "assistant",
                    content: res.reply || "",
                    draft_action: res.draft_action || null,
                });
            } else {
                this.state.messages.push({
                    role: "assistant",
                    content: (res && res.error) || "Không thể xử lý yêu cầu lúc này.",
                    draft_action: null,
                });
            }
        } catch (err) {
            this.state.messages.push({
                role: "assistant",
                content: "Lỗi kết nối tới máy chủ Odoo.",
                draft_action: null,
            });
        } finally {
            this.state.loading = false;
            setTimeout(() => {
                if (this.messagesEndRef.el) {
                    this.messagesEndRef.el.scrollIntoView({ behavior: "smooth" });
                }
            }, 50);
        }
    }

    async openDraftLoan(draft) {
        if (!draft) {
            return;
        }
        const ctx = {};
        if (draft.branch_id) {
            ctx.default_branch_id = draft.branch_id;
        }
        const extraLines = [];
        if (Array.isArray(draft.extra_items)) {
            for (const entry of draft.extra_items) {
                if (entry && entry.item_id) {
                    extraLines.push([0, 0, {
                        item_id: entry.item_id,
                        quantity: Math.max(1, parseInt(entry.quantity || 1, 10) || 1),
                    }]);
                }
            }
        }
        if (draft.item_id && !extraLines.some((cmd) => cmd[2].item_id === draft.item_id)) {
            extraLines.push([0, 0, { item_id: draft.item_id, quantity: 1 }]);
        }

        if (draft.kit_id) {
            ctx.default_kit_id = draft.kit_id;
            ctx.default_kit_qty = 1;
            if (extraLines.length) {
                ctx.default_extra_line_ids = extraLines;
            }
        } else if (extraLines.length) {
            ctx.default_line_ids = extraLines;
        }
        if (draft.date_from) {
            ctx.default_date_from = draft.date_from;
        }
        if (draft.date_to) {
            ctx.default_date_to = draft.date_to;
        }
        if (draft.purpose) {
            ctx.default_purpose = draft.purpose;
        }
        this.state.open = false;
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Phiếu mượn thiết bị (AI tạo nháp)",
            res_model: "equipment.loan",
            view_mode: "form",
            views: [[false, "form"]],
            target: "current",
            context: ctx,
        });
    }
}

EquipmentAiChatSystray.template = "company_equipment_lending.EquipmentAiChatSystray";

registry.category("systray").add(
    "company_equipment_lending.ai_chat",
    { Component: EquipmentAiChatSystray },
    { sequence: 35 }
);
