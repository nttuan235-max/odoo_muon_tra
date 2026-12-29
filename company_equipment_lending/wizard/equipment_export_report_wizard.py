# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields, models, _
from odoo.exceptions import ValidationError


class EquipmentExportReportWizard(models.TransientModel):
    _name = 'equipment.export.report.wizard'
    _description = 'Wizard Xuất báo cáo Excel mượn trả & sự cố'

    date_from = fields.Date(
        string='Từ ngày',
        required=True,
        default=lambda self: fields.Date.context_today(self) - timedelta(days=30),
    )
    date_to = fields.Date(
        string='Đến ngày',
        required=True,
        default=fields.Date.context_today,
    )
    branch_id = fields.Many2one('equipment.branch', string='Chi nhánh (tất cả nếu bỏ trống)')

    def action_export_excel(self):
        self.ensure_one()
        if self.date_to < self.date_from:
            raise ValidationError(_('Đến ngày phải lớn hơn hoặc bằng Từ ngày!'))
        url = f'/company_equipment_lending/export_excel?date_from={self.date_from}&date_to={self.date_to}'
        if self.branch_id:
            url += f'&branch_id={self.branch_id.id}'
        return {
            'type': 'ir.actions.act_url',
            'url': url,
            'target': 'self',
        }
