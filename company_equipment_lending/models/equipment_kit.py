# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class EquipmentKit(models.Model):
    _name = 'equipment.kit'
    _description = 'Bộ thiết bị (Combo Kit)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    # 1. Thông tin định danh Bộ thiết bị (Combo Kit) & chi nhánh sở hữu
    name = fields.Char(string='Tên bộ thiết bị', required=True, tracking=True)
    code = fields.Char(
        string='Mã bộ',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    branch_id = fields.Many2one(
        'equipment.branch',
        string='Chi nhánh',
        required=True,
        default=lambda self: self.env.user.equipment_branch_id or self.env['equipment.branch'].search([], limit=1),
        tracking=True,
    )
    image_1920 = fields.Image(string='Ảnh đại diện bộ', max_width=1920, max_height=1920)
    active = fields.Boolean(string='Đang hoạt động', default=True, tracking=True)
    note = fields.Text(string='Mô tả / Ghi chú')
    # 2. Danh sách thành phần & trạng thái sẵn sàng của cả bộ
    line_ids = fields.One2many(
        'equipment.kit.line',
        'kit_id',
        string='Thiết bị thành phần',
        copy=True,
    )
    selected_item_ids = fields.Many2many(
        'equipment.item',
        compute='_compute_selected_item_ids',
        string='Thiết bị đã chọn',
    )
    line_count = fields.Integer(string='Số món', compute='_compute_availability')
    is_complete_available = fields.Boolean(
        string='Đủ bộ sẵn sàng',
        compute='_compute_availability',
    )
    missing_summary = fields.Char(
        string='Tình trạng thiếu / bảo trì',
        compute='_compute_availability',
    )

    @api.depends('line_ids.item_id')
    def _compute_selected_item_ids(self):
        for kit in self:
            kit.selected_item_ids = kit.line_ids.mapped('item_id')

    # 3. Tính toán xem tất cả món trong bộ có đủ số lượng & sẵn sàng xuất ngay không
    @api.depends(
        'line_ids',
        'line_ids.item_id',
        'line_ids.quantity',
        'line_ids.item_id.state',
        'line_ids.item_id.available_qty',
        'line_ids.item_id.has_overdue_loan',
    )
    def _compute_availability(self):
        for kit in self:
            kit.line_count = len(kit.line_ids)
            if not kit.line_ids:
                kit.is_complete_available = False
                kit.missing_summary = _('Chưa cấu hình thiết bị trong bộ')
                continue
            missing = []
            for line in kit.line_ids:
                item = line.item_id
                if not item:
                    continue
                if item.state in ('maintenance', 'retired'):
                    label = dict(item._fields['state'].selection).get(item.state, item.state)
                    missing.append(f'{item.name} ({label})')
                elif item.has_overdue_loan:
                    missing.append(_('%s (quá hạn chưa trả)') % item.name)
                elif item.available_qty < (line.quantity or 1):
                    missing.append(_('%s (còn %s, cần %s)') % (item.name, item.available_qty, line.quantity or 1))
            kit.is_complete_available = not missing
            kit.missing_summary = ', '.join(missing) if missing else False

    # 4. Tự sinh mã bộ KIT/YYYY/XXXX và kiểm tra các món trong bộ phải cùng chi nhánh
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', _('New')) == _('New'):
                vals['code'] = self.env['ir.sequence'].next_by_code('equipment.kit') or _('New')
        return super().create(vals_list)

    @api.constrains('branch_id', 'line_ids')
    def _check_lines_branch(self):
        for kit in self:
            for line in kit.line_ids:
                if line.item_id and line.item_id.branch_id != kit.branch_id:
                    raise ValidationError(
                        _('Thiết bị "%s" thuộc chi nhánh "%s", không khớp với chi nhánh "%s" của bộ!')
                        % (line.item_id.display_name, line.item_id.branch_id.name, kit.branch_id.name)
                    )

    # 5. Mở nhanh form Phiếu mượn đã điền sẵn Bộ thiết bị này
    def action_quick_borrow_kit(self):
        """Mở nhanh form tạo Phiếu mượn đã chọn sẵn Bộ thiết bị này."""
        self.ensure_one()
        return {
            'name': _('Mượn bộ: %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.loan',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_branch_id': self.branch_id.id,
                'default_kit_id': self.id,
                'default_kit_qty': 1,
            },
        }


class EquipmentKitLine(models.Model):
    _name = 'equipment.kit.line'
    _description = 'Thành phần trong Bộ thiết bị'
    _order = 'sequence, id'

    _sql_constraints = [
        ('kit_item_uniq', 'unique(kit_id, item_id)', 'Mỗi thiết bị chỉ được khai báo 1 dòng trong cùng một bộ!'),
    ]

    # Chi tiết từng thiết bị thành phần thuộc một Bộ thiết bị
    sequence = fields.Integer(string='Thứ tự', default=10)
    kit_id = fields.Many2one('equipment.kit', string='Bộ thiết bị', required=True, ondelete='cascade')
    item_id = fields.Many2one('equipment.item', string='Thiết bị', required=True)
    tracking_mode = fields.Selection(related='item_id.tracking_mode', readonly=True)
    item_state = fields.Selection(related='item_id.state', string='Trạng thái', readonly=True)
    available_qty = fields.Integer(related='item_id.available_qty', string='Khả dụng', readonly=True)
    quantity = fields.Integer(string='Số lượng / bộ', required=True, default=1)
    allow_single_loan = fields.Boolean(
        related='item_id.allow_single_loan',
        string='Cho phép mượn lẻ',
        readonly=False,
    )

    @api.onchange('item_id')
    def _onchange_item_id(self):
        if self.item_id and self.item_id.tracking_mode == 'serial':
            self.quantity = 1

    @api.constrains('quantity', 'item_id')
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_('Số lượng thành phần trong bộ phải lớn hơn 0!'))
            if line.item_id.tracking_mode == 'serial' and line.quantity != 1:
                raise ValidationError(
                    _('Thiết bị theo dõi theo Serial "%s" trong bộ chỉ được có số lượng bằng 1!')
                    % line.item_id.display_name
                )
