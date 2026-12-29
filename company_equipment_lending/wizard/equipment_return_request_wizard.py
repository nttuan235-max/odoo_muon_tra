# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class EquipmentReturnRequestWizard(models.TransientModel):
    _name = 'equipment.return.request.wizard'
    _description = 'Wizard Người mượn gửi yêu cầu trả thiết bị'

    # 1. Thông tin phiếu mượn, ghi chú & danh sách thiết bị gửi trả
    loan_id = fields.Many2one('equipment.loan', string='Phiếu mượn', required=True)
    borrower_id = fields.Many2one(related='loan_id.borrower_id', string='Người mượn', readonly=True)
    note = fields.Text(string='Ghi chú khi gửi trả')
    line_ids = fields.One2many(
        'equipment.return.request.wizard.line',
        'wizard_id',
        string='Tình trạng & ảnh thiết bị trả',
    )

    # 2. Nạp sẵn các dòng thiết bị từ phiếu mượn vào wizard gửi yêu cầu trả
    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        loan_id = res.get('loan_id') or self.env.context.get('default_loan_id')
        if loan_id:
            loan = self.env['equipment.loan'].browse(loan_id)
            lines = []
            for line in loan.line_ids:
                lines.append((0, 0, {
                    'loan_line_id': line.id,
                    'item_id': line.item_id.id,
                    'quantity': line.quantity,
                    'condition': line.return_condition or 'good',
                    'note': line.return_note or '',
                    'photo': line.return_photo,
                }))
            res['line_ids'] = lines
        return res

    # 3. Xác nhận gửi yêu cầu trả: lưu ảnh/tình trạng, đổi trạng thái phiếu và tạo activity cho quản lý
    def action_submit_return_request(self):
        self.ensure_one()
        loan = self.loan_id
        user = self.env.user
        is_manager = user.has_group('company_equipment_lending.group_equipment_branch_manager')
        if loan.borrower_id != user and not is_manager:
            raise AccessError(_('Chỉ người mượn hoặc Quản lý chi nhánh mới được gửi yêu cầu trả thiết bị!'))
        if loan.state not in ('borrowed', 'overdue'):
            raise UserError(_('Chỉ có thể gửi yêu cầu trả cho phiếu đang mượn hoặc quá hạn!'))

        for wline in self.line_ids:
            wline.loan_line_id.sudo().write({
                'return_condition': wline.condition,
                'return_note': wline.note,
                'return_photo': wline.photo,
                'has_issue': wline.condition in ('damaged', 'lost'),
            })

        loan.sudo().write({'state': 'return_requested'})

        msg = _('Người mượn %s đã gửi yêu cầu trả thiết bị (kèm ảnh kiểm tra tình trạng).') % user.name
        if self.note:
            msg += '<br/>' + _('Ghi chú: %s') % self.note
        loan.sudo().message_post(body=msg)

        for manager in loan.branch_id.manager_ids:
            loan.sudo().activity_schedule(
                'mail.mail_activity_data_todo',
                user_id=manager.id,
                summary=_('Xác nhận nhận trả thiết bị: %s') % loan.name,
                note=_('Nhân viên %s đã gửi ảnh và yêu cầu xác nhận trả thiết bị cho phiếu %s. Vui lòng kiểm tra tình trạng bảo toàn và xác nhận.')
                % (loan.borrower_id.name, loan.name),
            )
        return {'type': 'ir.actions.act_window_close'}


class EquipmentReturnRequestWizardLine(models.TransientModel):
    _name = 'equipment.return.request.wizard.line'
    _description = 'Chi tiết yêu cầu trả thiết bị'

    # Chi tiết từng dòng thiết bị trong wizard gửi yêu cầu trả
    wizard_id = fields.Many2one('equipment.return.request.wizard', required=True, ondelete='cascade')
    loan_line_id = fields.Many2one('equipment.loan.line', required=True)
    item_id = fields.Many2one('equipment.item', string='Thiết bị', required=True)
    quantity = fields.Integer(string='Số lượng')
    handover_condition = fields.Selection(
        related='loan_line_id.handover_condition',
        string='Tình trạng lúc giao',
        readonly=True,
    )
    condition = fields.Selection(
        [
            ('good', 'Tốt / Nguyên vẹn'),
            ('minor_wear', 'Trầy xước nhẹ'),
            ('damaged', 'Hư hỏng'),
            ('lost', 'Mất mát'),
        ],
        string='Tình trạng hiện tại',
        required=True,
        default='good',
    )
    note = fields.Char(string='Ghi chú tình trạng')
    photo = fields.Image(string='Ảnh chụp thiết bị lúc trả', max_width=1024, max_height=1024)
