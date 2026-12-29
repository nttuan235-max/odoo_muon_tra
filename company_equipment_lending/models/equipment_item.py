# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class EquipmentItem(models.Model):
    _name = 'equipment.item'
    _description = 'Thiết bị nội bộ dùng chung'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'code, name'

    # 1. Thông tin định danh, phân loại, chi nhánh & cấu hình tiền phạt thiết bị
    name = fields.Char(string='Tên thiết bị', required=True, tracking=True)
    code = fields.Char(
        string='Mã tài sản',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    serial_number = fields.Char(string='Số Serial', copy=False, tracking=True)
    branch_id = fields.Many2one(
        'equipment.branch',
        string='Chi nhánh',
        required=True,
        tracking=True,
    )
    category_id = fields.Many2one(
        'equipment.category',
        string='Loại thiết bị',
        required=True,
        tracking=True,
    )
    tracking_mode = fields.Selection(
        related='category_id.tracking_mode',
        string='Kiểu theo dõi',
        store=True,
        readonly=True,
    )
    total_qty = fields.Integer(string='Tổng số lượng', default=1, required=True, tracking=True)
    borrowed_qty = fields.Integer(
        string='Đang mượn',
        compute='_compute_quantities',
        store=True,
    )
    maintenance_qty = fields.Integer(
        string='Đang bảo trì / hỏng',
        compute='_compute_quantities',
        store=True,
    )
    has_overdue_loan = fields.Boolean(
        string='Đang bị quá hạn',
        compute='_compute_quantities',
        store=True,
    )
    available_qty = fields.Integer(
        string='Khả dụng hiện tại',
        compute='_compute_quantities',
        store=True,
    )
    date_available_qty = fields.Integer(
        string='Khả dụng ngày xem',
        compute='_compute_date_availability',
    )
    date_status = fields.Selection(
        [
            ('available', 'Sẵn sàng'),
            ('booked', 'Đã đặt / Bận'),
            ('overdue', 'Đã quá hạn'),
            ('maintenance', 'Bảo trì / Hỏng'),
            ('retired', 'Thanh lý'),
        ],
        string='Trạng thái ngày xem',
        compute='_compute_date_availability',
    )
    upcoming_booking_info = fields.Char(
        string='Lịch đã đặt',
        compute='_compute_date_availability',
    )
    state = fields.Selection(
        [
            ('available', 'Sẵn sàng'),
            ('borrowed', 'Đang mượn'),
            ('maintenance', 'Bảo trì / Hỏng'),
            ('retired', 'Thanh lý / Ngừng dùng'),
        ],
        string='Trạng thái',
        default='available',
        required=True,
        tracking=True,
    )
    current_holder_id = fields.Many2one(
        'res.users',
        string='Người đang giữ',
        readonly=True,
        tracking=True,
    )
    current_loan_id = fields.Many2one(
        'equipment.loan',
        string='Phiếu mượn hiện tại',
        readonly=True,
    )
    condition_note = fields.Text(string='Ghi chú tình trạng')
    loss_penalty_amount = fields.Float(
        string='Tiền phạt nếu mất',
        default=0.0,
        tracking=True,
        help='Số tiền phạt/đền bù mặc định nếu thiết bị bị mất (tự động điền vào chi phí dự kiến trên biên bản sự cố).',
    )
    damage_penalty_amount = fields.Float(
        string='Phí hỏng hóc mặc định',
        default=0.0,
        tracking=True,
        help='Số tiền phạt/sửa chữa mặc định nếu thiết bị bị hư hỏng khi nhận trả.',
    )
    late_fee_per_day = fields.Float(
        string='Phí trả muộn / ngày',
        default=0.0,
        tracking=True,
        help='Số tiền phạt cộng thêm cho mỗi ngày trả trễ (tính theo ngày thực tế trả trừ hạn trả dự kiến).',
    )
    spec_profile = fields.Selection(
        related='category_id.spec_profile',
        string='Nhóm thông số',
        readonly=True,
    )
    spec_value_ids = fields.One2many(
        'equipment.item.spec.value',
        'item_id',
        string='Chi tiết thông số thiết bị',
    )
    spec_color = fields.Char(string='Màu sắc', tracking=True)
    spec_cpu = fields.Char(string='CPU / Vi xử lý', tracking=True)
    spec_ram = fields.Char(string='RAM / Bộ nhớ', tracking=True)
    spec_storage = fields.Char(string='Ổ cứng / Lưu trữ', tracking=True)
    spec_screen = fields.Char(string='Màn hình / Kích thước', tracking=True)
    spec_accessories = fields.Char(string='Phụ kiện đi kèm', tracking=True)
    spec_other = fields.Char(string='Đặc điểm / Thông số khác', tracking=True)
    last_condition = fields.Selection(
        [
            ('good', 'Tốt / Nguyên vẹn'),
            ('minor_wear', 'Trầy xước nhẹ'),
            ('damaged', 'Hư hỏng / Có lỗi'),
        ],
        string='Tình trạng thực tế gần nhất',
        default='good',
        tracking=True,
    )
    last_condition_photo = fields.Image(string='Ảnh tình trạng gần nhất', max_width=1024, max_height=1024)
    allow_single_loan = fields.Boolean(
        string='Cho phép mượn lẻ',
        default=True,
        tracking=True,
        help='Nếu tắt, nhân viên chỉ có thể mượn thiết bị này thông qua Bộ thiết bị (Combo Kit).',
    )
    kit_line_ids = fields.One2many(
        'equipment.kit.line',
        'item_id',
        string='Thuộc bộ thiết bị',
    )
    kit_ids = fields.Many2many(
        'equipment.kit',
        string='Bộ thiết bị (Combo)',
        compute='_compute_kit_ids',
        store=True,
    )
    kit_count = fields.Integer(
        string='Số bộ (Combo)',
        compute='_compute_kit_ids',
        store=True,
    )
    image_1920 = fields.Image(string='Ảnh thiết bị', max_width=1920, max_height=1920)
    model_3d = fields.Binary(string='File mô hình 3D (.glb)', attachment=True)
    model_3d_filename = fields.Char(string='Tên file 3D')
    has_model_3d = fields.Boolean(string='Có mô hình 3D', compute='_compute_has_model_3d', store=True)
    active = fields.Boolean(string='Đang hoạt động', default=True)
    loan_line_ids = fields.One2many('equipment.loan.line', 'item_id', string='Lịch sử mượn')
    loan_count = fields.Integer(string='Số lượt mượn', compute='_compute_loan_count')
    incident_ids = fields.One2many('equipment.incident', 'item_id', string='Lịch sử sự cố')
    incident_count = fields.Integer(string='Số sự cố', compute='_compute_incident_count')

    _sql_constraints = [
        ('code_uniq', 'unique(code)', 'Mã tài sản phải là duy nhất!'),
        ('total_qty_non_negative', 'CHECK(total_qty >= 0)', 'Tổng số lượng phải lớn hơn hoặc bằng 0!'),
    ]

    @api.depends('kit_line_ids.kit_id')
    def _compute_kit_ids(self):
        for item in self:
            kits = item.kit_line_ids.mapped('kit_id')
            item.kit_ids = kits
            item.kit_count = len(kits)

    # 2. Tự động nạp thông số kỹ thuật mẫu khi chọn/đồng bộ Loại thiết bị
    @api.onchange('category_id')
    def _onchange_category_id_specs(self):
        if not self.category_id:
            return
        existing_by_line = {
            v.spec_line_id.id: v for v in self.spec_value_ids if v.spec_line_id
        }
        new_commands = []
        for v in self.spec_value_ids:
            if v.spec_line_id and v.spec_line_id.category_id != self.category_id and not v.value:
                new_commands.append((2, v.id, 0))
        for tmpl in self.category_id.spec_template_ids:
            if tmpl.id not in existing_by_line:
                new_commands.append((0, 0, {
                    'spec_line_id': tmpl.id,
                    'sequence': tmpl.sequence,
                    'name': tmpl.name,
                    'value': '',
                }))
        if new_commands:
            self.spec_value_ids = new_commands

    def action_sync_category_specs(self):
        """Đồng bộ thêm các trường thông số mới cấu hình trên Loại thiết bị vào Thiết bị."""
        for item in self:
            existing_names = {(v.name or '').strip().lower() for v in item.spec_value_ids}
            existing_line_ids = {v.spec_line_id.id for v in item.spec_value_ids if v.spec_line_id}
            vals_list = []
            for tmpl in item.category_id.spec_template_ids:
                if tmpl.id in existing_line_ids or (tmpl.name or '').strip().lower() in existing_names:
                    continue
                vals_list.append({
                    'item_id': item.id,
                    'spec_line_id': tmpl.id,
                    'sequence': tmpl.sequence,
                    'name': tmpl.name,
                    'value': '',
                })
            if vals_list:
                self.env['equipment.item.spec.value'].create(vals_list)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', _('New')) == _('New'):
                vals['code'] = self.env['ir.sequence'].next_by_code('equipment.item') or _('New')
        records = super().create(vals_list)
        records.action_sync_category_specs()
        return records

    def write(self, vals):
        if 'state' in vals:
            new_state = vals['state']
            if new_state == 'borrowed' and not self.env.context.get('allow_borrowed_state'):
                raise UserError(
                    _('Không thể kéo/chuyển trực tiếp thiết bị sang "Đang mượn" khi chưa có phiếu mượn!\n'
                      'Vui lòng bấm nút "Mượn nhanh" trên thiết bị hoặc tạo Phiếu mượn để bàn giao.')
                )
            if new_state in ('available', 'retired'):
                for item in self:
                    if item.borrowed_qty > 0:
                        raise UserError(
                            _('Thiết bị "%s" đang có %s cái chưa được trả (đang mượn / quá hạn), '
                              'không thể chuyển sang trạng thái này! Vui lòng thực hiện Nhận trả trên Phiếu mượn.')
                            % (item.display_name, item.borrowed_qty)
                        )
        return super().write(vals)

    @api.constrains('serial_number', 'tracking_mode', 'total_qty')
    def _check_serial_and_qty(self):
        for item in self:
            if item.tracking_mode == 'serial':
                if not item.serial_number:
                    raise ValidationError(_('Thiết bị theo dõi theo Serial bắt buộc phải nhập Số Serial.'))
                if item.total_qty != 1:
                    raise ValidationError(_('Thiết bị theo dõi theo Serial phải có Tổng số lượng bằng 1.'))
                dup = self.search([
                    ('id', '!=', item.id),
                    ('serial_number', '=', item.serial_number),
                ], limit=1)
                if dup:
                    raise ValidationError(
                        _('Số Serial "%s" đã tồn tại trên thiết bị "%s"!') % (item.serial_number, dup.display_name)
                    )

    # 3. Tính toán tồn khả dụng thực tế & trạng thái theo ngày chọn trên lịch
    @api.depends(
        'total_qty', 'state', 'tracking_mode',
        'loan_line_ids.quantity', 'loan_line_ids.loan_id.state',
        'incident_ids.state', 'incident_ids.quantity', 'incident_ids.incident_type',
    )
    def _compute_quantities(self):
        for item in self:
            active_lines = item.sudo().loan_line_ids.filtered(
                lambda l: l.loan_id.state in ('borrowed', 'overdue', 'return_requested')
            )
            borrowed = sum(active_lines.mapped('quantity'))
            item.borrowed_qty = borrowed
            item.has_overdue_loan = any(l.loan_id.state == 'overdue' for l in active_lines)
            if item.state in ('maintenance', 'retired'):
                item.maintenance_qty = item.total_qty
                item.available_qty = 0
            else:
                open_incidents = item.sudo().incident_ids.filtered(
                    lambda inc: inc.state != 'closed' and inc.incident_type not in ('late_return', 'inter_branch')
                )
                maint = min(item.total_qty, sum(open_incidents.mapped('quantity')))
                item.maintenance_qty = maint
                item.available_qty = max(0, item.total_qty - borrowed - maint)

    @api.depends_context('check_date')
    def _compute_date_availability(self):
        """Tính khả dụng và trạng thái thiết bị theo ngày đang chọn trên lịch (context check_date)."""
        check_date_str = self.env.context.get('check_date')
        check_date = fields.Date.to_date(check_date_str) if check_date_str else fields.Date.context_today(self)
        next_day = check_date + timedelta(days=1)
        LoanLine = self.env['equipment.loan.line'].sudo()

        for item in self:
            if item.state in ('maintenance', 'retired'):
                item.date_available_qty = 0
                item.date_status = item.state
                item.upcoming_booking_info = False
                continue

            if item.has_overdue_loan:
                item.date_available_qty = 0
                item.date_status = 'overdue'
                item.upcoming_booking_info = _('Đang quá hạn chưa thu hồi')
                continue

            avail = item.get_available_qty_for_period(check_date, next_day)
            item.date_available_qty = avail
            item.date_status = 'available' if avail > 0 else 'booked'

            # Tóm tắt lịch đã đặt từ ngày check_date trở đi (ẩn danh, không lộ dữ liệu nhạy cảm)
            future_lines = LoanLine.search([
                ('item_id', '=', item.id),
                ('loan_id.state', 'in', ['approved', 'borrowed', 'overdue', 'return_requested']),
                ('loan_id.date_to', '>', check_date),
            ], order='date_from asc', limit=3)
            if future_lines:
                parts = [
                    '%s→%s (%s)' % (
                        l.loan_id.date_from.strftime('%d/%m'),
                        l.loan_id.date_to.strftime('%d/%m'),
                        l.quantity,
                    )
                    for l in future_lines
                ]
                item.upcoming_booking_info = 'Lịch bận: ' + ', '.join(parts)
            else:
                item.upcoming_booking_info = False

    # 3. Tính toán tồn khả dụng thực tế & trạng thái theo ngày chọn trên lịch
    @api.depends('model_3d')
    def _compute_has_model_3d(self):
        for item in self:
            item.has_model_3d = bool(item.model_3d)

    # 3. Tính toán tồn khả dụng thực tế & trạng thái theo ngày chọn trên lịch
    @api.depends('loan_line_ids')
    def _compute_loan_count(self):
        for item in self:
            item.loan_count = len(item.loan_line_ids)

    # 3. Tính toán tồn khả dụng thực tế & trạng thái theo ngày chọn trên lịch
    @api.depends('incident_ids')
    def _compute_incident_count(self):
        for item in self:
            item.incident_count = len(item.incident_ids)

    # 4. Tính số lượng khả dụng trong khoảng [date_from, date_to] (tính cả thời gian vận chuyển liên chi nhánh)
    def get_available_qty_for_period(self, date_from, date_to, exclude_loan_id=None):
        """Tính số lượng khả dụng của thiết bị trong khoảng [date_from, date_to].
        Phiếu đã giao nhưng chưa trả (borrowed/overdue/return_requested) sẽ chiếm chỗ ít nhất tới hôm nay.
        """
        self.ensure_one()
        if self.state in ('maintenance', 'retired'):
            return 0
        today = fields.Date.context_today(self)
        domain = [
            ('item_id', '=', self.id),
            ('loan_id.state', 'in', ['approved', 'borrowed', 'overdue', 'return_requested']),
            ('loan_id.effective_date_from', '<', date_to),
        ]
        if exclude_loan_id:
            domain.append(('loan_id', '!=', exclude_loan_id))
        candidate_lines = self.env['equipment.loan.line'].sudo().search(domain)
        booked_qty = 0
        for line in candidate_lines:
            loan = line.loan_id
            effective_end = loan.effective_date_to or loan.date_to
            if loan.state in ('borrowed', 'overdue', 'return_requested') and effective_end <= today:
                effective_end = today + timedelta(days=1)
            if effective_end > date_from:
                booked_qty += line.quantity
        return max(0, self.total_qty - self.maintenance_qty - booked_qty)

    # 5. Các nút chuyển trạng thái thiết bị (Sẵn sàng / Bảo trì / Thanh lý) & Mượn nhanh / Xem 3D / Lịch
    def action_set_available(self):
        Incident = self.env['equipment.incident'].sudo()
        today = fields.Date.context_today(self)
        for item in self:
            if item.borrowed_qty > 0:
                raise ValidationError(_('Thiết bị đang được mượn, không thể chuyển về Sẵn sàng.'))
            open_incs = Incident.search([
                '|', ('item_id', '=', item.id), ('extra_item_ids', 'in', [item.id]),
                ('state', '!=', 'closed'),
                ('incident_type', 'not in', ('late_return', 'inter_branch')),
            ])
            unpaid_incs = open_incs.filtered(lambda inc: inc.requires_payment and inc.payment_status != 'paid')
            if unpaid_incs:
                raise UserError(
                    _('Thiết bị "%s" đang có biên bản sự cố chưa thanh toán (%s). '
                      'Vui lòng xác nhận thanh toán và đóng sự cố trước khi chuyển Sẵn sàng!')
                    % (item.display_name, ', '.join(unpaid_incs.mapped('name')))
                )
            item.write({
                'state': 'available',
                'current_holder_id': False,
                'current_loan_id': False,
                'last_condition': 'good',
                'condition_note': False,
                'last_condition_photo': False,
            })
            for inc in open_incs:
                if inc.incident_type == 'loss':
                    continue
                vals = {'state': 'closed'}
                if not inc.actual_repair_date:
                    vals['actual_repair_date'] = today
                if not inc.resolution_note:
                    vals['resolution_note'] = _('Đã hoàn tất bảo trì và chuyển thiết bị về Sẵn sàng.')
                inc.write(vals)

    def action_set_maintenance(self):
        Incident = self.env['equipment.incident']
        created_or_open = Incident
        for item in self:
            if item.tracking_mode == 'serial' and item.borrowed_qty > 0:
                raise ValidationError(
                    _('Thiết bị "%s" đang được mượn, vui lòng nhận trả trên Phiếu mượn trước khi đưa vào bảo trì.')
                    % item.display_name
                )
            item.write({'state': 'maintenance'})
            open_inc = Incident.search([
                ('item_id', '=', item.id),
                ('state', '!=', 'closed'),
            ], limit=1)
            if not open_inc:
                open_inc = Incident.create({
                    'item_id': item.id,
                    'quantity': 1 if item.tracking_mode == 'serial' else max(1, item.available_qty),
                    'incident_type': 'malfunction',
                    'severity': 'medium',
                    'state': 'investigating',
                    'description': item.condition_note or _(
                        'Đưa thiết bị "%s" vào bảo trì / kiểm tra kỹ thuật.'
                    ) % item.display_name,
                    'photo': item.last_condition_photo or False,
                })
            created_or_open |= open_inc

        if len(self) == 1 and created_or_open:
            return {
                'name': _('Biên bản sự cố / Bảo trì thiết bị'),
                'type': 'ir.actions.act_window',
                'res_model': 'equipment.incident',
                'res_id': created_or_open[0].id,
                'view_mode': 'form',
                'target': 'new',
            }

    def action_set_retired(self):
        if not self.env.user.has_group('company_equipment_lending.group_equipment_admin'):
            raise AccessError(_('Chỉ Quản trị viên thiết bị mới có quyền thanh lý thiết bị!'))
        for item in self:
            if item.borrowed_qty > 0:
                raise ValidationError(_('Thiết bị đang được mượn, không thể thanh lý.'))
            item.write({
                'state': 'retired',
                'current_holder_id': False,
                'current_loan_id': False,
            })

    def action_quick_borrow(self):
        """Mở nhanh form tạo Phiếu mượn.
        Nếu thiết bị đang bận ở ngày xem, tự động đặt ngày mượn mặc định = ngày trả muộn nhất + 1 ngày.
        Chặn nếu thiết bị đang quá hạn chưa thu hồi.
        """
        self.ensure_one()
        if self.state in ('maintenance', 'retired'):
            raise UserError(_('Thiết bị "%s" đang ở trạng thái Bảo trì hoặc Thanh lý, không thể đặt mượn!') % self.display_name)
        if self.has_overdue_loan:
            raise UserError(_('Thiết bị "%s" đang có phiếu quá hạn chưa trả, tạm khóa đặt lịch trước cho đến khi thu hồi xong!') % self.display_name)
        if not self.allow_single_loan:
            kit_names = ', '.join(self.kit_line_ids.mapped('kit_id.name')) or _('Bộ thiết bị (Combo)')
            raise UserError(
                _('Thiết bị "%s" hiện chỉ cho phép mượn theo Bộ (%s), không hỗ trợ mượn lẻ!')
                % (self.display_name, kit_names)
            )

        today = fields.Date.context_today(self)
        check_date_str = self.env.context.get('check_date')
        start_date = fields.Date.to_date(check_date_str) if check_date_str else today
        avail = self.get_available_qty_for_period(start_date, start_date + timedelta(days=1))

        if avail <= 0:
            active_lines = self.env['equipment.loan.line'].sudo().search([
                ('item_id', '=', self.id),
                ('loan_id.state', 'in', ['approved', 'borrowed', 'overdue', 'return_requested']),
            ])
            max_end = max(active_lines.mapped('loan_id.date_to')) if active_lines else start_date
            candidate = max(max_end, today) + timedelta(days=1)
            # Đảm bảo tìm được ngày đầu tiên thực sự trống
            for _i in range(365):
                if self.get_available_qty_for_period(candidate, candidate + timedelta(days=1)) > 0:
                    break
                candidate += timedelta(days=1)
            start_date = candidate

        return {
            'name': _('Tạo nhanh phiếu mượn'),
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.loan',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_branch_id': self.branch_id.id,
                'default_borrower_id': self.env.user.id,
                'default_date_from': start_date,
                'default_date_to': start_date + timedelta(days=3),
                'default_line_ids': [(0, 0, {'item_id': self.id, 'quantity': 1})],
            },
        }

    def action_quick_borrow_kit(self):
        """Mở nhanh form tạo Phiếu mượn theo Bộ (Combo Kit) chứa thiết bị này."""
        self.ensure_one()
        if self.state in ('maintenance', 'retired'):
            raise UserError(_('Thiết bị "%s" đang ở trạng thái Bảo trì hoặc Thanh lý, không thể đặt mượn!') % self.display_name)
        if self.has_overdue_loan:
            raise UserError(_('Thiết bị "%s" đang có phiếu quá hạn chưa trả, tạm khóa đặt lịch trước cho đến khi thu hồi xong!') % self.display_name)
        kits = self.kit_line_ids.mapped('kit_id').filtered('active')
        if not kits:
            raise UserError(_('Thiết bị "%s" chưa được gắn vào Bộ thiết bị (Combo Kit) nào đang hoạt động.') % self.display_name)
        if len(kits) == 1:
            return kits[0].action_quick_borrow_kit()
        return {
            'name': _('Chọn Bộ thiết bị (Combo) chứa: %s') % self.display_name,
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.kit',
            'view_mode': 'kanban,tree,form',
            'domain': [('id', 'in', kits.ids)],
        }

    def action_view_kits(self):
        self.ensure_one()
        return {
            'name': _('Các Bộ thiết bị (Combo) chứa: %s') % self.display_name,
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.kit',
            'view_mode': 'kanban,tree,form',
            'domain': [('id', 'in', self.kit_ids.ids)],
        }

    def action_view_loans(self):
        self.ensure_one()
        return {
            'name': _('Lịch sử mượn thiết bị'),
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.loan.line',
            'view_mode': 'tree,pivot,graph',
            'domain': [('item_id', '=', self.id)],
            'context': {'default_item_id': self.id},
        }

    def action_open_3d_viewer(self):
        self.ensure_one()
        if not self.model_3d:
            raise UserError(_('Thiết bị "%s" chưa có file mô hình 3D (.glb)!') % self.display_name)
        view_id = self.env.ref('company_equipment_lending.view_equipment_item_3d_form').id
        return {
            'name': _('Xem mô hình 3D: %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.item',
            'res_id': self.id,
            'views': [(view_id, 'form')],
            'view_mode': 'form',
            'target': 'new',
        }

    def action_view_booking_calendar(self):
        self.ensure_one()
        return {
            'name': _('Lịch đặt & mượn: %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.booking.calendar',
            'view_mode': 'calendar,tree',
            'domain': [('item_id', '=', self.id)],
        }

    def action_view_incidents(self):
        self.ensure_one()
        return {
            'name': _('Sự cố thiết bị'),
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.incident',
            'view_mode': 'tree,form',
            'domain': [('item_id', '=', self.id)],
            'context': {'default_item_id': self.id},
        }


class EquipmentItemSpecValue(models.Model):
    _name = 'equipment.item.spec.value'
    _description = 'Giá trị thông số chi tiết thiết bị'
    _order = 'sequence, id'

    # Từng dòng thông số kỹ thuật động của một thiết bị cụ thể
    item_id = fields.Many2one('equipment.item', string='Thiết bị', required=True, ondelete='cascade')
    spec_line_id = fields.Many2one('equipment.category.spec.line', string='Thuộc tính mẫu', ondelete='set null')
    sequence = fields.Integer(string='Thứ tự', default=10)
    name = fields.Char(string='Thông số', required=True)
    value = fields.Char(string='Giá trị chi tiết')
    default_placeholder = fields.Char(related='spec_line_id.default_placeholder', readonly=True)
