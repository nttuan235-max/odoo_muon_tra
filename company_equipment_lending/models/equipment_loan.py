# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class EquipmentLoan(models.Model):
    _name = 'equipment.loan'
    _description = 'Phiếu mượn thiết bị'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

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

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('equipment.loan') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        if 'state' in vals:
            self._notify_state_change_realtime()
        return res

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

    def action_submit(self):
        self.check_access_rights('write')
        self.check_access_rule('write')
        for loan in self:
            if loan.state != 'draft':
                raise UserError(_('Chỉ có thể gửi duyệt phiếu ở trạng thái Nháp.'))
            loan._check_borrower_unpaid_bills()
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
            loan.message_post(body=_('Phiếu mượn đã được duyệt bởi %s.') % self.env.user.name)

    def action_reject(self):
        self._check_branch_manager_permission()
        for loan in self:
            if loan.state != 'submitted':
                raise UserError(_('Chỉ có thể từ chối phiếu ở trạng thái Chờ duyệt.'))
            loan.write({'state': 'cancelled'})
            loan.activity_feedback(['mail.mail_activity_data_todo'])
            loan.message_post(body=_('Phiếu mượn đã bị từ chối bởi %s.') % self.env.user.name)

    def action_open_handover_wizard(self):
        self.ensure_one()
        self._check_branch_manager_permission()
        if self.state != 'approved':
            raise UserError(_('Chỉ có thể bàn giao cho phiếu đã được duyệt!'))
        self._check_borrower_unpaid_bills()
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
        for loan in self:
            if loan.state != 'cancelled':
                raise UserError(_('Chỉ có thể đưa phiếu đã hủy về Nháp!'))
            loan.write({'state': 'draft'})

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
            self.borrower_id.name, self.env.user.name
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
                        ) % (loan_link, loan.borrower_id.name, overdue_days, loan.id),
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

    _sql_constraints = [
        ('loan_item_uniq', 'unique(loan_id, item_id)', 'Mỗi thiết bị chỉ được chọn 1 dòng trên cùng một phiếu mượn!'),
    ]

    loan_id = fields.Many2one('equipment.loan', string='Phiếu mượn', required=True, ondelete='cascade')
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
