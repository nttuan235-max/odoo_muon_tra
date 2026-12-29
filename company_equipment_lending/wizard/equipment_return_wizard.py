# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class EquipmentReturnWizard(models.TransientModel):
    _name = 'equipment.return.wizard'
    _description = 'Wizard Nhận trả thiết bị'

    # 1. Thông tin phiếu mượn, thời điểm nhận trả & danh sách thiết bị kiểm tra lúc trả
    loan_id = fields.Many2one('equipment.loan', string='Phiếu mượn', required=True)
    borrower_id = fields.Many2one(related='loan_id.borrower_id', string='Người mượn', readonly=True)
    return_date = fields.Datetime(string='Thời điểm nhận trả', default=fields.Datetime.now, required=True)
    note = fields.Text(string='Ghi chú nhận trả chung')
    line_ids = fields.One2many(
        'equipment.return.wizard.line',
        'wizard_id',
        string='Checklist tình trạng nhận trả',
    )

    # 2. Nạp sẵn các dòng thiết bị (kèm tình trạng/ảnh user đã gửi trước đó nếu có)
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

    # 3. Xác nhận nhận trả thiết bị
    def action_confirm_return(self):
        self.ensure_one()
        loan = self.loan_id

        # 3.1. Kiểm tra quyền quản lý chi nhánh & trạng thái phiếu hợp lệ
        loan._check_branch_manager_permission()
        if loan.state not in ('return_requested', 'borrowed', 'overdue'):
            raise UserError(_('Chỉ có thể xác nhận nhận trả cho phiếu đang mượn, quá hạn hoặc chờ xác nhận trả!'))

        created_incidents = self.env['equipment.incident']
        tpl_incident = self.env.ref(
            'company_equipment_lending.mail_template_incident_reported', raise_if_not_found=False
        )

        # 3.2. Lưu kết quả kiểm tra lúc trả vào từng dòng phiếu mượn
        for wline in self.line_ids:
            has_issue = wline.condition in ('damaged', 'lost')
            wline.loan_line_id.write({
                'return_condition': wline.condition,
                'return_note': wline.note,
                'return_photo': wline.photo,
                'has_issue': has_issue,
            })

        # 3.3. Đánh dấu phiếu Đã trả; nếu trả sớm hơn hạn dự kiến thì rút ngắn date_to để giải phóng lịch
        loan_vals = {
            'state': 'returned',
            'actual_return_date': self.return_date,
            'return_user_id': self.env.user.id,
        }
        return_day = self.return_date.date() if self.return_date else False
        if return_day and loan.date_from and loan.date_to and loan.date_from < return_day < loan.date_to:
            loan_vals['date_to'] = return_day
        loan.write(loan_vals)
        loan.activity_feedback(['mail.mail_activity_data_todo', 'mail.mail_activity_data_warning'])

        # 3.4. Thu hồi trạng thái đang giữ trên từng thiết bị và phân loại các dòng hỏng/mất
        issue_lines = []
        item_vals_map = {}

        # 3.2. Lưu kết quả kiểm tra lúc trả vào từng dòng phiếu mượn
        for wline in self.line_ids:
            item = wline.item_id
            has_issue = wline.condition in ('damaged', 'lost')

            item_vals = item_vals_map.setdefault(item.id, {})
            if item.tracking_mode == 'serial':
                item_vals.update({
                    'last_condition': 'damaged' if has_issue else wline.condition,
                    'condition_note': wline.note or False,
                    'last_condition_photo': wline.photo or False,
                })
            if item.current_loan_id == loan:
                item_vals.update({
                    'current_holder_id': False,
                    'current_loan_id': False,
                })

            if has_issue:
                issue_lines.append(wline)
            else:
                if item.state == 'borrowed' and item.borrowed_qty == 0:
                    item_vals['state'] = 'available'

        # 3.5. Tính phí trả muộn (nếu trả thực tế > hạn trả dự kiến)
        late_days = 0
        if return_day and loan.date_to and return_day > loan.date_to:
            late_days = (return_day - loan.date_to).days
        total_late_fee = 0.0
        if late_days > 0:
            for wl in self.line_ids:
                if wl.item_id.late_fee_per_day > 0:
                    total_late_fee += wl.item_id.late_fee_per_day * (wl.quantity or 1) * late_days

        # 3.6. Nếu có hư hỏng/mất mát hoặc phí trả muộn -> gộp tạo 1 Biên bản sự cố duy nhất
        if issue_lines or total_late_fee > 0:
            cond_labels = dict(self.line_ids[0]._fields['condition'].selection) if self.line_ids else {}
            target_lines = issue_lines if issue_lines else list(self.line_ids)
            primary_wline = target_lines[0]
            primary_item = primary_wline.item_id
            extra_items = self.env['equipment.item'].browse([
                wl.item_id.id for wl in target_lines[1:] if wl.item_id != primary_item
            ])

            if issue_lines:
                has_loss = any(wl.condition == 'lost' for wl in issue_lines)
                incident_type = 'loss' if has_loss else 'damage'
                severity = 'critical' if has_loss else 'high'
            else:
                incident_type = 'late_return'
                severity = 'low'

            total_est_cost = total_late_fee
            desc_parts = []
            first_photo = False
            for wl in issue_lines:
                wl_item = wl.item_id
                wl_qty = wl.quantity or 1
                if wl.condition == 'lost' and wl_item.loss_penalty_amount > 0:
                    total_est_cost += wl_item.loss_penalty_amount * wl_qty
                elif wl.condition == 'damaged' and wl_item.damage_penalty_amount > 0:
                    total_est_cost += wl_item.damage_penalty_amount * wl_qty
                cond_text = cond_labels.get(wl.condition, wl.condition)
                detail_text = wl.note or _('Phát hiện %s khi nhận trả từ phiếu %s.') % (cond_text, loan.name)
                if len(issue_lines) > 1:
                    desc_parts.append(f'- {wl_item.display_name} (SL: {wl_qty}, {cond_text}): {detail_text}')
                else:
                    desc_parts.append(detail_text)
                if not first_photo and wl.photo:
                    first_photo = wl.photo

                wl_vals = item_vals_map.setdefault(wl_item.id, {})
                if wl_item.tracking_mode == 'serial' or wl_item.maintenance_qty >= wl_item.total_qty:
                    wl_vals['state'] = 'maintenance'
                elif wl_item.state == 'borrowed' and wl_item.borrowed_qty == 0:
                    wl_vals['state'] = 'available'

            if total_late_fee > 0:
                desc_parts.append(
                    _('Phí trả muộn %s ngày (Hạn trả: %s, Trả thực tế: %s): %s đ.')
                    % (late_days, loan.date_to, return_day, f'{total_late_fee:,.0f}')
                )

            incident = self.env['equipment.incident'].create({
                'loan_id': loan.id,
                'loan_line_id': primary_wline.loan_line_id.id,
                'item_id': primary_item.id,
                'extra_item_ids': [(6, 0, extra_items.ids)],
                'quantity': primary_wline.quantity or 1,
                'responsible_user_id': loan.borrower_id.id,
                'incident_type': incident_type,
                'severity': severity,
                'late_days': late_days,
                'late_fee': total_late_fee,
                'estimated_cost': total_est_cost,
                'description': '\n'.join(desc_parts),
                'photo': first_photo,
            })
            created_incidents |= incident

            if tpl_incident:
                tpl_incident.send_mail(incident.id, force_send=False)
            affected_names = ', '.join([wl.item_id.name for wl in target_lines])
            for manager in loan.branch_id.manager_ids:
                incident.activity_schedule(
                    'mail.mail_activity_data_warning',
                    user_id=manager.id,
                    summary=_('Sự cố / Phí phát sinh %s (%s)') % (affected_names, incident.name),
                    note=_('Phát sinh từ phiếu %s bởi %s:\n%s') % (
                        loan.name,
                        loan.borrower_id.name,
                        '\n'.join(desc_parts),
                    ),
                )

        # 3.7. Cập nhật trạng thái thiết bị, ghi Chatter và mở popup Biên bản sự cố (nếu có)
        for item_id, vals in item_vals_map.items():
            if vals:
                self.env['equipment.item'].browse(item_id).write(vals)

        msg = _('Đã nhận trả thiết bị từ %s vào lúc %s.') % (
            loan.borrower_id.name, self.return_date
        )
        if created_incidents:
            msg += '<br/>' + _('Phát sinh %s biên bản sự cố: %s') % (
                len(created_incidents), ', '.join(created_incidents.mapped('name'))
            )
        if self.note:
            msg += '<br/>' + _('Ghi chú: %s') % self.note
        loan.message_post(body=msg)

        # Nếu có phát sinh hư hỏng/mất mát -> mở ngay popup Biên bản sự cố đã điền sẵn thông tin & ảnh
        if len(created_incidents) == 1:
            return {
                'name': _('Biên bản sự cố / Bảo trì thiết bị'),
                'type': 'ir.actions.act_window',
                'res_model': 'equipment.incident',
                'res_id': created_incidents[0].id,
                'view_mode': 'form',
                'target': 'new',
            }
        if len(created_incidents) > 1:
            return {
                'name': _('Các biên bản sự cố vừa tạo'),
                'type': 'ir.actions.act_window',
                'res_model': 'equipment.incident',
                'view_mode': 'tree,form',
                'domain': [('id', 'in', created_incidents.ids)],
                'target': 'current',
            }
        return {'type': 'ir.actions.act_window_close'}


class EquipmentReturnWizardLine(models.TransientModel):
    _name = 'equipment.return.wizard.line'
    _description = 'Chi tiết nhận trả thiết bị'

    # Chi tiết từng dòng thiết bị trong wizard nhận trả (hiển thị kèm tình trạng lúc giao để đối chiếu)
    wizard_id = fields.Many2one('equipment.return.wizard', required=True, ondelete='cascade')
    loan_line_id = fields.Many2one('equipment.loan.line', required=True)
    item_id = fields.Many2one('equipment.item', string='Thiết bị', required=True)
    quantity = fields.Integer(string='Số lượng')
    handover_condition = fields.Selection(
        related='loan_line_id.handover_condition',
        string='Tình trạng lúc giao',
        readonly=True,
    )
    handover_note = fields.Text(
        related='loan_line_id.handover_note',
        string='Ghi chú lúc giao',
        readonly=True,
    )
    condition = fields.Selection(
        [
            ('good', 'Tốt / Nguyên vẹn'),
            ('minor_wear', 'Trầy xước nhẹ'),
            ('damaged', 'Hư hỏng'),
            ('lost', 'Mất mát'),
        ],
        string='Tình trạng nhận trả',
        required=True,
        default='good',
    )
    note = fields.Char(string='Mô tả hư hỏng / ghi chú')
    photo = fields.Image(string='Ảnh minh chứng', max_width=1024, max_height=1024)
