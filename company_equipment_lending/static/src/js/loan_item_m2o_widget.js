/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Many2OneField } from "@web/views/fields/many2one/many2one_field";
import { Many2XAutocomplete } from "@web/views/fields/relational_utils";

/**
 * Custom Autocomplete for equipment.loan.line.item_id.
 * Groups equipment options by branch with bold visual branch headers so users
 * can clearly distinguish same-named items across branches.
 */
export class EquipmentLoanItemAutocomplete extends Many2XAutocomplete {
    async loadOptionsSource(request) {
        if (this.lastProm) {
            this.lastProm.abort(false);
        }
        let domain = this.props.getDomain();
        if (request && request.trim()) {
            const term = request.trim();
            domain = [
                ...domain,
                "|",
                "|",
                ["name", "ilike", term],
                ["code", "ilike", term],
                ["serial_number", "ilike", term],
            ];
        }
        this.lastProm = this.orm.searchRead(
            this.props.resModel,
            domain,
            ["id", "display_name", "branch_id", "available_qty"],
            {
                limit: 50,
                order: "branch_id, name",
                context: this.props.context,
            }
        );
        const records = await this.lastProm;

        const grouped = new Map();
        for (const rec of records) {
            const branchKey = rec.branch_id ? rec.branch_id[0] : 0;
            const branchName = rec.branch_id ? rec.branch_id[1] : "Khác";
            if (!grouped.has(branchKey)) {
                grouped.set(branchKey, { branchName, items: [] });
            }
            grouped.get(branchKey).items.push(rec);
        }

        const options = [];
        for (const { branchName, items } of grouped.values()) {
            options.push({
                label: `── ${branchName} ──`,
                classList: "o_eq_dropdown_branch_header",
                action: () => {},
            });
            for (const rec of items) {
                options.push({
                    value: rec.id,
                    label: `${rec.display_name} (Còn: ${rec.available_qty})`,
                    branchVal: rec.branch_id || false,
                    classList: "o_eq_dropdown_item_option",
                });
            }
        }
        return options;
    }

    async onSelect(option, params = {}) {
        if (option.action) {
            return option.action(params);
        }
        // Keep the clean display_name without the "(Còn: X)" suffix in the field value
        const cleanLabel = option.label.replace(/\s*\(Còn:\s*\d+\)\s*$/, "");
        const record = {
            id: option.value,
            name: cleanLabel,
            branchVal: option.branchVal || false,
        };
        await this.props.update([record], params);
    }
}

/**
 * Custom Many2One widget for equipment.loan.line.item_id.
 * Dynamically excludes items already selected on other lines of the same loan
 * so users cannot pick the same item twice from the dropdown.
 */
export class EquipmentLoanItemMany2One extends Many2OneField {
    setup() {
        super.setup();
        const origUpdate = this.update;
        this.update = async (value, params = {}) => {
            const branchVal = Array.isArray(value) && value[0] ? value[0].branchVal : false;
            const res = await origUpdate(value, params);
            const root = this.props.record?.model?.root;
            if (branchVal && root && !root.data?.branch_id) {
                await root.update({ branch_id: branchVal });
            }
            return res;
        };
    }

    getDomain() {
        const domain = super.getDomain();
        const lineRecords = this.props.record?.model?.root?.data?.line_ids?.records;
        if (!Array.isArray(lineRecords)) {
            return domain;
        }
        const currentId = this.props.record.id;
        const selectedItemIds = [];
        for (const line of lineRecords) {
            if (line.id === currentId) {
                continue;
            }
            const itemVal = line.data?.item_id;
            const itemId = Array.isArray(itemVal) ? itemVal[0] : itemVal;
            if (typeof itemId === "number" && itemId > 0) {
                selectedItemIds.push(itemId);
            }
        }
        if (selectedItemIds.length) {
            return [...domain, ["id", "not in", selectedItemIds]];
        }
        return domain;
    }
}

EquipmentLoanItemMany2One.components = {
    ...Many2OneField.components,
    Many2XAutocomplete: EquipmentLoanItemAutocomplete,
};

registry.category("fields").add("equipment_loan_item_m2o", EquipmentLoanItemMany2One);
registry.category("fields").add("list.equipment_loan_item_m2o", EquipmentLoanItemMany2One);
