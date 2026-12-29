# -*- coding: utf-8 -*-
from odoo import api, fields, models


class EquipmentCategory(models.Model):
    _name = 'equipment.category'
    _description = 'Loại thiết bị nội bộ'
    _order = 'name'

    name = fields.Char(string='Tên loại thiết bị', required=True)
    code = fields.Char(string='Mã loại', required=True)
    tracking_mode = fields.Selection(
        [
            ('serial', 'Đơn chiếc theo Serial'),
            ('quantity', 'Theo số lượng'),
        ],
        string='Kiểu theo dõi',
        required=True,
        default='serial',
        help='Đơn chiếc theo Serial: mỗi thiết bị quản lý riêng biệt (Laptop, Máy chiếu).\n'
             'Theo số lượng: quản lý theo tồn khả dụng trong khoảng thời gian (Chuột, Dây cáp).',
    )
    max_loan_days = fields.Integer(
        string='Số ngày mượn tối đa',
        default=7,
        help='Số ngày mượn tối đa mặc định cho loại thiết bị này. Đặt 0 nếu không giới hạn.',
    )
    spec_profile = fields.Selection(
        [
            ('computer', 'Máy tính / Laptop (CPU, RAM, Ổ cứng, Màn hình)'),
            ('projector', 'Máy chiếu / Thiết bị hình ảnh (Độ phân giải, Độ sáng)'),
            ('accessory', 'Phụ kiện / Khác (Màu sắc, Phụ kiện, Thông số khác)'),
        ],
        string='Nhóm thông số kỹ thuật',
        default='accessory',
        required=True,
    )
    description = fields.Text(string='Mô tả')
    active = fields.Boolean(string='Đang hoạt động', default=True)
    spec_template_ids = fields.One2many(
        'equipment.category.spec.line',
        'category_id',
        string='Cấu hình thông số chi tiết',
    )
    item_ids = fields.One2many('equipment.item', 'category_id', string='Thiết bị')
    item_count = fields.Integer(string='Số thiết bị', compute='_compute_item_count')

    _sql_constraints = [
        ('code_uniq', 'unique(code)', 'Mã loại thiết bị phải là duy nhất!'),
        ('max_loan_days_non_negative', 'CHECK(max_loan_days >= 0)', 'Số ngày mượn tối đa không được âm!'),
    ]

    @api.depends('item_ids')
    def _compute_item_count(self):
        for cat in self:
            cat.item_count = len(cat.item_ids)


class EquipmentCategorySpecLine(models.Model):
    _name = 'equipment.category.spec.line'
    _description = 'Thuộc tính thông số kỹ thuật theo loại thiết bị'
    _order = 'sequence, id'

    category_id = fields.Many2one('equipment.category', string='Loại thiết bị', required=True, ondelete='cascade')
    sequence = fields.Integer(string='Thứ tự', default=10)
    name = fields.Char(string='Tên thông số / trường', required=True)
    default_placeholder = fields.Char(string='Gợi ý nhập (Placeholder)')
