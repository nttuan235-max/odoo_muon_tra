# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import html_escape


class EquipmentHandoverWizard(models.TransientModel):
    _name = 'equipment.handover.wizard'
    _description = 'Wizard Bàn giao thiết bị'

    # 1. Thông tin phiếu mượn & thời điểm bàn giao
    loan_id = fields.Many2one('equipment.loan', string='Phiếu mượn', required=True)
    borrower_id = fields.Many2one(related='loan_id.borrower_id', string='Người mượn', readonly=True)
    date_from = fields.Date(related='loan_id.date_from', string='Ngày mượn dự kiến', readonly=True)
    handover_date = fields.Datetime(string='Thời điểm bàn giao', default=fields.Datetime.now, required=True)

    # 2. Cờ cảnh báo & xác nhận khi bàn giao sớm hơn ngày mượn dự kiến
    is_early_handover = fields.Boolean(
        string='Bàn giao trước ngày mượn dự kiến',
        compute='_compute_is_early_handover',
    )
    allow_early_handover = fields.Boolean(
        string='Xác nhận cho phép bàn giao sớm',
        default=False,
        help='Tích chọn nếu Quản lý kho có chủ đích cho xuất thiết bị trước Ngày mượn dự kiến.',
    )

    # 3. Ghi chú chung & danh sách thiết bị kiểm tra lúc giao
    note = fields.Text(string='Ghi chú bàn giao chung')
    line_ids = fields.One2many(
        'equipment.handover.wizard.line',
        'wizard_id',
        string='Checklist tình trạng bàn giao',
    )

    # 4. Nạp sẵn checklist từ các dòng phiếu mượn (kế thừa tình trạng/ảnh gần nhất cho thiết bị Serial)
    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        loan_id = res.get('loan_id') or self.env.context.get('default_loan_id')
        if loan_id:
            loan = self.env['equipment.loan'].browse(loan_id)
            lines = []
            for line in loan.line_ids:
                item = line.item_id
                is_serial = item.tracking_mode == 'serial'
                lines.append((0, 0, {
                    'loan_line_id': line.id,
                    'item_id': item.id,
                    'quantity': line.quantity,
                    'condition': line.handover_condition or (item.last_condition if is_serial else 'good') or 'good',
                    'note': line.handover_note or (item.condition_note if is_serial else '') or '',
                    'photo': line.handover_photo or (item.last_condition_photo if is_serial else False),
                }))
            res['line_ids'] = lines
        return res

    # 5. Tự động kiểm tra xem ngày bàn giao (theo múi giờ user) có sớm hơn Ngày mượn dự kiến không
    @api.depends('handover_date', 'loan_id.date_from')
    def _compute_is_early_handover(self):
        for wiz in self:
            if wiz.handover_date and wiz.loan_id and wiz.loan_id.date_from:
                handover_day = fields.Datetime.context_timestamp(wiz, wiz.handover_date).date()
                wiz.is_early_handover = handover_day < wiz.loan_id.date_from
            else:
                wiz.is_early_handover = False

    # 6. Xử lý xác nhận bàn giao thiết bị
    def action_confirm_handover(self):
        self.ensure_one()
        loan = self.loan_id

        # 6.1. Kiểm tra quyền quản lý kho chi nhánh & trạng thái phiếu phải là Đã duyệt
        loan._check_branch_manager_permission()
        if loan.state != 'approved':
            raise UserError(_('Chỉ có thể bàn giao cho phiếu ở trạng thái Đã duyệt!'))

        # 6.2. Chặn nếu bàn giao sớm mà chưa tích xác nhận cho phép xuất trước
        if self.is_early_handover and not self.allow_early_handover:
            handover_day = fields.Datetime.context_timestamp(self, self.handover_date).date()
            raise UserError(
                _(
                    'Thời điểm bàn giao (%s) đang sớm hơn Ngày mượn dự kiến (%s)! '
                    'Nếu có chủ đích cho xuất trước, vui lòng tích chọn "Xác nhận cho phép bàn giao sớm" rồi thử lại.'
                )
                % (handover_day, loan.date_from)
            )

        # 6.3. Kiểm tra lại ràng buộc nợ phí/quá hạn, tính toàn vẹn Combo Kit và tồn khả dụng
        loan._check_borrower_unpaid_bills()
        loan._check_kit_integrity()
        loan._check_lines_availability()

        # 6.4. Lưu kết quả kiểm tra (tình trạng, ghi chú, ảnh) vào từng dòng phiếu mượn
        for wline in self.line_ids:
            wline.loan_line_id.write({
                'handover_condition': wline.condition,
                'handover_note': wline.note,
                'handover_photo': wline.photo,
            })

        # 6.5. Chuyển phiếu mượn sang trạng thái Đang mượn và ghi nhận người/thời điểm bàn giao
        loan.write({
            'state': 'borrowed',
            'actual_handover_date': self.handover_date,
            'handover_user_id': self.env.user.id,
        })

        # 6.6. Cập nhật người đang giữ & trạng thái Đang mượn trên từng thiết bị
        for line in loan.line_ids:
            item = line.item_id
            vals = {
                'current_holder_id': loan.borrower_id.id,
                'current_loan_id': loan.id,
            }
            if item.tracking_mode == 'serial':
                vals.update({
                    'state': 'borrowed',
                    'last_condition': line.handover_condition or 'good',
                    'condition_note': line.handover_note or False,
                    'last_condition_photo': line.handover_photo or False,
                })
            elif item.available_qty == 0:
                vals['state'] = 'borrowed'
            item.with_context(allow_borrowed_state=True).write(vals)

        # 6.7. Ghi nhật ký bàn giao lên Chatter của phiếu mượn và đóng popup
        msg = _('Đã bàn giao thiết bị cho %s vào lúc %s.') % (
            html_escape(loan.borrower_id.name), self.handover_date
        )
        if self.is_early_handover:
            msg += '<br/>' + _('<em>(Đã xác nhận bàn giao sớm trước ngày mượn dự kiến %s)</em>') % loan.date_from
        if self.note:
            msg += '<br/>' + _('Ghi chú: %s') % html_escape(self.note)
        loan.message_post(body=msg)
        return {'type': 'ir.actions.act_window_close'}


class EquipmentHandoverWizardLine(models.TransientModel):
    _name = 'equipment.handover.wizard.line'
    _description = 'Chi tiết bàn giao thiết bị'

    # Liên kết về wizard cha và dòng phiếu mượn gốc
    wizard_id = fields.Many2one('equipment.handover.wizard', required=True, ondelete='cascade')
    loan_line_id = fields.Many2one('equipment.loan.line', required=True)
    item_id = fields.Many2one('equipment.item', string='Thiết bị', required=True)
    quantity = fields.Integer(string='Số lượng')

    # Kết quả kiểm tra ngoại quan & ảnh minh chứng lúc bàn giao
    condition = fields.Selection(
        [
            ('good', 'Tốt / Nguyên vẹn'),
            ('minor_wear', 'Trầy xước nhẹ'),
            ('damaged', 'Có lỗi sẵn'),
        ],
        string='Tình trạng bàn giao',
        required=True,
        default='good',
    )
    note = fields.Char(string='Ghi chú tình trạng')
    photo = fields.Image(string='Ảnh minh chứng', max_width=1024, max_height=1024)
