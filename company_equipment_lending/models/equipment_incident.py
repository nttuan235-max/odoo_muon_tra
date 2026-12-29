# -*- coding: utf-8 -*-
import math
import re
from urllib.parse import quote

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import html_escape


class EquipmentIncident(models.Model):
    _name = 'equipment.incident'
    _description = 'Biên bản sự cố / hỏng hóc thiết bị'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

    # 1. Thông tin định danh, thiết bị & người chịu trách nhiệm sự cố
    name = fields.Char(
        string='Mã sự cố',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    loan_id = fields.Many2one('equipment.loan', string='Phiếu mượn liên quan', tracking=True)
    related_loan_ids = fields.Many2many(
        'equipment.loan',
        string='Phiếu mượn hợp lệ',
        compute='_compute_related_loan_ids',
    )
    loan_line_id = fields.Many2one('equipment.loan.line', string='Dòng phiếu mượn')
    item_id = fields.Many2one('equipment.item', string='Thiết bị', required=True, tracking=True)
    extra_item_ids = fields.Many2many(
        'equipment.item',
        'equipment_incident_extra_item_rel',
        'incident_id',
        'item_id',
        string='Thiết bị liên quan khác',
    )
    item_tracking_mode = fields.Selection(related='item_id.tracking_mode', readonly=True)
    quantity = fields.Integer(string='Số lượng hỏng/mất', default=1, required=True, tracking=True)
    branch_id = fields.Many2one(
        related='item_id.branch_id',
        string='Chi nhánh',
        store=True,
        readonly=True,
    )
    responsible_user_id = fields.Many2one(
        'res.users',
        string='Người chịu trách nhiệm',
        tracking=True,
    )
    # 2. Phân loại sự cố, mức độ, phí trả muộn & chi phí sửa chữa / đền bù
    incident_type = fields.Selection(
        [
            ('damage', 'Hư hỏng'),
            ('loss', 'Mất mát'),
            ('malfunction', 'Lỗi kỹ thuật'),
            ('late_return', 'Trả muộn'),
            ('inter_branch', 'Phí liên chi nhánh'),
        ],
        string='Loại sự cố',
        required=True,
        default='damage',
        tracking=True,
    )
    severity = fields.Selection(
        [
            ('low', 'Nhẹ'),
            ('medium', 'Trung bình'),
            ('high', 'Nghiêm trọng'),
            ('critical', 'Đã mất'),
        ],
        string='Mức độ',
        required=True,
        default='high',
        tracking=True,
    )
    description = fields.Text(string='Mô tả chi tiết lỗi / sự cố', required=True)
    late_days = fields.Integer(string='Số ngày trả muộn', default=0, tracking=True)
    late_fee = fields.Float(string='Phí trả muộn', default=0.0, tracking=True)
    estimated_cost = fields.Float(string='Chi phí sửa chữa / đền bù dự kiến', tracking=True)
    requires_payment = fields.Boolean(
        string='Yêu cầu thanh toán',
        compute='_compute_requires_payment',
    )
    payment_state = fields.Selection(
        [
            ('unpaid', 'Chưa thanh toán'),
            ('paid', 'Đã thanh toán'),
        ],
        string='Xác nhận thu phí',
        default='unpaid',
        required=True,
        tracking=True,
    )
    payment_note = fields.Char(string='Ghi chú thanh toán')
    expected_repair_date = fields.Date(string='Ngày dự kiến sửa xong', tracking=True)
    actual_repair_date = fields.Date(string='Ngày sửa xong thực tế', readonly=True, tracking=True)
    photo = fields.Image(string='Ảnh minh chứng', max_width=1024, max_height=1024)
    state = fields.Selection(
        [
            ('draft', 'Mới ghi nhận'),
            ('investigating', 'Đang xác minh / sửa chữa'),
            ('resolved', 'Đã khắc phục'),
            ('closed', 'Đã đóng'),
        ],
        string='Trạng thái xử lý',
        default='draft',
        required=True,
        tracking=True,
    )
    resolution_note = fields.Text(string='Kết quả xử lý')

    # Thanh toán / Đền bù & VietQR Webhook
    payment_status = fields.Selection(
        [
            ('unpaid', 'Chưa thanh toán'),
            ('pending', 'Chờ đối soát'),
            ('paid', 'Đã thanh toán'),
        ],
        string='Trạng thái thanh toán',
        default='unpaid',
        required=True,
        tracking=True,
    )
    payment_method = fields.Selection(
        [
            ('vietqr', 'Chuyển khoản VietQR'),
            ('cash', 'Tiền mặt'),
            ('salary_deduction', 'Khấu trừ lương'),
        ],
        string='Hình thức thanh toán',
        default='vietqr',
        tracking=True,
    )
    paid_amount = fields.Float(string='Số tiền đã nhận', default=0.0, tracking=True)
    remaining_amount = fields.Float(
        string='Còn phải thu',
        compute='_compute_remaining_amount',
    )
    payment_date = fields.Datetime(string='Thời điểm thanh toán', readonly=True, tracking=True)
    transaction_ref = fields.Char(string='Mã giao dịch ngân hàng', readonly=True, tracking=True)
    payment_proof = fields.Image(string='Ảnh chứng từ chuyển khoản', max_width=1024, max_height=1024)
    payment_reference = fields.Char(
        string='Nội dung chuyển khoản',
        compute='_compute_payment_reference',
    )
    is_responsible_user = fields.Boolean(
        string='Là người chịu trách nhiệm',
        compute='_compute_is_responsible_user',
    )
    payment_qr_html = fields.Html(
        string='Mã QR thanh toán',
        compute='_compute_payment_qr_html',
        sanitize=False,
    )

    @api.depends('responsible_user_id', 'loan_id.borrower_id')
    def _compute_is_responsible_user(self):
        uid = self.env.user.id
        for inc in self:
            inc.is_responsible_user = uid in (
                inc.responsible_user_id.id,
                inc.loan_id.borrower_id.id,
            )

    @api.depends('estimated_cost', 'paid_amount')
    def _compute_remaining_amount(self):
        for inc in self:
            inc.remaining_amount = max(0.0, (inc.estimated_cost or 0.0) - (inc.paid_amount or 0.0))

    # 3. Sinh nội dung chuyển khoản chuẩn (INCYYYYXXXX) & dựng mã VietQR động
    @api.depends('name')
    def _compute_payment_reference(self):
        for inc in self:
            if inc.name and inc.name != _('New'):
                inc.payment_reference = re.sub(r'[^A-Za-z0-9]', '', inc.name).upper()
            else:
                inc.payment_reference = False

    @api.depends(
        'name', 'estimated_cost', 'paid_amount', 'payment_status',
        'branch_id.bank_bin', 'branch_id.bank_account_no', 'branch_id.bank_account_name',
    )
    def _compute_payment_qr_html(self):
        for inc in self:
            if inc.payment_status == 'paid':
                ref_txt = f' (Mã GD: <strong>{html_escape(inc.transaction_ref)}</strong>)' if inc.transaction_ref else ''
                inc.payment_qr_html = (
                    '<div class="alert alert-success mb-0">'
                    '<i class="fa fa-check-circle me-1"></i> '
                    f'<strong>Đã nhận đủ thanh toán ({inc.paid_amount:,.0f} đ)</strong>{ref_txt}.'
                    '</div>'
                )
                continue

            remaining = max(0.0, (inc.estimated_cost or 0.0) - (inc.paid_amount or 0.0))
            branch = inc.branch_id
            if not inc.estimated_cost or inc.estimated_cost <= 0:
                inc.payment_qr_html = (
                    '<div class="alert alert-secondary mb-0">'
                    'Nhập <strong>Chi phí sửa chữa / đền bù dự kiến</strong> &gt; 0 để tự động sinh mã VietQR.'
                    '</div>'
                )
                continue

            if not (branch and branch.bank_bin and branch.bank_account_no):
                inc.payment_qr_html = (
                    '<div class="alert alert-warning mb-0">'
                    'Chưa cấu hình tài khoản ngân hàng cho chi nhánh '
                    f'<strong>{html_escape(branch.name or "")}</strong>. '
                    'Vui lòng vào <em>Cấu hình → Chi nhánh</em> để nhập Mã ngân hàng &amp; Số tài khoản.'
                    '</div>'
                )
                continue

            bank_bin = quote(branch.bank_bin.strip())
            acc_no = quote(branch.bank_account_no.strip())
            acc_name = quote((branch.bank_account_name or branch.name or '').strip())
            add_info = quote(inc.payment_reference or '')
            amount_int = int(round(remaining))
            qr_url = (
                f'https://img.vietqr.io/image/{bank_bin}-{acc_no}-compact2.png'
                f'?amount={amount_int}&addInfo={add_info}&accountName={acc_name}'
            )
            inc.payment_qr_html = (
                '<div class="d-flex flex-wrap align-items-center gap-4 p-3 border rounded bg-light">'
                f'<img src="{html_escape(qr_url)}" alt="VietQR" style="max-width: 240px; border-radius: 12px; background: #fff;"/>'
                '<div>'
                '<div class="fw-bold fs-5 mb-2 text-primary">Quét mã VietQR để thanh toán đền bù</div>'
                f'<div><strong>Ngân hàng:</strong> {html_escape(branch.bank_id.display_name or branch.bank_bin)}</div>'
                f'<div><strong>Số tài khoản:</strong> {html_escape(branch.bank_account_no)}</div>'
                f'<div><strong>Chủ tài khoản:</strong> {html_escape(branch.bank_account_name or "")}</div>'
                f'<div><strong>Số tiền còn lại:</strong> <span class="text-danger fw-bold">{amount_int:,} đ</span></div>'
                f'<div><strong>Nội dung CK (bắt buộc):</strong> <code>{html_escape(inc.payment_reference or "")}</code></div>'
                '<div class="text-muted small mt-2">'
                'Hệ thống tự động cập nhật sang <strong>Đã thanh toán</strong> ngay khi Webhook ngân hàng báo nhận tiền.'
                '</div>'
                '</div>'
                '</div>'
            )

    @api.depends('item_id')
    def _compute_related_loan_ids(self):
        Loan = self.env['equipment.loan']
        for inc in self:
            if inc.item_id:
                inc.related_loan_ids = Loan.search([('line_ids.item_id', '=', inc.item_id.id)])
            else:
                inc.related_loan_ids = Loan.search([])

    @api.constrains('quantity', 'item_id')
    def _check_quantity(self):
        for inc in self:
            if inc.quantity <= 0:
                raise models.ValidationError(_('Số lượng hỏng/mất phải lớn hơn 0!'))
            if inc.item_id and inc.item_id.tracking_mode == 'serial' and inc.quantity != 1:
                raise models.ValidationError(_('Thiết bị theo Serial chỉ có số lượng sự cố bằng 1!'))
            if inc.item_id and inc.quantity > inc.item_id.total_qty:
                raise models.ValidationError(
                    _('Số lượng hỏng/mất (%s) không thể vượt quá tổng số lượng (%s) của thiết bị!')
                    % (inc.quantity, inc.item_id.total_qty)
                )

    @api.depends('incident_type', 'estimated_cost')
    def _compute_requires_payment(self):
        for inc in self:
            inc.requires_payment = inc.incident_type in ('damage', 'loss', 'late_return', 'inter_branch') or (inc.estimated_cost or 0.0) > 0

    # 4. Tự động tính tổng tiền phạt hỏng/mất + phí trả muộn khi đổi loại/mức độ/thiết bị
    def _calc_loss_penalty_total(self):
        """Tính tổng phí hỏng/mất của các thiết bị cộng thêm phí trả muộn (nếu có)."""
        self.ensure_one()
        is_loss = self.incident_type == 'loss' or self.severity == 'critical'
        is_damage = self.incident_type == 'damage' and not is_loss
        fee_field = 'loss_penalty_amount' if is_loss else ('damage_penalty_amount' if is_damage else None)

        total = float(self.late_fee or 0.0)
        if not fee_field:
            return total

        if self.item_id and getattr(self.item_id, fee_field) > 0:
            total += getattr(self.item_id, fee_field) * max(1, self.quantity or 1)
        if self.extra_item_ids:
            loan_qty_map = {}
            if self.loan_id:
                for lline in self.loan_id.line_ids:
                    loan_qty_map[lline.item_id.id] = loan_qty_map.get(lline.item_id.id, 0) + (lline.quantity or 1)
            for extra in self.extra_item_ids:
                fee_val = getattr(extra, fee_field)
                if fee_val > 0:
                    extra_qty = loan_qty_map.get(extra.id, 1)
                    total += fee_val * max(1, extra_qty)
        return total

    @api.onchange('incident_type')
    def _onchange_incident_type(self):
        severity_map = {
            'malfunction': 'medium',
            'damage': 'high',
            'loss': 'critical',
            'late_return': 'low',
        }
        if self.incident_type in severity_map:
            self.severity = severity_map[self.incident_type]
        if self.incident_type in ('loss', 'damage', 'late_return'):
            total = self._calc_loss_penalty_total()
            if total > 0:
                self.estimated_cost = total

    @api.onchange('severity', 'item_id', 'extra_item_ids', 'quantity', 'loan_id', 'late_fee')
    def _onchange_loss_penalty_cost(self):
        if self.severity == 'critical' and self.incident_type != 'loss':
            self.incident_type = 'loss'
        if self.incident_type in ('loss', 'damage', 'late_return') or self.severity == 'critical' or (self.late_fee or 0.0) > 0:
            total = self._calc_loss_penalty_total()
            if total > 0:
                self.estimated_cost = total

    @api.onchange('item_id')
    def _onchange_item_id(self):
        if self.item_id:
            if self.item_id.tracking_mode == 'serial':
                self.quantity = 1
            valid_loans = self.env['equipment.loan'].search([('line_ids.item_id', '=', self.item_id.id)])
            if self.loan_id and self.loan_id not in valid_loans:
                self.loan_id = False
            if not self.loan_id and self.item_id.current_loan_id:
                self.loan_id = self.item_id.current_loan_id
            if not self.responsible_user_id and self.item_id.current_holder_id:
                self.responsible_user_id = self.item_id.current_holder_id

    # 5. Khi tạo/ghi sự cố: tự sinh mã INC, tính chi phí dự kiến và chuyển thiết bị sang Bảo trì (trừ trả muộn & phí liên chi nhánh)
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('equipment.incident') or _('New')
            if vals.get('severity') == 'critical' and vals.get('incident_type') != 'loss':
                vals['incident_type'] = 'loss'
        records = super().create(vals_list)
        for inc in records:
            if (inc.incident_type in ('loss', 'damage', 'late_return') or inc.severity == 'critical') and not inc.estimated_cost:
                total = inc._calc_loss_penalty_total()
                if total > 0:
                    inc.estimated_cost = total
            if inc.incident_type in ('late_return', 'inter_branch'):
                continue
            item = inc.item_id
            if not item or item.state in ('maintenance', 'retired'):
                continue
            if item.tracking_mode == 'serial' or item.maintenance_qty >= item.total_qty:
                item.sudo().write({'state': 'maintenance'})
        return records

    def write(self, vals):
        res = super().write(vals)
        trigger_fields = {'incident_type', 'severity', 'item_id', 'extra_item_ids', 'quantity', 'loan_id', 'late_fee'}
        if trigger_fields.intersection(vals.keys()) and 'estimated_cost' not in vals:
            for inc in self:
                if (inc.incident_type in ('loss', 'damage', 'late_return') or inc.severity == 'critical') and not inc.estimated_cost:
                    total = inc._calc_loss_penalty_total()
                    if total > 0:
                        super(EquipmentIncident, inc).write({'estimated_cost': total})
        return res

    # 6. Luồng chuyển trạng thái xử lý sự cố: Xác minh -> Đã khắc phục -> Đóng sự cố
    def action_investigate(self):
        self.write({'state': 'investigating'})

    def action_mark_paid(self):
        now = fields.Datetime.now()
        for inc in self:
            if (inc.estimated_cost or 0.0) <= 0:
                raise models.UserError(
                    _('Vui lòng nhập Chi phí sửa chữa / đền bù dự kiến (> 0) trước khi xác nhận thanh toán!')
                )
            vals = {
                'payment_state': 'paid',
                'payment_status': 'paid',
                'payment_date': now,
            }
            if not inc.paid_amount:
                vals['paid_amount'] = inc.estimated_cost
            inc.write(vals)
            inc.message_post(
                body=_('Đã xác nhận thanh toán thành công số tiền %s đ.') % f'{inc.estimated_cost:,.0f}'
            )
            inc._notify_payment_realtime()

    def action_resolve(self):
        today = fields.Date.context_today(self)
        for inc in self:
            if inc.incident_type in ('damage', 'loss') and (inc.estimated_cost or 0.0) <= 0:
                raise models.UserError(
                    _('Sự cố Hư hỏng / Mất mát bắt buộc phải nhập rõ Chi phí sửa chữa / đền bù dự kiến (> 0) trước khi hoàn tất!')
                )
            if inc.requires_payment and inc.payment_state != 'paid' and inc.payment_status != 'paid':
                raise models.UserError(
                    _('Vui lòng xác nhận đã nhận tiền thanh toán trước khi chuyển sang Đã khắc phục!')
                )
            vals = {'state': 'resolved'}
            if not inc.actual_repair_date:
                vals['actual_repair_date'] = today
            inc.write(vals)

    def action_close(self):
        today = fields.Date.context_today(self)
        for inc in self:
            vals = {'state': 'closed'}
            if not inc.actual_repair_date:
                vals['actual_repair_date'] = today
            inc.write(vals)
            if inc.incident_type not in ('loss', 'inter_branch'):
                for affected_item in (inc.item_id | inc.extra_item_ids):
                    open_others = self.search_count([
                        '|', ('item_id', '=', affected_item.id), ('extra_item_ids', 'in', [affected_item.id]),
                        ('id', '!=', inc.id),
                        ('state', '!=', 'closed'),
                    ])
                    if not open_others:
                        if affected_item.state == 'maintenance' and affected_item.borrowed_qty == 0:
                            affected_item.action_set_available()
                        else:
                            affected_item.sudo().write({
                                'last_condition': 'good',
                                'condition_note': False,
                                'last_condition_photo': False,
                            })
        items = self.mapped('item_id') | self.mapped('extra_item_ids')
        if len(items) == 1:
            return {
                'name': _('Thiết bị: %s') % items.display_name,
                'type': 'ir.actions.act_window',
                'res_model': 'equipment.item',
                'res_id': items.id,
                'view_mode': 'form',
                'target': 'current',
            }
        if len(items) > 1:
            return {
                'name': _('Thiết bị liên quan sự cố'),
                'type': 'ir.actions.act_window',
                'res_model': 'equipment.item',
                'view_mode': 'kanban,tree,form',
                'domain': [('id', 'in', items.ids)],
                'target': 'current',
            }

    # 7. Luồng thanh toán: Người mượn báo đã chuyển khoản / Quản lý xác nhận / Webhook tự động gạch nợ & đẩy realtime
    def action_submit_payment_proof(self):
        user = self.env.user
        is_manager = user.has_group('company_equipment_lending.group_equipment_branch_manager')
        for inc in self:
            if not is_manager and user not in (inc.responsible_user_id, inc.loan_id.borrower_id):
                raise UserError(_('Bạn chỉ có thể xác nhận chuyển khoản cho biên bản sự cố liên quan đến mình!'))
            if inc.payment_status == 'paid':
                continue
            inc.sudo().write({'payment_status': 'pending'})
            inc.sudo().message_post(
                body=_('Người chịu trách nhiệm (%s) đã xác nhận chuyển khoản. Đang chờ Quản lý/Admin đối soát.') % user.name
            )
            inc._notify_payment_realtime()

    def _action_open_incident_form(self):
        self.ensure_one()
        form_view = self.env.ref('company_equipment_lending.view_equipment_incident_form', raise_if_not_found=False)
        action = {
            'name': _('Biên bản sự cố: %s') % self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'equipment.incident',
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }
        if form_view:
            action['views'] = [(form_view.id, 'form')]
        return action

    def action_confirm_paid(self):
        now = fields.Datetime.now()
        today = fields.Date.context_today(self)
        for inc in self:
            vals = {
                'payment_status': 'paid',
                'payment_state': 'paid',
                'payment_date': now,
            }
            if not inc.paid_amount and inc.estimated_cost:
                vals['paid_amount'] = inc.estimated_cost
            if inc.incident_type == 'inter_branch':
                vals['state'] = 'closed'
                if not inc.actual_repair_date:
                    vals['actual_repair_date'] = today
                if not inc.resolution_note:
                    vals['resolution_note'] = _('Đã thanh toán phí vận chuyển liên chi nhánh.')
            inc.write(vals)
            inc.message_post(body=_('Đã xác nhận nhận thanh toán: %s đ.') % f"{inc.paid_amount:,.0f}")
            inc._notify_payment_realtime()
        if len(self) == 1 and self.incident_type != 'inter_branch':
            return self._action_open_incident_form()

    def action_simulate_webhook_payment(self):
        """Nút test mô phỏng Webhook ngân hàng báo đã nhận đủ tiền cho biên bản sự cố."""
        self.ensure_one()
        if not self.env.user.has_group('company_equipment_lending.group_equipment_branch_manager'):
            raise AccessError(_('Chỉ Quản lý chi nhánh hoặc Quản trị viên mới được phép mô phỏng Webhook thanh toán!'))
        if self.payment_status == 'paid':
            raise UserError(_('Biên bản sự cố này đã được thanh toán đủ!'))
        remaining = max(0.0, (self.estimated_cost or 0.0) - (self.paid_amount or 0.0))
        if remaining <= 0:
            raise UserError(_('Vui lòng nhập Chi phí sửa chữa / đền bù dự kiến lớn hơn 0 trước khi test!'))
        ref_code = f'SIM{fields.Datetime.now().strftime("%Y%m%d%H%M%S")}'
        self._process_webhook_payment(
            amount=remaining,
            transaction_ref=ref_code,
            content=f'Thanh toan {self.payment_reference}',
        )
        return self._action_open_incident_form()

    def _process_webhook_payment(self, amount, transaction_ref=None, content=None):
        """Xử lý giao dịch ngân hàng từ Webhook (SePay / Casso / PayOS)."""
        self.ensure_one()
        try:
            amount = float(amount or 0.0)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(amount) or amount <= 0:
            return False
        if transaction_ref and self.transaction_ref == transaction_ref:
            return True  # Idempotent: tránh ghi trùng 1 mã giao dịch

        new_paid = (self.paid_amount or 0.0) + amount
        is_full = self.estimated_cost > 0 and new_paid >= self.estimated_cost
        vals = {
            'paid_amount': new_paid,
            'payment_date': fields.Datetime.now(),
            'payment_method': 'vietqr',
            'payment_status': 'paid' if is_full else 'pending',
        }
        if is_full:
            vals['payment_state'] = 'paid'
            if self.incident_type == 'inter_branch':
                vals['state'] = 'closed'
                if not self.actual_repair_date:
                    vals['actual_repair_date'] = fields.Date.context_today(self)
                if not self.resolution_note:
                    vals['resolution_note'] = _('Đã thanh toán phí vận chuyển liên chi nhánh.')
        if transaction_ref:
            vals['transaction_ref'] = transaction_ref
        self.sudo().write(vals)

        msg = _(
            'Webhook ngân hàng ghi nhận chuyển khoản <strong>%s đ</strong>'
            ' (Mã GD: %s, Nội dung: %s). Tổng đã nhận: <strong>%s đ</strong>.'
        ) % (
            f'{amount:,.0f}',
            html_escape(transaction_ref or 'N/A'),
            html_escape(content or self.payment_reference or ''),
            f'{new_paid:,.0f}',
        )
        self.sudo().message_post(body=msg)
        self._notify_payment_realtime()
        return True

    def _notify_payment_realtime(self):
        """Đẩy thông báo WebSocket (bus.bus) để giao diện sự cố tự cập nhật trạng thái thanh toán."""
        admin_group = self.env.ref('company_equipment_lending.group_equipment_admin', raise_if_not_found=False)
        admin_partners = admin_group.sudo().users.mapped('partner_id') if admin_group else self.env['res.partner']
        status_map = dict(self._fields['payment_status'].selection)
        notifications = []
        for inc in self:
            targets = (
                inc.responsible_user_id.partner_id
                | inc.branch_id.manager_ids.mapped('partner_id')
                | admin_partners
            )
            payload = {
                'incident_id': inc.id,
                'name': inc.name,
                'payment_status': inc.payment_status,
                'payment_status_label': status_map.get(inc.payment_status, inc.payment_status),
                'paid_amount': inc.paid_amount,
            }
            for partner in targets:
                notifications.append((partner, 'equipment_incident_paid', payload))
        if notifications:
            self.env['bus.bus'].sudo()._sendmany(notifications)
