# -*- coding: utf-8 -*-
import json
import re
import urllib.request
from urllib.parse import quote

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools import html_escape


class EquipmentVietqrBank(models.Model):
    _name = 'equipment.vietqr.bank'
    _description = 'Danh mục ngân hàng VietQR'
    _order = 'short_name, name'

    # Danh mục ngân hàng/ví điện tử chuẩn VietQR phục vụ dropdown tìm kiếm
    name = fields.Char(string='Tên đầy đủ', required=True)
    short_name = fields.Char(string='Tên viết tắt', required=True)
    code = fields.Char(string='Mã ngân hàng', required=True)
    bin = fields.Char(string='Mã BIN (VietQR)', required=True)
    active = fields.Boolean(string='Đang hoạt động', default=True)

    _sql_constraints = [
        ('bin_uniq', 'unique(bin)', 'Mã BIN ngân hàng phải là duy nhất!'),
    ]

    # Hiển thị dạng [MÃ] Tên viết tắt (BIN) và hỗ trợ tìm kiếm theo tên/mã/BIN
    def name_get(self):
        return [(rec.id, f'[{rec.code}] {rec.short_name} ({rec.bin})') for rec in self]

    @api.model
    def _name_search(self, name='', args=None, operator='ilike', limit=100, name_get_uid=None):
        args = list(args or [])
        if name:
            domain = [
                '|', '|', '|',
                ('short_name', operator, name),
                ('name', operator, name),
                ('code', operator, name),
                ('bin', operator, name),
            ]
            return self._search(domain + args, limit=limit, access_rights_uid=name_get_uid)
        return self._search(args, limit=limit, access_rights_uid=name_get_uid)


class EquipmentBranch(models.Model):
    _name = 'equipment.branch'
    _description = 'Chi nhánh quản lý thiết bị'
    _order = 'name'

    # 1. Thông tin cơ bản, quản lý kho & cấu hình vận chuyển liên chi nhánh
    name = fields.Char(string='Tên chi nhánh', required=True)
    code = fields.Char(string='Mã chi nhánh', required=True)
    address = fields.Text(string='Địa chỉ')
    manager_ids = fields.Many2many(
        'res.users',
        'equipment_branch_manager_rel',
        'branch_id',
        'user_id',
        string='Quản lý kho chi nhánh',
    )
    active = fields.Boolean(string='Đang hoạt động', default=True)
    inter_branch_transit_days = fields.Integer(
        string='Số ngày vận chuyển liên chi nhánh',
        default=1,
        help='Số ngày dự kiến vận chuyển 1 chiều khi nhân viên ở chi nhánh khác đặt mượn thiết bị tại chi nhánh này.',
    )
    inter_branch_fee = fields.Float(
        string='Phí vận chuyển liên chi nhánh',
        default=50000.0,
        help='Phí vận chuyển liên chi nhánh áp dụng khi nhân viên ở chi nhánh khác đặt mượn thiết bị tại chi nhánh này (0 = miễn phí).',
    )
    member_ids = fields.One2many(
        'res.users',
        'equipment_branch_id',
        string='Nhân viên công tác tại chi nhánh',
    )
    # 2. Cấu hình tài khoản ngân hàng nhận phí đền bù / liên chi nhánh qua VietQR
    bank_id = fields.Many2one(
        'equipment.vietqr.bank',
        string='Ngân hàng (VietQR)',
        help='Chọn ngân hàng hoặc ví điện tử hỗ trợ VietQR (gõ tên, mã viết tắt hoặc mã BIN để tìm kiếm).',
    )
    bank_bin = fields.Char(
        string='Mã ngân hàng / BIN (VietQR)',
        help='Mã viết tắt hoặc BIN ngân hàng theo chuẩn VietQR (tự động điền khi chọn Ngân hàng).',
    )
    bank_account_no = fields.Char(string='Số tài khoản nhận đền bù')
    bank_account_name = fields.Char(string='Tên người nhận / Chủ tài khoản')
    bank_verified = fields.Boolean(string='Đã xác thực qua API', default=False, readonly=True)
    preview_qr_html = fields.Html(
        string='Xem trước mã VietQR',
        compute='_compute_preview_qr_html',
        sanitize=False,
    )
    item_ids = fields.One2many('equipment.item', 'branch_id', string='Danh sách thiết bị')
    item_count = fields.Integer(string='Số thiết bị', compute='_compute_item_count')

    _sql_constraints = [
        ('code_uniq', 'unique(code)', 'Mã chi nhánh phải là duy nhất!'),
    ]

    # 3. Kiểm tra định dạng số tài khoản, tra cứu tên chủ TK qua API VietQR & sinh ảnh QR xem trước
    @api.constrains('bank_account_no')
    def _check_bank_account_no(self):
        for branch in self:
            if branch.bank_account_no:
                cleaned = re.sub(r'\s+', '', branch.bank_account_no)
                if not re.match(r'^[A-Za-z0-9]{6,25}$', cleaned):
                    raise ValidationError(
                        _('Số tài khoản ngân hàng "%s" không hợp lệ (chỉ gồm 6–25 ký tự chữ/số, không chứa ký tự đặc biệt).')
                        % branch.bank_account_no
                    )

    @api.model
    def _lookup_vietqr_account_name(self, bank_bin, account_no):
        """Gọi API VietQR Lookup nếu đã cấu hình Client ID & API Key trong System Parameters."""
        ICP = self.env['ir.config_parameter'].sudo()
        client_id = (ICP.get_param('company_equipment_lending.vietqr_client_id') or '').strip()
        api_key = (ICP.get_param('company_equipment_lending.vietqr_api_key') or '').strip()
        if not (client_id and api_key and bank_bin and account_no):
            return None
        try:
            payload = json.dumps({'bin': bank_bin, 'accountNumber': account_no}).encode('utf-8')
            req = urllib.request.Request(
                'https://api.vietqr.io/v2/lookup',
                data=payload,
                headers={
                    'Content-Type': 'application/json',
                    'x-client-id': client_id,
                    'x-api-key': api_key,
                },
                method='POST',
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                if data.get('code') == '00' and data.get('data'):
                    return data['data'].get('accountName')
        except Exception:
            return None
        return None

    @api.onchange('bank_id', 'bank_account_no')
    def _onchange_bank_id(self):
        if self.bank_id:
            self.bank_bin = self.bank_id.bin or self.bank_id.code
        else:
            self.bank_bin = False
        if self.bank_account_no:
            self.bank_account_no = re.sub(r'\s+', '', self.bank_account_no)
        self.bank_verified = False
        if self.bank_bin and self.bank_account_no:
            acc_name = self._lookup_vietqr_account_name(self.bank_bin, self.bank_account_no)
            if acc_name:
                self.bank_account_name = acc_name
                self.bank_verified = True

    @api.depends('bank_id', 'bank_bin', 'bank_account_no', 'bank_account_name', 'bank_verified')
    def _compute_preview_qr_html(self):
        for branch in self:
            if not (branch.bank_bin and branch.bank_account_no):
                branch.preview_qr_html = (
                    '<div class="text-muted small">'
                    'Chọn <strong>Ngân hàng</strong> và nhập <strong>Số tài khoản</strong> để tải ngay mã VietQR kiểm tra.'
                    '</div>'
                )
                continue
            acc_clean = re.sub(r'\s+', '', branch.bank_account_no)
            if not re.match(r'^[A-Za-z0-9]{6,25}$', acc_clean):
                branch.preview_qr_html = (
                    '<div class="alert alert-danger mb-0">'
                    'Số tài khoản chưa đúng định dạng (cần 6–25 ký tự chữ/số).'
                    '</div>'
                )
                continue
            bank_bin = quote(branch.bank_bin.strip())
            acc_no = quote(acc_clean)
            acc_name = quote((branch.bank_account_name or '').strip())
            qr_url = f'https://img.vietqr.io/image/{bank_bin}-{acc_no}-compact2.png?accountName={acc_name}'
            badge = (
                '<span class="badge bg-success ms-2">Đã xác thực API</span>'
                if branch.bank_verified
                else '<span class="badge bg-warning text-dark ms-2">Quét thử QR bằng app ngân hàng để đối chiếu tên</span>'
            )
            recipient_label = (
                html_escape(branch.bank_account_name)
                if branch.bank_account_name
                else '<em class="text-muted">Chưa nhập / chưa có API Lookup Key</em>'
            )
            branch.preview_qr_html = (
                '<div class="d-flex flex-wrap align-items-center gap-3 p-3 border rounded bg-light mt-2">'
                f'<img src="{html_escape(qr_url)}" alt="VietQR Preview" style="max-width: 170px; border-radius: 10px; background: #fff;"/>'
                '<div>'
                f'<div class="fw-bold mb-1">Kiểm tra thông tin nhận tiền {badge}</div>'
                f'<div><strong>Ngân hàng:</strong> {html_escape(branch.bank_id.display_name or branch.bank_bin)}</div>'
                f'<div><strong>Số tài khoản:</strong> <code>{html_escape(acc_clean)}</code></div>'
                f'<div><strong>Tên người nhận:</strong> {recipient_label}</div>'
                '</div>'
                '</div>'
            )

    # 4. Tự động đồng bộ bank_id <-> bank_bin khi tạo/cập nhật chi nhánh
    def _sync_bank_vals(self, vals):
        Bank = self.env['equipment.vietqr.bank'].sudo()
        if vals.get('bank_id') and 'bank_bin' not in vals:
            bank = Bank.browse(vals['bank_id'])
            if bank.exists():
                vals['bank_bin'] = bank.bin or bank.code
        elif vals.get('bank_bin') and 'bank_id' not in vals:
            key = vals['bank_bin'].strip()
            bank = Bank.search(['|', ('code', '=ilike', key), ('bin', '=', key)], limit=1)
            if bank:
                vals['bank_id'] = bank.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._sync_bank_vals(dict(vals)) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        vals = self._sync_bank_vals(dict(vals))
        return super().write(vals)

    @api.depends('item_ids')
    def _compute_item_count(self):
        for branch in self:
            branch.item_count = len(branch.item_ids)


class ResUsers(models.Model):
    _inherit = 'res.users'

    # Mở rộng người dùng: gắn chi nhánh công tác mặc định & cho phép tự sửa trong Preferences
    equipment_branch_id = fields.Many2one(
        'equipment.branch',
        string='Chi nhánh công tác',
        help='Chi nhánh làm việc mặc định của nhân viên khi mượn thiết bị.',
    )

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['equipment_branch_id']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['equipment_branch_id']
