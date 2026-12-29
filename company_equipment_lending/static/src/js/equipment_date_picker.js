/** @odoo-module **/

import { registry } from "@web/core/registry";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";
import { useService } from "@web/core/utils/hooks";
import { useState } from "@odoo/owl";

function getTodayISO() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export class EquipmentItemKanbanController extends KanbanController {
    setup() {
        super.setup();
        this.actionService = useService("action");
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            checkDate: this.props.context.check_date || getTodayISO(),
        });
    }

    async onOpenBookingCalendar() {
        await this.actionService.doAction("company_equipment_lending.action_equipment_booking_calendar");
    }

    async onOpen3DShowcase() {
        const items = await this.orm.searchRead(
            "equipment.item",
            [["has_model_3d", "=", true]],
            ["id", "name"],
            { limit: 1 }
        );
        if (!items.length) {
            this.notification.add("Chưa có thiết bị nào được gắn mô hình 3D (.glb).", { type: "warning" });
            return;
        }
        const action = await this.orm.call("equipment.item", "action_open_3d_viewer", [[items[0].id]]);
        await this.actionService.doAction(action);
    }

    async onCheckDateChange(ev) {
        const checkDate = ev.target.value || getTodayISO();
        this.state.checkDate = checkDate;
        await this.model.load({
            context: { ...this.props.context, check_date: checkDate },
        });
    }

    async onResetToday() {
        const today = getTodayISO();
        this.state.checkDate = today;
        await this.model.load({
            context: { ...this.props.context, check_date: today },
        });
    }
}
EquipmentItemKanbanController.template = "company_equipment_lending.EquipmentKanbanView";

export class EquipmentItemListController extends ListController {
    setup() {
        super.setup();
        this.actionService = useService("action");
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            checkDate: this.props.context.check_date || getTodayISO(),
        });
    }

    async onOpenBookingCalendar() {
        await this.actionService.doAction("company_equipment_lending.action_equipment_booking_calendar");
    }

    async onOpen3DShowcase() {
        const items = await this.orm.searchRead(
            "equipment.item",
            [["has_model_3d", "=", true]],
            ["id", "name"],
            { limit: 1 }
        );
        if (!items.length) {
            this.notification.add("Chưa có thiết bị nào được gắn mô hình 3D (.glb).", { type: "warning" });
            return;
        }
        const action = await this.orm.call("equipment.item", "action_open_3d_viewer", [[items[0].id]]);
        await this.actionService.doAction(action);
    }

    async onCheckDateChange(ev) {
        const checkDate = ev.target.value || getTodayISO();
        this.state.checkDate = checkDate;
        await this.model.load({
            context: { ...this.props.context, check_date: checkDate },
        });
    }

    async onResetToday() {
        const today = getTodayISO();
        this.state.checkDate = today;
        await this.model.load({
            context: { ...this.props.context, check_date: today },
        });
    }
}
EquipmentItemListController.template = "company_equipment_lending.EquipmentListView";

registry.category("views").add("equipment_item_kanban", {
    ...kanbanView,
    Controller: EquipmentItemKanbanController,
});

registry.category("views").add("equipment_item_list", {
    ...listView,
    Controller: EquipmentItemListController,
});
