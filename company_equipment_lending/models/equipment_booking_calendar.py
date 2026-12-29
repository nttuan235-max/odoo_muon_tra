# -*- coding: utf-8 -*-
from odoo import fields, models, tools


class EquipmentBookingCalendar(models.Model):
    _name = 'equipment.booking.calendar'
    _description = 'Lịch đặt & mượn thiết bị'
    _rec_name = 'display_label'
    _auto = False  # SQL View chỉ đọc, không tạo bảng vật lý
    _order = 'date_from desc, item_id'

    # Các trường ánh xạ từ SQL View để hiển thị trên Calendar/Tree
    item_id = fields.Many2one('equipment.item', string='Thiết bị', readonly=True)
    serial_number = fields.Char(string='Số Serial', readonly=True)
    category_id = fields.Many2one('equipment.category', string='Loại thiết bị', readonly=True)
    branch_id = fields.Many2one('equipment.branch', string='Chi nhánh', readonly=True)
    date_from = fields.Date(string='Từ ngày', readonly=True)
    date_to = fields.Date(string='Đến ngày', readonly=True)
    quantity = fields.Integer(string='Số lượng', readonly=True)
    loan_state = fields.Selection(
        [
            ('submitted', 'Chờ duyệt'),
            ('approved', 'Đã duyệt (Giữ chỗ)'),
            ('borrowed', 'Đang mượn'),
            ('overdue', 'Quá hạn'),
            ('return_requested', 'Chờ xác nhận trả'),
        ],
        string='Trạng thái',
        readonly=True,
    )
    display_label = fields.Char(string='Thiết bị & Serial', readonly=True)

    # Khởi tạo / cập nhật SQL View tổng hợp các dòng phiếu đang giữ chỗ hoặc đang mượn
    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT
                    l.id AS id,
                    l.item_id AS item_id,
                    i.serial_number AS serial_number,
                    i.category_id AS category_id,
                    loan.branch_id AS branch_id,
                    loan.date_from AS date_from,
                    loan.date_to AS date_to,
                    l.quantity AS quantity,
                    loan.state AS loan_state,
                    CASE
                        WHEN i.serial_number IS NOT NULL AND i.serial_number != ''
                        THEN CONCAT(i.name, ' [', i.serial_number, ']')
                        ELSE CONCAT(i.name, ' (SL: ', l.quantity, ')')
                    END AS display_label
                FROM equipment_loan_line l
                JOIN equipment_loan loan ON loan.id = l.loan_id
                JOIN equipment_item i ON i.id = l.item_id
                WHERE loan.state IN ('submitted', 'approved', 'borrowed', 'overdue', 'return_requested')
            )
        """ % self._table)
