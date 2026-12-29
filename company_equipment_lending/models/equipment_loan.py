# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import html_escape


class EquipmentLoan(models.Model):
    _name = 'equipment.loan'
    _description = 'Phiếu mượn thiết bị'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

    # 1. Thông tin người mượn, chi nhánh xuất & cấu hình mượn liên chi nhánh
    name = fields.Char(
        string='Mã phiếu mượn',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    borrower_id = fields.Many2one(
        'res.users',
        string='Người mượn',
        required=True,
        default=lambda self: self.env.user,
        tracking=True,
    )
    borrower_branch_id = fields.Many2one(
        'equipment.branch',
        related='borrower_id.equipment_branch_id',
        string='Chi nhánh của người mượn',
        store=True,
        readonly=True,
    )
    can_change_borrower = fields.Boolean(
        string='Được đổi người mượn',
        compute='_compute_can_change_borrower',
    )
    is_current_user_borrower = fields.Boolean(
        string='Là người mượn của phiếu',
        compute='_compute_is_current_user_borrower',
    )
    branch_id = fields.Many2one(
        'equipment.branch',
        string='Chi nhánh xuất thiết bị',
        required=True,
        default=lambda self: self.env.user.equipment_branch_id or self.env['equipment.branch'].search([], limit=1),
        tracking=True,
    )
    is_inter_branch = fields.Boolean(
        string='Mượn liên chi nhánh',
        compute='_compute_inter_branch_info',
        store=True,
    )
    transit_days = fields.Integer(
        string='Ngày vận chuyển (1 chiều)',
        compute='_compute_inter_branch_info',
        store=True,
    )
    inter_branch_fee = fields.Float(
        string='Phí liên chi nhánh',
        compute='_compute_inter_branch_info',
        store=True,
    )
    inter_branch_incident_id = fields.Many2one(
        'equipment.incident',
        string='Hóa đơn phí liên chi nhánh',
        readonly=True,
        copy=False,
    )
    has_unpaid_bills = fields.Boolean(
        string='Có khoản nợ chưa thanh toán',
        compute='_compute_unpaid_bills',
    )
    unpaid_bills_summary = fields.Char(
        string='Khoản phí chưa thanh toán',
        compute='_compute_unpaid_bills',
    )
    effective_date_from = fields.Date(
        string='Giữ lịch từ (gồm vận chuyển)',
        compute='_compute_inter_branch_info',
        store=True,
    )
    effective_date_to = fields.Date(
        string='Giữ lịch đến (gồm vận chuyển)',
        compute='_compute_inter_branch_info',
        store=True,
    )
    date_from = fields.Date(
        string='Ngày mượn dự kiến',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    date_to = fields.Date(
        string='Hạn trả dự kiến',
        required=True,
        default=lambda self: fields.Date.context_today(self) + timedelta(days=3),
        tracking=True,
    )
    actual_handover_date = fields.Datetime(string='Ngày bàn giao thực tế', readonly=True, tracking=True)
    actual_return_date = fields.Datetime(string='Ngày nhận trả thực tế', readonly=True, tracking=True)
    handover_user_id = fields.Many2one('res.users', string='Người bàn giao', readonly=True)
    return_user_id = fields.Many2one('res.users', string='Người nhận trả', readonly=True)
    purpose = fields.Text(string='Mục đích sử dụng')
    state = fields.Selection(
        [
            ('draft', 'Nháp'),
            ('submitted', 'Chờ duyệt'),
            ('approved', 'Đã duyệt'),
            ('borrowed', 'Đang mượn'),
            ('overdue', 'Quá hạn'),
            ('return_requested', 'Chờ xác nhận trả'),
            ('returned', 'Đã trả'),
            ('cancelled', 'Đã hủy'),
        ],
        string='Trạng thái',
        default='draft',
        required=True,
        tracking=True,
    )
    line_ids = fields.One2many('equipment.loan.line', 'loan_id', string='Chi tiết thiết bị')
    equipment_summary = fields.Char(
        string='Thiết bị & Serial',
        compute='_compute_equipment_summary',
    )
    available_item_ids = fields.Many2many(
        'equipment.item',
        string='Thiết bị khả dụng',
        compute='_compute_available_item_ids',
    )
    incident_ids = fields.One2many('equipment.incident', 'loan_id', string='Biên bản sự cố')
    incident_count = fields.Integer(string='Số sự cố', compute='_compute_incident_count')
    due_soon_notified = fields.Boolean(string='Đã nhắc trước hạn', default=False, copy=False)
    overdue_notified = fields.Boolean(string='Đã báo quá hạn', default=False, copy=False)
    escalated = fields.Boolean(string='Đã cảnh báo quản lý', default=False, copy=False)
    last_reminder_datetime = fields.Datetime(string='Lần nhắc gần nhất', readonly=True, copy=False)
    escalation_days = fields.Integer(
        string='Ngưỡng cảnh báo (ngày)',
        default=3,
        help='Số ngày quá hạn trước khi hệ thống tự động cảnh báo lên Quản lý chi nhánh.',
    )
    is_late = fields.Boolean(
        string='Trả trễ / Quá hạn',
        compute='_compute_is_late',
        store=True,
    )
    kit_id = fields.Many2one(
        'equipment.kit',
        string='Mượn theo Bộ (Combo)',
        tracking=True,
        help='Chọn bộ thiết bị để tự động bung toàn bộ thiết bị thành phần vào phiếu mượn.',
    )
    kit_qty = fields.Integer(
        string='Số lượng bộ',
        default=1,
        help='Số lượng bộ muốn mượn (chỉ > 1 nếu tất cả món trong bộ theo dõi theo số lượng).',
    )
    kit_missing_warning = fields.Char(
        string='Cảnh báo thiếu món trong bộ',
        compute='_compute_kit_missing_warning',
    )
    ai_suggestion_note = fields.Char(
        string='Gợi ý từ AI',
        readonly=True,
        copy=False,
    )

    # 2. Tự động bung thành phần Combo Kit khi mở form từ nút "Mượn bộ này" hoặc tạo mới
    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        kit_id = res.get('kit_id') or self.env.context.get('default_kit_id')
        if kit_id and not res.get('line_ids'):
            kit = self.env['equipment.kit'].browse(kit_id)
            if kit.exists():
                if not res.get('branch_id'):
                    res['branch_id'] = kit.branch_id.id
                qty_mult = max(1, res.get('kit_qty') or 1)
                res['line_ids'] = [
                    (0, 0, {
                        'item_id': kl.item_id.id,
                        'quantity': (kl.quantity or 1) * qty_mult,
                        'kit_id': kit.id,
                    })
                    for kl in kit.line_ids if kl.item_id
                ]
        extra_cmds = self.env.context.get('default_extra_line_ids')
        if extra_cmds:
            existing_lines = list(res.get('line_ids') or [])
            existing_item_ids = {
                cmd[2].get('item_id')
                for cmd in existing_lines
                if isinstance(cmd, (list, tuple)) and len(cmd) >= 3 and isinstance(cmd[2], dict)
            }
            target_branch_id = res.get('branch_id')
            for cmd in extra_cmds:
                if (
                    isinstance(cmd, (list, tuple))
                    and len(cmd) >= 3
                    and cmd[0] == 0
                    and isinstance(cmd[2], dict)
                    and cmd[2].get('item_id')
                    and cmd[2].get('item_id') not in existing_item_ids
                ):
                    item = self.env['equipment.item'].browse(cmd[2]['item_id'])
                    if not item.exists() or (target_branch_id and item.branch_id.id != target_branch_id):
                        continue
                    existing_lines.append((0, 0, {
                        'item_id': item.id,
                        'quantity': max(1, int(cmd[2].get('quantity') or 1)),
                    }))
                    existing_item_ids.add(item.id)
            if existing_lines:
                res['line_ids'] = existing_lines
        return res

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('equipment.loan') or _('New')
            if vals.get('kit_id') and not vals.get('line_ids'):
                kit = self.env['equipment.kit'].browse(vals['kit_id'])
                if kit.exists():
                    if not vals.get('branch_id'):
                        vals['branch_id'] = kit.branch_id.id
                    qty_mult = max(1, vals.get('kit_qty') or 1)
                    vals['line_ids'] = [
                        (0, 0, {
                            'item_id': kl.item_id.id,
                            'quantity': (kl.quantity or 1) * qty_mult,
                            'kit_id': kit.id,
                        })
                        for kl in kit.line_ids if kl.item_id
                    ]
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        if 'state' in vals:
            self._notify_state_change_realtime()
        return res

    # 3. Đẩy thông báo WebSocket (bus.bus) khi trạng thái phiếu thay đổi để UI tự cập nhật
    def _notify_state_change_realtime(self):
        """Đẩy thông báo WebSocket (bus.bus) để trình duyệt người mượn/quản lý tự cập nhật."""
        admin_group = self.env.ref('company_equipment_lending.group_equipment_admin', raise_if_not_found=False)
        admin_partners = admin_group.sudo().users.mapped('partner_id') if admin_group else self.env['res.partner']
        actor_partner = self.env.user.partner_id
        state_selection = dict(self._fields['state'].selection)
        notifications = []
        for loan in self:
            targets = (
                loan.borrower_id.partner_id
                | loan.branch_id.manager_ids.mapped('partner_id')
                | admin_partners
            ) - actor_partner
            payload = {
                'loan_id': loan.id,
                'name': loan.name,
                'state': loan.state,
                'state_label': state_selection.get(loan.state, loan.state),
            }
            for partner in targets:
                notifications.append((partner, 'equipment_loan_updated', payload))
        if notifications:
            self.env['bus.bus'].sudo()._sendmany(notifications)

    @api.onchange('line_ids')
    def _onchange_line_ids_set_branch(self):
        if not self.branch_id and self.line_ids:
            first_with_branch = self.line_ids.filtered(lambda l: l.item_id and l.item_id.branch_id)[:1]
            if first_with_branch:
                self.branch_id = first_with_branch.item_id.branch_id

    @api.onchange('branch_id')
    def _onchange_branch_id(self):
        if self.branch_id and self.line_ids:
            mismatch = self.line_ids.filtered(lambda l: l.item_id and l.item_id.branch_id != self.branch_id)
            if mismatch:
                self.line_ids -= mismatch
                return {
                    'warning': {
                        'title': _('Đã cập nhật danh sách thiết bị'),
                        'message': _(
                            'Một số thiết bị không thuộc chi nhánh "%s" đã được gỡ khỏi phiếu.'
                        ) % self.branch_id.name,
                    }
                }

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for loan in self:
            if loan.date_from and loan.date_to and loan.date_to <= loan.date_from:
                raise ValidationError(_('Hạn trả dự kiến phải lớn hơn Ngày mượn dự kiến!'))

    @api.constrains('line_ids')
    def _check_duplicate_lines(self):
        for loan in self:
            seen = set()
            for line in loan.line_ids:
                if line.item_id.id in seen:
                    raise ValidationError(
                        _('Thiết bị "%s" bị trùng dòng trong cùng phiếu mượn! Vui lòng chỉnh sửa số lượng trên 1 dòng.')
                        % line.item_id.display_name
                    )
                seen.add(line.item_id.id)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        for loan in self:
            if loan.state not in ('draft', 'cancelled'):
                raise UserError(_('Chỉ được phép xóa phiếu mượn ở trạng thái Nháp hoặc Đã hủy!'))

    @api.depends('line_ids.item_id', 'line_ids.quantity')
    def _compute_equipment_summary(self):
        for loan in self:
            parts = []
            for line in loan.line_ids:
                it = line.item_id
                if it.serial_number:
                    parts.append('%s [%s]' % (it.name, it.serial_number))
                else:
                    parts.append('%s (SL: %s)' % (it.name, line.quantity))
            loan.equipment_summary = ', '.join(parts) if parts else False

    @api.depends('incident_ids')
    def _compute_incident_count(self):
        for loan in self:
            loan.incident_count = len(loan.incident_ids)

    def _compute_can_change_borrower(self):
        can_change = self.env.user.has_group('company_equipment_lending.group_equipment_branch_manager')
        for loan in self:
            loan.can_change_borrower = can_change

    def _compute_is_current_user_borrower(self):
        uid = self.env.user.id
        for loan in self:
            loan.is_current_user_borrower = (loan.borrower_id.id == uid)

    @api.depends('state', 'date_to', 'actual_return_date')
    def _compute_is_late(self):
        for loan in self:
            if loan.state == 'overdue':
                loan.is_late = True
            elif loan.actual_return_date and loan.date_to:
                loan.is_late = loan.actual_return_date.date() > loan.date_to
            else:
                loan.is_late = False

    @api.depends('borrower_branch_id', 'branch_id', 'branch_id.inter_branch_transit_days', 'branch_id.inter_branch_fee', 'date_from', 'date_to')
    def _compute_inter_branch_info(self):
        for loan in self:
            inter = bool(loan.borrower_branch_id and loan.branch_id and loan.borrower_branch_id != loan.branch_id)
            loan.is_inter_branch = inter
            days = max(1, loan.branch_id.inter_branch_transit_days or 1) if inter else 0
            loan.transit_days = days
            loan.inter_branch_fee = max(0.0, float(loan.branch_id.inter_branch_fee or 0.0)) if inter else 0.0
            if loan.date_from:
                loan.effective_date_from = loan.date_from - timedelta(days=days) if inter else loan.date_from
            else:
                loan.effective_date_from = False
            if loan.date_to:
                loan.effective_date_to = loan.date_to + timedelta(days=days) if inter else loan.date_to
            else:
                loan.effective_date_to = False

    @api.onchange('borrower_id', 'branch_id')
    def _onchange_inter_branch_dates(self):
        if self.state == 'draft' and self.is_inter_branch and self.date_from:
            today = fields.Date.context_today(self)
            min_start = today + timedelta(days=self.transit_days)
            if self.date_from < min_start:
                duration = max(1, (self.date_to - self.date_from).days) if self.date_to else 3
                self.date_from = min_start
                self.date_to = min_start + timedelta(days=duration)

    @api.depends('branch_id', 'borrower_branch_id', 'date_from', 'date_to', 'effective_date_from', 'effective_date_to')
    def _compute_available_item_ids(self):
        Item = self.env['equipment.item']
        for loan in self:
            domain = [
                ('state', 'not in', ['maintenance', 'retired']),
                ('has_overdue_loan', '=', False),
            ]
            if loan.branch_id:
                domain.append(('branch_id', '=', loan.branch_id.id))
            candidates = Item.search(domain)
            eff_from = loan.effective_date_from or loan.date_from
            eff_to = loan.effective_date_to or loan.date_to
            if eff_from and eff_to and eff_to >= eff_from:
                exclude_id = loan._origin.id or False
                available = candidates.filtered(
                    lambda it: it.get_available_qty_for_period(
                        eff_from, eff_to, exclude_loan_id=exclude_id
                    ) > 0
                )
            else:
                available = candidates.filtered(lambda it: it.available_qty > 0)
            loan.available_item_ids = available

    # 4. Kiểm tra điều kiện mượn: chi nhánh, mượn lẻ, thời hạn, trùng lịch Serial & tồn khả dụng
    def _check_lines_availability(self):
        """Kiểm tra điều kiện mượn, trùng lịch Serial và tồn khả dụng theo số lượng."""
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_('Vui lòng thêm ít nhất một thiết bị vào phiếu mượn!'))

        loan_days = (self.date_to - self.date_from).days
        seen_items = set()
        for line in self.line_ids:
            item = line.item_id
            if item.id in seen_items:
                raise ValidationError(_('Thiết bị "%s" bị trùng dòng trong cùng phiếu mượn!') % item.display_name)
            seen_items.add(item.id)

            if item.branch_id != self.branch_id:
                raise ValidationError(
                    _('Thiết bị "%s" thuộc chi nhánh "%s", không khớp với chi nhánh "%s" của phiếu mượn!')
                    % (item.display_name, item.branch_id.name, self.branch_id.name)
                )
            effective_kit = line.kit_id or (
                self.kit_id if self.kit_id and item in self.kit_id.line_ids.mapped('item_id') else False
            )
            if effective_kit and not line.kit_id:
                line.sudo().write({'kit_id': effective_kit.id})
            if not effective_kit and not item.allow_single_loan:
                kit_names = ', '.join(item.kit_line_ids.mapped('kit_id.name')) or _('Bộ thiết bị (Combo)')
                raise ValidationError(
                    _('Thiết bị "%s" chỉ được phép mượn theo Bộ thiết bị (%s), không cho phép mượn lẻ!')
                    % (item.display_name, kit_names)
                )
            if item.state in ('maintenance', 'retired'):
                raise ValidationError(
                    _('Thiết bị "%s" hiện đang ở trạng thái %s, không thể mượn!')
                    % (item.display_name, dict(item._fields['state'].selection).get(item.state))
                )
            if item.has_overdue_loan:
                raise ValidationError(
                    _('Thiết bị "%s" đang bị quá hạn chưa thu hồi, không thể đặt mượn mới!')
                    % item.display_name
                )
            if item.category_id.max_loan_days and loan_days > item.category_id.max_loan_days:
                raise ValidationError(
                    _('Thiết bị "%s" (loại %s) chỉ được mượn tối đa %s ngày (bạn đang đăng ký %s ngày).')
                    % (item.display_name, item.category_id.name, item.category_id.max_loan_days, loan_days)
                )
            if item.tracking_mode == 'serial' and line.quantity != 1:
                raise ValidationError(
                    _('Thiết bị theo dõi theo Serial "%s" chỉ được mượn với số lượng bằng 1!') % item.display_name
                )
            if line.quantity <= 0:
                raise ValidationError(_('Số lượng mượn phải lớn hơn 0!'))

            eff_from = self.effective_date_from or self.date_from
            eff_to = self.effective_date_to or self.date_to
            avail = item.get_available_qty_for_period(
                eff_from, eff_to, exclude_loan_id=self.id
            )
            if line.quantity > avail:
                if item.tracking_mode == 'serial':
                    raise ValidationError(
                        _('Thiết bị "%s" (Serial: %s) đã bị đặt trùng lịch trong khoảng %s đến %s!')
                        % (item.name, item.serial_number or '', self.date_from, self.date_to)
                    )
                raise ValidationError(
                    _('Thiết bị "%s" chỉ còn khả dụng %s cái trong khoảng %s đến %s (yêu cầu %s).')
                    % (item.name, avail, self.date_from, self.date_to, line.quantity)
                )

    # 5. Kiểm tra & chặn người mượn nếu đang có phiếu quá hạn hoặc hóa đơn chưa thanh toán
    def _get_unpaid_bills(self):
        self.ensure_one()
        if not self.borrower_id:
            return self.env['equipment.incident']
        domain = [
            '|',
            ('responsible_user_id', '=', self.borrower_id.id),
            ('loan_id.borrower_id', '=', self.borrower_id.id),
            ('estimated_cost', '>', 0),
            ('payment_status', '!=', 'paid'),
        ]
        if self.inter_branch_incident_id:
            domain.append(('id', '!=', self.inter_branch_incident_id.id))
        return self.env['equipment.incident'].sudo().search(domain)

    def _get_overdue_loans(self):
        self.ensure_one()
        if not self.borrower_id:
            return self.env['equipment.loan']
        domain = [
            ('borrower_id', '=', self.borrower_id.id),
            ('state', '=', 'overdue'),
        ]
        if self.id:
            domain.append(('id', '!=', self.id))
        return self.env['equipment.loan'].sudo().search(domain)

    @api.depends('borrower_id', 'state')
    def _compute_unpaid_bills(self):
        for loan in self:
            bills = loan._get_unpaid_bills()
            overdue_loans = loan._get_overdue_loans()
            loan.has_unpaid_bills = bool(bills or overdue_loans)
            parts = []
            if overdue_loans:
                parts.append(_('Phiếu quá hạn: %s') % ', '.join(overdue_loans.mapped('name')))
            if bills:
                total_rem = sum(max(0.0, (b.estimated_cost or 0.0) - (b.paid_amount or 0.0)) for b in bills)
                names = ', '.join(bills.mapped('name'))
                parts.append(_('Hóa đơn chưa thanh toán: %s (tổng còn phải trả: %s đ)') % (names, f'{total_rem:,.0f}'))
            loan.unpaid_bills_summary = ' | '.join(parts) if parts else False

    def _check_borrower_unpaid_bills(self):
        for loan in self:
            overdue_loans = loan._get_overdue_loans()
            if overdue_loans:
                raise ValidationError(
                    _(
                        'Người mượn "%s" hiện đang có %s phiếu mượn QUÁ HẠN chưa trả (%s). '
                        'Vui lòng hoàn trả thiết bị quá hạn trước khi mượn tiếp!'
                    )
                    % (loan.borrower_id.name, len(overdue_loans), ', '.join(overdue_loans.mapped('name')))
                )
            unpaid = loan._get_unpaid_bills()
            if unpaid:
                total_rem = sum(max(0.0, (b.estimated_cost or 0.0) - (b.paid_amount or 0.0)) for b in unpaid)
                bill_list = ', '.join(unpaid.mapped('name'))
                raise ValidationError(
                    _(
                        'Người mượn "%s" hiện đang có %s hóa đơn chưa hoàn tất thanh toán (%s — tổng còn phải trả: %s đ). '
                        'Vui lòng thanh toán đầy đủ tại mục Thanh toán trước khi gửi duyệt hoặc duyệt phiếu mượn mới!'
                    )
                    % (loan.borrower_id.name, len(unpaid), bill_list, f'{total_rem:,.0f}')
                )

    # 6. Xử lý Combo Kit: bung thành phần khi chọn bộ, cảnh báo thiếu món & kiểm tra toàn vẹn bộ
    @api.onchange('kit_id', 'kit_qty')
    def _onchange_kit_id(self):
        if self.state != 'draft':
            return
        if not self.kit_id:
            kit_lines = self.line_ids.filtered(lambda l: l.kit_id)
            if kit_lines:
                self.line_ids = [(2, l.id) if l.id else (3, l.id) for l in kit_lines]
            return

        if not self.branch_id or not self.line_ids.filtered(lambda l: not l.kit_id):
            self.branch_id = self.kit_id.branch_id

        qty_mult = max(1, self.kit_qty or 1)
        if qty_mult > 1 and any(kl.item_id.tracking_mode == 'serial' for kl in self.kit_id.line_ids):
            self.kit_qty = 1
            qty_mult = 1

        kept_non_kit = self.line_ids.filtered(lambda l: not l.kit_id and l.item_id)
        kept_by_item = {l.item_id.id: l for l in kept_non_kit}

        commands = []
        for l in self.line_ids.filtered(lambda l: l.kit_id):
            commands.append((2, l.id) if l.id else (3, l.id))

        for kline in self.kit_id.line_ids:
            if not kline.item_id:
                continue
            req_qty = (kline.quantity or 1) * qty_mult
            existing = kept_by_item.get(kline.item_id.id)
            if existing:
                existing.kit_id = self.kit_id.id
                if existing.quantity < req_qty:
                    existing.quantity = req_qty
            else:
                commands.append((0, 0, {
                    'item_id': kline.item_id.id,
                    'quantity': req_qty,
                    'kit_id': self.kit_id.id,
                }))
        if commands:
            self.line_ids = commands

    @api.onchange('line_ids')
    def _onchange_line_ids_restore_kit(self):
        if self.state != 'draft' or not self.kit_id or not self.kit_id.line_ids:
            return
        qty_mult = max(1, self.kit_qty or 1)
        by_item = {l.item_id.id: l for l in self.line_ids if l.item_id}
        restored_names = []
        commands = []
        for kline in self.kit_id.line_ids:
            if not kline.item_id:
                continue
            req_qty = (kline.quantity or 1) * qty_mult
            existing = by_item.get(kline.item_id.id)
            if not existing:
                commands.append((0, 0, {
                    'item_id': kline.item_id.id,
                    'quantity': req_qty,
                    'kit_id': self.kit_id.id,
                }))
                restored_names.append(kline.item_id.name)
            elif existing.quantity < req_qty:
                existing.quantity = req_qty
                if not existing.kit_id:
                    existing.kit_id = self.kit_id.id
                restored_names.append(kline.item_id.name)
        if commands:
            self.line_ids = commands
        if restored_names:
            return {
                'warning': {
                    'title': _('Thành phần bắt buộc của Bộ thiết bị'),
                    'message': _(
                        'Không thể xóa hoặc giảm số lượng thiết bị bắt buộc của bộ "%s" (%s). '
                        'Hệ thống đã tự động khôi phục lại. Nếu muốn bỏ bộ, hãy xóa chọn trường "Mượn theo Bộ (Combo)".'
                    ) % (self.kit_id.name, ', '.join(restored_names)),
                }
            }

    def action_restore_kit_lines(self):
        """Khôi phục lại đầy đủ các thiết bị thành phần của Bộ thiết bị đang chọn."""
        for loan in self:
            if loan.state != 'draft' or not loan.kit_id:
                continue
            qty_mult = max(1, loan.kit_qty or 1)
            by_item = {l.item_id.id: l for l in loan.line_ids if l.item_id}
            commands = []
            for kline in loan.kit_id.line_ids:
                if not kline.item_id:
                    continue
                req_qty = (kline.quantity or 1) * qty_mult
                existing = by_item.get(kline.item_id.id)
                if not existing:
                    commands.append((0, 0, {
                        'item_id': kline.item_id.id,
                        'quantity': req_qty,
                        'kit_id': loan.kit_id.id,
                    }))
                elif existing.quantity < req_qty or not existing.kit_id:
                    commands.append((1, existing.id, {
                        'quantity': max(existing.quantity, req_qty),
                        'kit_id': loan.kit_id.id,
                    }))
            if commands:
                loan.write({'line_ids': commands})

    def action_ai_suggest(self):
        """Dùng Gemini AI gợi ý Combo Kit / thiết bị lẻ phù hợp với Mục đích sử dụng."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_('Chỉ có thể dùng AI gợi ý khi phiếu ở trạng thái Nháp!'))

        result = self.env['equipment.ai.service'].suggest_loan_equipment(
            purpose=self.purpose,
            branch_id=self.branch_id.id if self.branch_id else None,
            date_from=self.date_from,
            date_to=self.date_to,
        )

        vals = {
            'ai_suggestion_note': result.get('reason') or _('AI đã chọn thiết bị phù hợp theo mục đích sử dụng.'),
        }
        commands = [(5, 0, 0)]
        added_item_ids = set()

        kit_id = result.get('kit_id')
        if kit_id:
            kit = self.env['equipment.kit'].browse(int(kit_id))
            if kit.exists() and (not self.branch_id or kit.branch_id == self.branch_id):
                vals['kit_id'] = kit.id
                vals['kit_qty'] = 1
                if not self.branch_id:
                    vals['branch_id'] = kit.branch_id.id
                for kline in kit.line_ids:
                    if kline.item_id and kline.item_id.id not in added_item_ids:
                        commands.append((0, 0, {
                            'item_id': kline.item_id.id,
                            'quantity': kline.quantity or 1,
                            'kit_id': kit.id,
                        }))
                        added_item_ids.add(kline.item_id.id)
        else:
            vals['kit_id'] = False

        for entry in (result.get('extra_items') or []):
            if not isinstance(entry, dict) or not entry.get('item_id'):
                continue
            item = self.env['equipment.item'].browse(int(entry['item_id']))
            if not item.exists() or item.id in added_item_ids:
                continue
            if self.branch_id and item.branch_id != self.branch_id:
                continue
            if not item.allow_single_loan:
                continue
            qty = max(1, int(entry.get('quantity') or 1))
            if item.tracking_mode == 'serial':
                qty = 1
            commands.append((0, 0, {
                'item_id': item.id,
                'quantity': qty,
            }))
            added_item_ids.add(item.id)

        if len(commands) > 1:
            vals['line_ids'] = commands
        self.write(vals)

    def _get_kit_missing_reasons(self, kit):
        self.ensure_one()
        if not kit or not kit.line_ids:
            return [_('Bộ "%s" chưa có thiết bị thành phần') % (kit.name if kit else '')]
        eff_from = self.effective_date_from or self.date_from
        eff_to = self.effective_date_to or self.date_to
        qty_mult = max(1, self.kit_qty or 1)
        reasons = []
        for kline in kit.line_ids:
            item = kline.item_id
            if not item:
                continue
            req_qty = (kline.quantity or 1) * qty_mult
            if item.state in ('maintenance', 'retired'):
                label = dict(item._fields['state'].selection).get(item.state, item.state)
                reasons.append(f'{item.name} ({label})')
            elif item.has_overdue_loan:
                reasons.append(_('%s (đang có phiếu quá hạn)') % item.name)
            elif eff_from and eff_to:
                avail = item.get_available_qty_for_period(eff_from, eff_to, exclude_loan_id=self.id or None)
                if avail < req_qty:
                    reasons.append(_('%s (còn %s, cần %s)') % (item.name, avail, req_qty))
        return reasons

    @api.depends(
        'kit_id', 'kit_qty', 'date_from', 'date_to', 'effective_date_from', 'effective_date_to',
        'kit_id.line_ids.item_id.state', 'kit_id.line_ids.item_id.has_overdue_loan',
    )
    def _compute_kit_missing_warning(self):
        for loan in self:
            if not loan.kit_id:
                loan.kit_missing_warning = False
                continue
            reasons = loan._get_kit_missing_reasons(loan.kit_id)
            loan.kit_missing_warning = ', '.join(reasons) if reasons else False

    def _check_kit_integrity(self):
        for loan in self:
            kits = loan.kit_id | loan.line_ids.mapped('kit_id')
            if not kits:
                continue
            qty_mult = max(1, loan.kit_qty or 1)
            line_qty_map = {}
            for line in loan.line_ids:
                line_qty_map[line.item_id.id] = line_qty_map.get(line.item_id.id, 0) + (line.quantity or 0)

            for kit in kits:
                if not kit.line_ids:
                    raise ValidationError(_('Bộ thiết bị "%s" chưa có thiết bị thành phần!') % kit.name)
                missing_in_lines = []
                for kline in kit.line_ids:
                    req_qty = (kline.quantity or 1) * qty_mult
                    if line_qty_map.get(kline.item_id.id, 0) < req_qty:
                        missing_in_lines.append(_('%s (cần %s)') % (kline.item_id.name, req_qty))
                if missing_in_lines:
                    raise ValidationError(
                        _('Phiếu mượn theo bộ "%s" đang thiếu thành phần bắt buộc: %s. Vui lòng giữ nguyên đủ các món trong bộ!')
                        % (kit.name, ', '.join(missing_in_lines))
                    )
                reasons = loan._get_kit_missing_reasons(kit)
                if reasons:
                    raise ValidationError(
                        _('Không thể xuất trọn bộ "%s" vì có thành phần chưa sẵn sàng: %s.')
                        % (kit.name, ', '.join(reasons))
                    )

    # 7. Quy trình xử lý phiếu: Gửi duyệt -> Duyệt (tạo phí liên chi nhánh nếu có) -> Bàn giao -> Nhận trả / Hủy
    def action_submit(self):
        self.check_access_rights('write')
        self.check_access_rule('write')
        for loan in self:
            if loan.state != 'draft':
                raise UserError(_('Chỉ có thể gửi duyệt phiếu ở trạng thái Nháp.'))
            loan._check_borrower_unpaid_bills()
            loan._check_kit_integrity()
            loan._check_lines_availability()
            loan.sudo().write({'state': 'submitted'})
            for manager in loan.branch_id.manager_ids:
                loan.sudo().activity_schedule(
                    'mail.mail_activity_data_todo',
                    user_id=manager.id,
                    summary=_('Duyệt phiếu mượn thiết bị %s') % loan.name,
                    note=_('Nhân viên %s đề nghị mượn thiết bị từ %s đến %s.')
                    % (loan.borrower_id.name, loan.date_from, loan.date_to),
                )

    def _check_branch_manager_permission(self):
        """Chỉ Admin hoặc Quản lý kho của đúng chi nhánh trên phiếu mới được thao tác."""
        user = self.env.user
        is_admin = user.has_group('company_equipment_lending.group_equipment_admin')
        is_manager = user.has_group('company_equipment_lending.group_equipment_branch_manager')
        for loan in self:
            if is_admin:
                continue
            if not is_manager or user not in loan.branch_id.manager_ids:
                raise AccessError(
                    _('Bạn không có quyền quản lý phiếu mượn thuộc chi nhánh "%s"!')
                    % loan.branch_id.name
                )

    def action_approve(self):
        self._check_branch_manager_permission()
        tpl_approved = self.env.ref(
            'company_equipment_lending.mail_template_loan_approved', raise_if_not_found=False
        )
        for loan in self:
            if loan.state != 'submitted':
                raise UserError(_('Chỉ có thể duyệt phiếu ở trạng thái Chờ duyệt.'))
            loan._check_borrower_unpaid_bills()
            loan._check_kit_integrity()
            loan._check_lines_availability()
            loan.write({'state': 'approved'})
            loan.activity_feedback(['mail.mail_activity_data_todo'])
            if loan.is_inter_branch and loan.inter_branch_fee > 0 and loan.line_ids and not loan.inter_branch_incident_id:
                first_line = loan.line_ids[0]
                extra_items = loan.line_ids[1:].mapped('item_id')
                total_qty = sum(loan.line_ids.mapped('quantity')) or 1
                fee_bill = self.env['equipment.incident'].sudo().create({
                    'loan_id': loan.id,
                    'loan_line_id': first_line.id,
                    'item_id': first_line.item_id.id,
                    'extra_item_ids': [(6, 0, extra_items.ids)] if extra_items else False,
                    'quantity': total_qty,
                    'responsible_user_id': loan.borrower_id.id,
                    'incident_type': 'inter_branch',
                    'severity': 'low',
                    'estimated_cost': loan.inter_branch_fee,
                    'description': _(
                        'Phí vận chuyển liên chi nhánh từ %s đến %s cho phiếu mượn %s.'
                    ) % (loan.branch_id.name, loan.borrower_branch_id.name, loan.name),
                })
                loan.sudo().write({'inter_branch_incident_id': fee_bill.id})
                fee_bill._notify_payment_realtime()
                loan.message_post(
                    body=_('Đã tạo hóa đơn phí vận chuyển liên chi nhánh %s: %s đ.')
                    % (fee_bill.name, f'{loan.inter_branch_fee:,.0f}')
                )
            if tpl_approved:
                tpl_approved.send_mail(loan.id, force_send=False)
            loan.message_post(body=_('Phiếu mượn đã được duyệt bởi %s.') % html_escape(self.env.user.name))

    def action_reject(self):
        self._check_branch_manager_permission()
        for loan in self:
            if loan.state != 'submitted':
                raise UserError(_('Chỉ có thể từ chối phiếu ở trạng thái Chờ duyệt.'))
            loan.write({'state': 'cancelled'})
            loan.activity_feedback(['mail.mail_activity_data_todo'])
            loan.message_post(body=_('Phiếu mượn đã bị từ chối bởi %s.') % html_escape(self.env.user.name))

    def action_open_handover_wizard(self):
        self.ensure_one()
        self._check_branch_manager_permission()
        if self.state != 'approved':
            raise UserError(_('Chỉ có thể bàn giao cho phiếu đã được duyệt!'))
        self._check_borrower_unpaid_bills()
        self._check_kit_integrity()
        self._check_lines_availability()
        return {
            'name': _('Bàn giao thiết bị'),
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.handover.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    def action_open_return_request_wizard(self):
        self.ensure_one()
        user = self.env.user
        is_manager = user.has_group('company_equipment_lending.group_equipment_branch_manager')
        if self.borrower_id != user and not is_manager:
            raise AccessError(_('Chỉ người mượn hoặc Quản lý chi nhánh mới được gửi yêu cầu trả thiết bị!'))
        if self.state not in ('borrowed', 'overdue'):
            raise UserError(_('Chỉ có thể gửi yêu cầu trả cho phiếu đang mượn hoặc quá hạn!'))
        return {
            'name': _('Gửi yêu cầu trả thiết bị'),
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.return.request.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    def action_open_return_wizard(self):
        self.ensure_one()
        self._check_branch_manager_permission()
        if self.state not in ('return_requested', 'borrowed', 'overdue'):
            raise UserError(_('Chỉ có thể xác nhận nhận trả cho phiếu đang mượn, quá hạn hoặc chờ xác nhận trả!'))
        return {
            'name': _('Kiểm tra & Xác nhận nhận trả'),
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.return.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    def action_cancel(self):
        self.check_access_rights('write')
        self.check_access_rule('write')
        for loan in self:
            if loan.state in ('borrowed', 'overdue', 'return_requested', 'returned'):
                raise UserError(_('Không thể hủy phiếu đã bàn giao hoặc đã trả!'))
            if loan.inter_branch_incident_id and loan.inter_branch_incident_id.payment_status == 'unpaid':
                loan.inter_branch_incident_id.sudo().write({
                    'estimated_cost': 0.0,
                    'state': 'closed',
                    'resolution_note': _('Đã đóng tự động do phiếu mượn bị hủy.'),
                })
                loan.inter_branch_incident_id._notify_payment_realtime()
            loan.sudo().write({'state': 'cancelled'})
            loan.sudo().activity_unlink(['mail.mail_activity_data_todo', 'mail.mail_activity_data_warning'])

    def action_reset_draft(self):
        user = self.env.user
        is_admin = user.has_group('company_equipment_lending.group_equipment_admin')
        is_manager = user.has_group('company_equipment_lending.group_equipment_branch_manager')
        for loan in self:
            if loan.state != 'cancelled':
                raise UserError(_('Chỉ có thể đưa phiếu đã hủy về Nháp!'))
            if loan.borrower_id != user and not is_admin and not (is_manager and user in loan.branch_id.manager_ids):
                raise AccessError(_('Bạn chỉ có thể đưa phiếu đã hủy của chính mình về Nháp!'))
            loan.sudo().write({'state': 'draft'})

    def action_view_incidents(self):
        self.ensure_one()
        return {
            'name': _('Biên bản sự cố'),
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.incident',
            'view_mode': 'tree,form',
            'domain': [('loan_id', '=', self.id)],
            'context': {'default_loan_id': self.id},
        }

    def _get_loan_link_html(self):
        self.ensure_one()
        return '<a href="/web#id=%s&amp;model=equipment.loan&amp;view_type=form"><b>%s</b></a>' % (
            self.id, self.name
        )

    def _send_overdue_notification(self, overdue_days=0):
        """Gửi thông báo nhắc trả quá hạn vào Discuss Inbox + Email và cập nhật mốc 12h."""
        self.ensure_one()
        tpl_overdue = self.env.ref(
            'company_equipment_lending.mail_template_loan_overdue', raise_if_not_found=False
        )
        if tpl_overdue:
            tpl_overdue.send_mail(self.id, force_send=False)
        loan_link = self._get_loan_link_html()
        days_text = _(' (%s ngày)') % overdue_days if overdue_days > 0 else ''
        self.message_notify(
            partner_ids=self.borrower_id.partner_id.ids,
            subject=_('QUÁ HẠN trả thiết bị%s: %s') % (days_text, self.name),
            body=_(
                '<p>Phiếu mượn %s đã <b>QUÁ HẠN TRẢ%s</b> (hạn trả: <b>%s</b>). Vui lòng hoàn trả thiết bị ngay!</p>'
                '<p><a href="/web#id=%s&amp;model=equipment.loan&amp;view_type=form">👉 Bấm vào đây để mở phiếu mượn</a></p>'
            ) % (loan_link, days_text, self.date_to, self.id),
        )
        self.sudo().write({'last_reminder_datetime': fields.Datetime.now()})

    def action_send_manual_reminder(self):
        """Admin / Quản lý chi nhánh bấm gửi nhắc nhở ngay lập tức cho người mượn."""
        self.ensure_one()
        self._check_branch_manager_permission()
        if self.state not in ('borrowed', 'overdue'):
            raise UserError(_('Chỉ có thể gửi nhắc nhở cho phiếu đang mượn hoặc quá hạn!'))

        today = fields.Date.context_today(self)
        if self.state == 'overdue' or (self.date_to and self.date_to < today):
            overdue_days = max(0, (today - self.date_to).days) if self.date_to else 0
            self._send_overdue_notification(overdue_days=overdue_days)
        else:
            loan_link = self._get_loan_link_html()
            self.message_notify(
                partner_ids=self.borrower_id.partner_id.ids,
                subject=_('Nhắc hạn trả thiết bị: %s') % self.name,
                body=_(
                    '<p>Quản lý kho nhắc bạn kiểm tra hạn trả của phiếu mượn %s (hạn trả: <b>%s</b>).</p>'
                    '<p><a href="/web#id=%s&amp;model=equipment.loan&amp;view_type=form">👉 Bấm vào đây để mở phiếu mượn</a></p>'
                ) % (loan_link, self.date_to, self.id),
            )
            self.sudo().write({'last_reminder_datetime': fields.Datetime.now()})

        self.message_post(body=_('Đã gửi thông báo nhắc nhở tới %s bởi %s.') % (
            html_escape(self.borrower_id.name), html_escape(self.env.user.name)
        ))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Đã gửi nhắc nhở'),
                'message': _('Đã gửi thông báo vào Discuss Inbox của %s.') % self.borrower_id.name,
                'type': 'success',
                'sticky': False,
            },
        }

    # 8. Cron định kỳ kiểm tra sắp đến hạn (24h), chuyển Quá hạn và leo thang cảnh báo lên Quản lý chi nhánh
    @api.model
    def _cron_check_loan_deadlines(self):
        """Cron chạy hàng ngày: nhắc trước hạn, chuyển quá hạn, và cảnh báo quản lý."""
        today = fields.Date.context_today(self)
        tomorrow = today + timedelta(days=1)

        tpl_due_soon = self.env.ref(
            'company_equipment_lending.mail_template_loan_due_soon', raise_if_not_found=False
        )
        tpl_overdue = self.env.ref(
            'company_equipment_lending.mail_template_loan_overdue', raise_if_not_found=False
        )
        tpl_escalate = self.env.ref(
            'company_equipment_lending.mail_template_loan_escalation', raise_if_not_found=False
        )

        # 1. Nhắc trước hạn (còn <= 1 ngày)
        due_soon_loans = self.search([
            ('state', '=', 'borrowed'),
            ('date_to', '>=', today),
            ('date_to', '<=', tomorrow),
            ('due_soon_notified', '=', False),
        ])
        for loan in due_soon_loans:
            if tpl_due_soon:
                tpl_due_soon.send_mail(loan.id, force_send=False)
            loan_link = loan._get_loan_link_html()
            loan.message_notify(
                partner_ids=loan.borrower_id.partner_id.ids,
                subject=_('Nhắc hạn trả thiết bị: %s') % loan.name,
                body=_(
                    '<p>Phiếu mượn %s sắp đến hạn trả vào ngày <b>%s</b>. Vui lòng chuẩn bị hoàn trả đúng hạn.</p>'
                    '<p><a href="/web#id=%s&amp;model=equipment.loan&amp;view_type=form">👉 Bấm vào đây để mở phiếu mượn</a></p>'
                ) % (loan_link, loan.date_to, loan.id),
            )
            loan.activity_schedule(
                'mail.mail_activity_data_todo',
                date_deadline=loan.date_to,
                user_id=loan.borrower_id.id,
                summary=_('Nhắc hạn trả thiết bị: %s') % loan.name,
                note=_('Phiếu mượn %s sắp đến hạn trả vào ngày %s.') % (loan.name, loan.date_to),
            )
            loan.due_soon_notified = True

        # 2. Chuyển trạng thái quá hạn & nhắc tự động mỗi 12 tiếng cho đến khi trả thành công
        now = fields.Datetime.now()
        newly_overdue = self.search([
            ('state', '=', 'borrowed'),
            ('date_to', '<', today),
        ])
        for loan in newly_overdue:
            loan.write({'state': 'overdue', 'overdue_notified': True})
            overdue_days = max(0, (today - loan.date_to).days) if loan.date_to else 0
            loan._send_overdue_notification(overdue_days=overdue_days)
            loan.activity_schedule(
                'mail.mail_activity_data_warning',
                date_deadline=today,
                user_id=loan.borrower_id.id,
                summary=_('QUÁ HẠN trả thiết bị: %s') % loan.name,
                note=_('Phiếu mượn %s đã quá hạn trả từ ngày %s. Vui lòng hoàn trả ngay!')
                % (loan.name, loan.date_to),
            )

        # Tự động nhắc lặp lại mỗi 12 tiếng cho các phiếu vẫn đang overdue (dừng ngay khi trả xong)
        already_overdue = self.search([
            ('state', '=', 'overdue'),
            ('id', 'not in', newly_overdue.ids),
        ])
        for loan in already_overdue:
            if not loan.last_reminder_datetime or (now - loan.last_reminder_datetime) >= timedelta(hours=12):
                overdue_days = max(0, (today - loan.date_to).days) if loan.date_to else 0
                loan._send_overdue_notification(overdue_days=overdue_days)

        # 3. Cảnh báo lên Quản lý chi nhánh nếu quá hạn >= ngưỡng cấu hình (ir.config_parameter)
        param_days = self.env['ir.config_parameter'].sudo().get_param(
            'company_equipment_lending.escalation_days', default='3'
        )
        try:
            default_escalation_days = int(param_days)
        except (TypeError, ValueError):
            default_escalation_days = 3

        overdue_loans = self.search([
            ('state', '=', 'overdue'),
            ('escalated', '=', False),
        ])
        for loan in overdue_loans:
            overdue_days = (today - loan.date_to).days
            threshold = loan.escalation_days or default_escalation_days
            if overdue_days >= threshold:
                manager_emails = [e for e in loan.branch_id.manager_ids.mapped('email') if e]
                if tpl_escalate and manager_emails:
                    tpl_escalate.send_mail(loan.id, force_send=False)
                if loan.branch_id.manager_ids:
                    loan_link = loan._get_loan_link_html()
                    loan.message_notify(
                        partner_ids=loan.branch_id.manager_ids.mapped('partner_id').ids,
                        subject=_('CẢNH BÁO quá hạn %s ngày: %s') % (overdue_days, loan.name),
                        body=_(
                            '<p>Phiếu mượn %s của nhân viên <b>%s</b> đã quá hạn <b>%s ngày</b> chưa hoàn trả. Vui lòng đôn đốc thu hồi!</p>'
                            '<p><a href="/web#id=%s&amp;model=equipment.loan&amp;view_type=form">👉 Bấm vào đây để mở phiếu mượn</a></p>'
                        ) % (loan_link, html_escape(loan.borrower_id.name), overdue_days, loan.id),
                    )
                for manager in loan.branch_id.manager_ids:
                    loan.activity_schedule(
                        'mail.mail_activity_data_warning',
                        date_deadline=today,
                        user_id=manager.id,
                        summary=_('CẢNH BÁO quá hạn %s ngày: %s') % (overdue_days, loan.name),
                        note=_('Phiếu mượn %s của %s đã quá hạn %s ngày chưa hoàn trả.')
                        % (loan.name, loan.borrower_id.name, overdue_days),
                    )
                loan.escalated = True


class EquipmentLoanLine(models.Model):
    _name = 'equipment.loan.line'
    _description = 'Chi tiết thiết bị mượn'

    # Đảm bảo mỗi thiết bị chỉ xuất hiện 1 dòng trên cùng một phiếu mượn
    _sql_constraints = [
        ('loan_item_uniq', 'unique(loan_id, item_id)', 'Mỗi thiết bị chỉ được chọn 1 dòng trên cùng một phiếu mượn!'),
    ]

    loan_id = fields.Many2one('equipment.loan', string='Phiếu mượn', required=True, ondelete='cascade')
    kit_id = fields.Many2one('equipment.kit', string='Thuộc bộ', readonly=True)
    is_kit_required = fields.Boolean(
        string='Bắt buộc theo bộ',
        compute='_compute_is_kit_required',
    )
    kit_role = fields.Selection(
        [
            ('required', 'Bắt buộc (Combo)'),
            ('extra', 'Mượn thêm'),
        ],
        string='Phân loại',
        compute='_compute_is_kit_required',
    )
    item_id = fields.Many2one('equipment.item', string='Thiết bị', required=True)
    category_id = fields.Many2one(
        related='item_id.category_id',
        string='Loại thiết bị',
        store=True,
        readonly=True,
    )
    branch_id = fields.Many2one(
        related='loan_id.branch_id',
        string='Chi nhánh',
        store=True,
        readonly=True,
    )
    borrower_id = fields.Many2one(
        related='loan_id.borrower_id',
        string='Người đang giữ',
        store=True,
        readonly=True,
    )
    loan_state = fields.Selection(
        related='loan_id.state',
        string='Trạng thái phiếu',
        store=True,
        readonly=True,
    )
    date_from = fields.Date(related='loan_id.date_from', string='Ngày mượn', store=True, readonly=True)
    date_to = fields.Date(related='loan_id.date_to', string='Hạn trả', store=True, readonly=True)
    tracking_mode = fields.Selection(
        related='item_id.tracking_mode',
        string='Kiểu theo dõi',
        readonly=True,
    )
    quantity = fields.Integer(string='Số lượng', default=1, required=True)

    @api.depends('kit_id', 'item_id', 'loan_id.kit_id', 'loan_id.kit_id.line_ids.item_id')
    def _compute_is_kit_required(self):
        for line in self:
            kit = line.kit_id or line.loan_id.kit_id
            required = bool(
                kit and line.item_id and (
                    line.kit_id or line.item_id in kit.line_ids.mapped('item_id')
                )
            )
            line.is_kit_required = required
            line.kit_role = 'required' if required else 'extra'

    def action_open_loan(self):
        """Mở form Phiếu mượn để xem chi tiết tiến độ luồng xử lý."""
        self.ensure_one()
        return {
            'name': _('Phiếu mượn: %s') % self.loan_id.name,
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.loan',
            'res_id': self.loan_id.id,
            'view_mode': 'form',
            'target': 'current',
        }
    available_qty = fields.Integer(
        string='Khả dụng trong kỳ',
        compute='_compute_available_qty',
    )
    handover_condition = fields.Selection(
        [
            ('good', 'Tốt / Nguyên vẹn'),
            ('minor_wear', 'Trầy xước nhẹ'),
            ('damaged', 'Có lỗi sẵn'),
        ],
        string='Tình trạng lúc giao',
        readonly=True,
    )
    handover_note = fields.Text(string='Ghi chú lúc giao', readonly=True)
    handover_photo = fields.Image(string='Ảnh lúc giao', max_width=1024, max_height=1024, readonly=True)
    return_condition = fields.Selection(
        [
            ('good', 'Tốt / Nguyên vẹn'),
            ('minor_wear', 'Trầy xước nhẹ'),
            ('damaged', 'Hư hỏng'),
            ('lost', 'Mất mát'),
        ],
        string='Tình trạng lúc trả',
        readonly=True,
    )
    return_note = fields.Text(string='Ghi chú lúc trả', readonly=True)
    return_photo = fields.Image(string='Ảnh lúc trả', max_width=1024, max_height=1024, readonly=True)
    has_issue = fields.Boolean(string='Phát hiện hỏng/mất', default=False, readonly=True)

    @api.depends('item_id', 'loan_id.date_from', 'loan_id.date_to')
    def _compute_available_qty(self):
        for line in self:
            if not line.item_id:
                line.available_qty = 0
            elif line.loan_id.date_from and line.loan_id.date_to and line.loan_id.date_to >= line.loan_id.date_from:
                exclude_id = line.loan_id._origin.id or False
                line.available_qty = line.item_id.get_available_qty_for_period(
                    line.loan_id.date_from, line.loan_id.date_to, exclude_loan_id=exclude_id
                )
            else:
                line.available_qty = line.item_id.available_qty

    @api.onchange('item_id')
    def _onchange_item_id(self):
        if self.item_id:
            if self.item_id.tracking_mode == 'serial':
                self.quantity = 1
            if not self.loan_id.branch_id:
                self.loan_id.branch_id = self.item_id.branch_id
            # Chỉ kế thừa tình trạng, ghi chú & ảnh gần nhất cho thiết bị đơn chiếc (Serial)
            if self.item_id.tracking_mode == 'serial':
                self.handover_condition = self.item_id.last_condition or 'good'
                self.handover_note = self.item_id.condition_note or False
                self.handover_photo = self.item_id.last_condition_photo or False
            else:
                self.handover_condition = 'good'
                self.handover_note = False
                self.handover_photo = False
            if (
                self.loan_id.date_from
                and self.loan_id.date_to
                and self.loan_id.date_to >= self.loan_id.date_from
            ):
                exclude_id = self.loan_id._origin.id or False
                avail = self.item_id.get_available_qty_for_period(
                    self.loan_id.date_from, self.loan_id.date_to, exclude_loan_id=exclude_id
                )
                if avail <= 0:
                    return {
                        'warning': {
                            'title': _('Thiết bị đã kín lịch trong khoảng ngày đã chọn'),
                            'message': _(
                                'Thiết bị "%s" không còn khả dụng từ %s đến %s. '
                                'Vui lòng chọn ngày khác hoặc xem Lịch đặt thiết bị.'
                            ) % (self.item_id.display_name, self.loan_id.date_from, self.loan_id.date_to),
                        }
                    }
