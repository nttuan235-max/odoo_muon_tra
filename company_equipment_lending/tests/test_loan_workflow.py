# -*- coding: utf-8 -*-
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestLoanWorkflow(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_borrower = cls.env['res.users'].create({
            'name': 'Workflow Borrower',
            'login': 'wf_borrower',
            'email': 'wf_borrower@example.com',
            'groups_id': [(6, 0, [cls.env.ref('company_equipment_lending.group_equipment_user').id])],
        })
        cls.user_manager = cls.env['res.users'].create({
            'name': 'Workflow Manager',
            'login': 'wf_manager',
            'email': 'wf_manager@example.com',
            'groups_id': [(6, 0, [cls.env.ref('company_equipment_lending.group_equipment_branch_manager').id])],
        })
        cls.branch = cls.env['equipment.branch'].create({
            'name': 'Chi nhánh Workflow',
            'code': 'WF_BR',
            'manager_ids': [(4, cls.user_manager.id)],
        })
        cls.cat_serial = cls.env['equipment.category'].create({
            'name': 'Laptop WF',
            'code': 'WF_LAP',
            'tracking_mode': 'serial',
            'max_loan_days': 10,
        })
        cls.cat_qty = cls.env['equipment.category'].create({
            'name': 'Cable WF',
            'code': 'WF_CAB',
            'tracking_mode': 'quantity',
            'max_loan_days': 10,
        })
        cls.laptop = cls.env['equipment.item'].create({
            'name': 'Laptop ThinkPad WF',
            'serial_number': 'SN-WF-001',
            'branch_id': cls.branch.id,
            'category_id': cls.cat_serial.id,
            'total_qty': 1,
        })
        cls.cable = cls.env['equipment.item'].create({
            'name': 'Cáp HDMI WF',
            'branch_id': cls.branch.id,
            'category_id': cls.cat_qty.id,
            'total_qty': 5,
        })

    def test_01_serial_double_booking_and_constraints(self):
        """Chặn đặt trùng lịch thiết bị Serial, date_to <= date_from và xóa phiếu ngoài draft."""
        today = fields.Date.today()
        loan1 = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=3),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan1.action_submit()
        loan1.action_approve()

        # Giao nhau [today+2, today+4] -> bị chặn
        loan2 = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=2),
            'date_to': today + timedelta(days=4),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        with self.assertRaises(ValidationError):
            loan2.action_submit()

        # Nối tiếp [today+3, today+5] -> hợp lệ
        loan3 = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=3),
            'date_to': today + timedelta(days=5),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan3.action_submit()
        self.assertEqual(loan3.state, 'submitted')

        # Chặn date_to <= date_from
        with self.assertRaises(ValidationError):
            self.env['equipment.loan'].create({
                'borrower_id': self.user_borrower.id,
                'branch_id': self.branch.id,
                'date_from': today,
                'date_to': today,
            })

        # Chặn chọn trùng cùng 1 thiết bị nhiều dòng trong cùng 1 phiếu
        with self.assertRaises(Exception):
            self.env['equipment.loan'].create({
                'borrower_id': self.user_borrower.id,
                'branch_id': self.branch.id,
                'date_from': today + timedelta(days=10),
                'date_to': today + timedelta(days=12),
                'line_ids': [
                    (0, 0, {'item_id': self.cable.id, 'quantity': 1}),
                    (0, 0, {'item_id': self.cable.id, 'quantity': 1}),
                ],
            })

        # Chặn xóa phiếu không ở trạng thái draft / cancelled
        with self.assertRaises(UserError):
            loan1.unlink()

        # Cho phép xóa phiếu ở trạng thái cancelled
        loan_cancel = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=15),
            'date_to': today + timedelta(days=16),
            'line_ids': [(0, 0, {'item_id': self.cable.id, 'quantity': 1})],
        })
        loan_cancel.action_cancel()
        self.assertEqual(loan_cancel.state, 'cancelled')
        loan_cancel.unlink()

    def test_02_quantity_availability_over_period(self):
        """Kiểm tra tồn khả dụng theo khoảng thời gian cho thiết bị theo số lượng."""
        today = fields.Date.today()
        loan1 = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.cable.id, 'quantity': 3})],
        })
        loan1.action_submit()
        loan1.action_approve()

        loan2 = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=1),
            'date_to': today + timedelta(days=3),
            'line_ids': [(0, 0, {'item_id': self.cable.id, 'quantity': 3})],
        })
        with self.assertRaises(ValidationError):
            loan2.action_submit()

        loan2.line_ids.write({'quantity': 2})
        loan2.action_submit()
        self.assertEqual(loan2.state, 'submitted')

    def test_03_handover_return_and_incident_creation(self):
        """Test bàn giao -> cập nhật current_holder_id -> nhận trả hỏng -> tự sinh incident & khóa bảo trì."""
        today = fields.Date.today()
        loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan.action_submit()
        loan.action_approve()

        handover_wiz = self.env['equipment.handover.wizard'].with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        handover_wiz.line_ids.write({'condition': 'good', 'note': 'Nguyên vẹn'})
        handover_wiz.action_confirm_handover()

        self.assertEqual(loan.state, 'borrowed')
        self.assertEqual(self.laptop.state, 'borrowed')
        self.assertEqual(self.laptop.current_holder_id, self.user_borrower)
        self.assertEqual(self.laptop.current_loan_id, loan)

        # Bước 1: Người mượn (Borrower) tự gửi yêu cầu trả thiết bị kèm ghi chú tình trạng
        req_wiz = self.env['equipment.return.request.wizard'].with_user(self.user_borrower).with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id, 'note': 'Em gửi trả máy kèm ảnh'})
        req_wiz.line_ids.write({'condition': 'damaged', 'note': 'Vỡ màn hình góc phải'})
        req_wiz.action_submit_return_request()
        self.assertEqual(loan.state, 'return_requested')

        # Bước 2: Quản lý chi nhánh xem tình trạng/ảnh user gửi và xác nhận nhận trả -> mở popup sự cố
        return_wiz = self.env['equipment.return.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        self.assertEqual(return_wiz.line_ids[0].handover_condition, 'good')
        self.assertEqual(return_wiz.line_ids[0].condition, 'damaged')
        action_res = return_wiz.action_confirm_return()

        self.assertEqual(loan.state, 'returned')
        self.assertEqual(self.laptop.state, 'maintenance')
        self.assertFalse(self.laptop.current_holder_id)
        self.assertEqual(loan.incident_count, 1)
        incident = loan.incident_ids[0]
        self.assertEqual(incident.incident_type, 'damage')
        self.assertEqual(incident.responsible_user_id, self.user_borrower)
        self.assertEqual(action_res['res_model'], 'equipment.incident')
        self.assertEqual(action_res['res_id'], incident.id)
        self.assertEqual(action_res['target'], 'new')

    def test_04_export_excel_wizard_url(self):
        """Kiểm tra Wizard xuất báo cáo Excel trả về đúng action URL."""
        today = fields.Date.today()
        wiz = self.env['equipment.export.report.wizard'].create({
            'date_from': today - timedelta(days=7),
            'date_to': today,
            'branch_id': self.branch.id,
        })
        action = wiz.action_export_excel()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        self.assertIn('/company_equipment_lending/export_excel', action['url'])

    def test_05_block_manual_borrowed_and_quick_borrow(self):
        """Chặn kéo thủ công thiết bị sang Đang mượn và kiểm tra nút Mượn nhanh."""
        with self.assertRaises(UserError):
            self.laptop.write({'state': 'borrowed'})

        action = self.laptop.action_quick_borrow()
        self.assertEqual(action['res_model'], 'equipment.loan')
        self.assertEqual(action['context']['default_branch_id'], self.branch.id)
        self.assertEqual(action['context']['default_line_ids'][0][2]['item_id'], self.laptop.id)

        # Khi laptop đang có phiếu mượn [today -> today+3], bấm Đặt lịch trước sẽ gợi ý ngày trả + 1 (today + 4)
        today = fields.Date.today()
        active_loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=3),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        active_loan.action_submit()
        active_loan.action_approve()

        next_action = self.laptop.action_quick_borrow()
        self.assertEqual(next_action['context']['default_date_from'], today + timedelta(days=4))

        # Tạo báo cáo sự cố thủ công -> tự chuyển thiết bị sang maintenance & chặn Đặt lịch/Mượn nhanh
        inc = self.env['equipment.incident'].create({
            'item_id': self.laptop.id,
            'incident_type': 'malfunction',
            'severity': 'medium',
            'expected_repair_date': today + timedelta(days=5),
            'description': 'Lỗi quạt tản nhiệt',
        })
        self.assertEqual(self.laptop.state, 'maintenance')
        with self.assertRaises(UserError):
            self.laptop.action_quick_borrow()
        inc.action_investigate()
        inc.action_resolve()
        self.assertEqual(inc.actual_repair_date, today)
        inc.action_close()
        self.assertEqual(self.laptop.state, 'available')

    def test_06_partial_maintenance_on_quantity_item(self):
        """Thiết bị theo số lượng bị hỏng 1 phần thì vẫn cho phép mượn phần còn lại."""
        today = fields.Date.today()
        # self.cable có total_qty = 5; báo hỏng 2 cái -> còn 3 cái vẫn sẵn sàng mượn
        inc = self.env['equipment.incident'].create({
            'item_id': self.cable.id,
            'quantity': 2,
            'incident_type': 'damage',
            'severity': 'medium',
            'description': 'Hỏng đầu cắm 2 sợi',
        })
        self.assertEqual(self.cable.state, 'available')
        self.assertEqual(self.cable.maintenance_qty, 2)
        self.assertEqual(self.cable.available_qty, 3)

        # Mượn 4 cái -> vượt quá 3 cái khả dụng -> chặn
        loan_over = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.cable.id, 'quantity': 4})],
        })
        with self.assertRaises(ValidationError):
            loan_over.action_submit()

        # Mượn 3 cái còn lại -> thành công
        loan_ok = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.cable.id, 'quantity': 3})],
        })
        loan_ok.action_submit()
        self.assertEqual(loan_ok.state, 'submitted')

        # Đóng sự cố -> số lượng khả dụng về lại 5
        inc.action_close()
        self.assertEqual(self.cable.maintenance_qty, 0)
        self.assertEqual(self.cable.available_qty, 5)

    def test_07_return_photo_note_inherited_and_cleared_after_maintenance(self):
        """User trước trả kèm ảnh & ghi chú -> user sau thấy khi đặt/bàn giao; đóng bảo trì xong thì xóa sạch."""
        import base64
        import io
        from PIL import Image
        from odoo.tests.common import Form

        buf = io.BytesIO()
        Image.new('RGB', (10, 10), color='red').save(buf, format='PNG')
        sample_png = base64.b64encode(buf.getvalue())
        today = fields.Date.today()

        # User 1 mượn laptop (serial) và cáp (quantity): bàn giao có ghi chú & ảnh lúc giao
        loan1 = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [
                (0, 0, {'item_id': self.laptop.id, 'quantity': 1}),
                (0, 0, {'item_id': self.cable.id, 'quantity': 1}),
            ],
        })
        loan1.action_submit()
        loan1.action_approve()

        hw1 = self.env['equipment.handover.wizard'].with_context(default_loan_id=loan1.id).create({'loan_id': loan1.id})
        hw1.line_ids.write({
            'condition': 'minor_wear',
            'note': 'Trầy nhẹ góc phải vỏ máy',
            'photo': sample_png,
        })
        hw1.action_confirm_handover()

        # Thiết bị serial lưu lại tình trạng lúc giao; thiết bị theo số lượng KHÔNG lưu
        self.assertEqual(self.laptop.last_condition, 'minor_wear')
        self.assertEqual(self.laptop.condition_note, 'Trầy nhẹ góc phải vỏ máy')
        self.assertTrue(self.laptop.last_condition_photo)
        self.assertFalse(self.cable.condition_note)
        self.assertFalse(self.cable.last_condition_photo)

        rw1 = self.env['equipment.return.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan1.id
        ).create({'loan_id': loan1.id})
        rw1.line_ids.write({
            'condition': 'minor_wear',
            'note': 'Trầy nhẹ góc phải vỏ máy',
            'photo': sample_png,
        })
        rw1.action_confirm_return()

        self.assertEqual(self.laptop.state, 'available')
        self.assertEqual(self.laptop.last_condition, 'minor_wear')
        self.assertEqual(self.laptop.condition_note, 'Trầy nhẹ góc phải vỏ máy')
        self.assertTrue(self.laptop.last_condition_photo)

        # User 2 tạo phiếu mượn mới -> laptop kế thừa ghi chú & ảnh; cáp (quantity) thì KHÔNG kế thừa
        with Form(self.env['equipment.loan'].with_user(self.user_borrower)) as f:
            f.branch_id = self.branch
            f.date_from = today + timedelta(days=3)
            f.date_to = today + timedelta(days=5)
            with f.line_ids.new() as l:
                l.item_id = self.laptop
                self.assertEqual(l.handover_condition, 'minor_wear')
                self.assertEqual(l.handover_note, 'Trầy nhẹ góc phải vỏ máy')
                self.assertTrue(l.handover_photo)
            with f.line_ids.new() as l2:
                l2.item_id = self.cable
                self.assertEqual(l2.handover_condition, 'good')
                self.assertFalse(l2.handover_note)
                self.assertFalse(l2.handover_photo)
            loan2 = f.save()

        loan2.action_submit()
        loan2.with_user(self.user_manager).action_approve()
        hw2 = self.env['equipment.handover.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan2.id
        ).create({'loan_id': loan2.id, 'allow_early_handover': True})
        self.assertEqual(hw2.line_ids[0].condition, 'minor_wear')
        self.assertEqual(hw2.line_ids[0].note, 'Trầy nhẹ góc phải vỏ máy')
        self.assertTrue(hw2.line_ids[0].photo)
        hw2.action_confirm_handover()

        # User 2 trả máy bị hỏng -> sinh sự cố -> đóng bảo trì -> xóa sạch ghi chú & ảnh tình trạng cũ
        rw2 = self.env['equipment.return.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan2.id
        ).create({'loan_id': loan2.id})
        rw2.line_ids.write({
            'condition': 'damaged',
            'note': 'Hỏng bản lề',
            'photo': sample_png,
        })
        rw2.action_confirm_return()
        self.assertEqual(self.laptop.state, 'maintenance')
        self.assertEqual(self.laptop.last_condition, 'damaged')

        inc = self.env['equipment.incident'].search([('item_id', '=', self.laptop.id), ('state', '!=', 'closed')], limit=1)
        inc.action_investigate()
        # Hư hỏng bắt buộc nhập chi phí dự kiến & xác nhận thanh toán trước khi Đã khắc phục
        with self.assertRaises(UserError):
            inc.action_resolve()
        inc.estimated_cost = 500000
        with self.assertRaises(UserError):
            inc.action_resolve()
        inc.action_mark_paid()
        self.assertEqual(inc.payment_state, 'paid')
        inc.action_resolve()
        inc.action_close()

        self.assertEqual(self.laptop.state, 'available')
        self.assertEqual(self.laptop.last_condition, 'good')
        self.assertFalse(self.laptop.condition_note)
        self.assertFalse(self.laptop.last_condition_photo)

    def test_08_incident_vietqr_and_webhook_payment(self):
        """Kiểm tra sinh mã VietQR động trên Biên bản sự cố và tự động cập nhật đã thanh toán qua Webhook."""
        self.branch.write({
            'bank_bin': 'MB',
            'bank_account_no': '0123456789',
            'bank_account_name': 'CONG TY TEST',
        })
        inc = self.env['equipment.incident'].create({
            'item_id': self.laptop.id,
            'responsible_user_id': self.user_borrower.id,
            'incident_type': 'damage',
            'severity': 'high',
            'estimated_cost': 500000,
            'description': 'Vỡ màn hình cần đền bù',
        })
        self.assertEqual(inc.payment_status, 'unpaid')
        self.assertTrue(inc.payment_reference.startswith('INC'))
        self.assertIn('https://img.vietqr.io/image/MB-0123456789-compact2.png', inc.payment_qr_html)
        self.assertIn('amount=500000', inc.payment_qr_html)
        self.assertIn(inc.payment_reference, inc.payment_qr_html)

        # Nhận thanh toán một phần qua webhook -> trạng thái 'pending'
        inc._process_webhook_payment(200000, transaction_ref='FT260001', content=f'CK {inc.payment_reference}')
        self.assertEqual(inc.payment_status, 'pending')
        self.assertEqual(inc.paid_amount, 200000)

        # Nhận nốt phần còn lại qua webhook -> tự chuyển 'paid'
        inc._process_webhook_payment(300000, transaction_ref='FT260002', content=f'CK {inc.payment_reference}')
        self.assertEqual(inc.payment_status, 'paid')
        self.assertEqual(inc.paid_amount, 500000)
        self.assertEqual(inc.transaction_ref, 'FT260002')
        self.assertTrue(inc.payment_date)

    def test_09_return_two_lost_items_single_incident_and_combined_cost(self):
        """Mượn 2 thiết bị khác nhau và báo mất cả 2 chỉ sinh 1 mã sự cố với tổng tiền đền bù cộng gộp."""
        self.laptop.loss_penalty_amount = 15000000
        self.cable.loss_penalty_amount = 200000

        today = fields.Date.today()
        loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [
                (0, 0, {'item_id': self.laptop.id, 'quantity': 1}),
                (0, 0, {'item_id': self.cable.id, 'quantity': 2}),
            ],
        })
        loan.action_submit()
        loan.action_approve()

        handover_wiz = self.env['equipment.handover.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        handover_wiz.action_confirm_handover()
        self.assertEqual(loan.state, 'borrowed')

        return_wiz = self.env['equipment.return.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        for wline in return_wiz.line_ids:
            wline.condition = 'lost'
            wline.note = f'Mất {wline.item_id.name}'
        action_res = return_wiz.action_confirm_return()

        incidents = self.env['equipment.incident'].search([('loan_id', '=', loan.id)])
        self.assertEqual(len(incidents), 1)
        inc = incidents[0]
        self.assertEqual(action_res.get('res_id'), inc.id)
        self.assertEqual(inc.item_id, self.laptop)
        self.assertEqual(inc.extra_item_ids, self.cable)
        self.assertEqual(inc.incident_type, 'loss')
        self.assertEqual(inc.estimated_cost, 15400000)
        self.assertEqual(self.laptop.state, 'maintenance')

    def test_10_inter_branch_transit_reservation(self):
        """Mượn khác chi nhánh tự giữ chỗ thêm ngày vận chuyển mỗi chiều và chặn trùng lịch trong ngày vận chuyển."""
        other_branch = self.env['equipment.branch'].create({
            'name': 'Chi nhánh Hà Nội WF',
            'code': 'WF_HN',
            'inter_branch_transit_days': 1,
        })
        self.branch.inter_branch_transit_days = 1
        self.user_borrower.equipment_branch_id = other_branch.id
        self.user_manager.equipment_branch_id = self.branch.id

        today = fields.Date.today()
        loan_inter = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=5),
            'date_to': today + timedelta(days=7),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        self.assertTrue(loan_inter.is_inter_branch)
        self.assertEqual(loan_inter.transit_days, 1)
        self.assertEqual(loan_inter.effective_date_from, today + timedelta(days=4))
        self.assertEqual(loan_inter.effective_date_to, today + timedelta(days=8))
        loan_inter.action_submit()
        loan_inter.action_approve()

        # Người cùng chi nhánh đặt ngày today+7..today+9 (trùng ngày vận chuyển trả về today+8) -> bị chặn
        loan_overlap = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=7),
            'date_to': today + timedelta(days=9),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        self.assertFalse(loan_overlap.is_inter_branch)
        with self.assertRaises(ValidationError):
            loan_overlap.action_submit()

        # Đặt từ today+8..today+10 (sau khi vận chuyển trả về xong) -> thành công
        loan_ok = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=8),
            'date_to': today + timedelta(days=10),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan_ok.action_submit()
        self.assertEqual(loan_ok.state, 'submitted')

    def test_11_damage_and_late_return_fees(self):
        """Kiểm tra tự động tính phí hỏng hóc + cộng thêm phí trả muộn khi nhận trả."""
        self.laptop.damage_penalty_amount = 500000
        self.laptop.late_fee_per_day = 100000

        today = fields.Date.today()
        loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today - timedelta(days=5),
            'date_to': today - timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan.action_submit()
        loan.action_approve()

        handover_wiz = self.env['equipment.handover.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        handover_wiz.action_confirm_handover()

        # Trả trễ 2 ngày và báo hư hỏng -> Phí hỏng (500.000) + Phí trả muộn (2 * 100.000 = 200.000) = 700.000
        return_wiz = self.env['equipment.return.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan.id
        ).create({
            'loan_id': loan.id,
            'return_date': fields.Datetime.now(),
        })
        return_wiz.line_ids[0].condition = 'damaged'
        return_wiz.line_ids[0].note = 'Trầy móp vỏ máy'
        return_wiz.action_confirm_return()

        inc = self.env['equipment.incident'].search([('loan_id', '=', loan.id)], limit=1)
        self.assertTrue(inc)
        self.assertEqual(inc.incident_type, 'damage')
        self.assertEqual(inc.late_days, 2)
        self.assertEqual(inc.late_fee, 200000)
        self.assertEqual(inc.estimated_cost, 700000)

    def test_12_set_available_closes_maintenance_incident(self):
        """Đưa thiết bị vào bảo trì rồi bấm Chuyển Sẵn sàng phải tự đóng sự cố bảo trì để mượn lại được."""
        self.laptop.action_set_maintenance()
        self.assertEqual(self.laptop.state, 'maintenance')
        self.assertEqual(self.laptop.available_qty, 0)
        maint_inc = self.env['equipment.incident'].search([
            ('item_id', '=', self.laptop.id),
            ('state', '!=', 'closed'),
        ], limit=1)
        self.assertTrue(maint_inc)

        self.laptop.action_set_available()
        self.assertEqual(self.laptop.state, 'available')
        self.assertEqual(maint_inc.state, 'closed')
        self.assertEqual(self.laptop.maintenance_qty, 0)
        self.assertEqual(self.laptop.available_qty, 1)

    def test_13_inter_branch_fee_payment(self):
        """Mượn liên chi nhánh tự sinh hóa đơn phí vận chuyển khi duyệt và tự đóng khi xác nhận thu tiền."""
        other_branch = self.env['equipment.branch'].create({
            'name': 'Chi nhánh Đà Nẵng',
            'code': 'DN-TEST-FEE',
            'inter_branch_transit_days': 1,
        })
        self.branch.inter_branch_fee = 75000.0
        self.user_borrower.equipment_branch_id = other_branch.id

        today = fields.Date.today()
        loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=3),
            'date_to': today + timedelta(days=5),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        self.assertTrue(loan.is_inter_branch)
        self.assertEqual(loan.inter_branch_fee, 75000.0)
        loan.action_submit()
        self.assertFalse(loan.inter_branch_incident_id)

        loan.action_approve()
        bill = loan.inter_branch_incident_id
        self.assertTrue(bill)
        self.assertEqual(bill.incident_type, 'inter_branch')
        self.assertEqual(bill.estimated_cost, 75000.0)
        self.assertEqual(bill.payment_status, 'unpaid')
        self.assertEqual(self.laptop.state, 'available')
        self.assertEqual(self.laptop.maintenance_qty, 0)

        bill.action_confirm_paid()
        self.assertEqual(bill.payment_status, 'paid')
        self.assertEqual(bill.state, 'closed')

    def test_14_block_second_loan_when_unpaid(self):
        """Chặn gửi duyệt / duyệt phiếu mượn lần 2 nếu người mượn còn hóa đơn chưa thanh toán."""
        other_branch = self.env['equipment.branch'].create({
            'name': 'Chi nhánh Cần Thơ',
            'code': 'CT-TEST-UNPAID',
            'inter_branch_transit_days': 1,
        })
        self.branch.inter_branch_fee = 60000.0
        self.user_borrower.equipment_branch_id = other_branch.id

        today = fields.Date.today()
        loan1 = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=2),
            'date_to': today + timedelta(days=3),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan1.action_submit()
        loan1.action_approve()
        bill = loan1.inter_branch_incident_id
        self.assertEqual(bill.payment_status, 'unpaid')

        # Phiếu mượn lần 2 khi chưa trả tiền hóa đơn của phiếu 1 -> bị chặn khi gửi duyệt
        loan2 = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=10),
            'date_to': today + timedelta(days=12),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        self.assertTrue(loan2.has_unpaid_bills)
        with self.assertRaises(ValidationError):
            loan2.action_submit()

        # Sau khi thanh toán xong -> gửi duyệt & duyệt thành công
        bill.action_confirm_paid()
        self.assertFalse(loan2.has_unpaid_bills)
        loan2.action_submit()
        loan2.action_approve()
        self.assertEqual(loan2.state, 'approved')

    def test_15_early_handover_requires_confirmation(self):
        """Bàn giao trước ngày mượn dự kiến bị chặn nếu chưa tích Xác nhận cho phép bàn giao sớm."""
        today = fields.Date.today()
        loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=3),
            'date_to': today + timedelta(days=5),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan.action_submit()
        loan.action_approve()

        wiz = self.env['equipment.handover.wizard'].with_user(self.user_manager).with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        self.assertTrue(wiz.is_early_handover)
        with self.assertRaises(UserError):
            wiz.action_confirm_handover()

        wiz.allow_early_handover = True
        wiz.action_confirm_handover()
        self.assertEqual(loan.state, 'borrowed')

    def test_16_block_loan_when_borrower_has_overdue(self):
        """Người mượn đang có phiếu quá hạn thì bị chặn gửi duyệt, duyệt và bàn giao phiếu mới."""
        today = fields.Date.today()
        loan_old = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today - timedelta(days=5),
            'date_to': today - timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan_old.action_submit()
        loan_old.action_approve()
        loan_old.sudo().write({'state': 'overdue'})

        other_item = self.env['equipment.item'].create({
            'name': 'Chuột không dây Test Overdue',
            'category_id': self.cat_qty.id,
            'branch_id': self.branch.id,
            'total_qty': 3,
        })
        loan_new = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=1),
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': other_item.id, 'quantity': 1})],
        })
        self.assertTrue(loan_new.has_unpaid_bills)
        with self.assertRaises(ValidationError):
            loan_new.action_submit()

        loan_old.sudo().write({'state': 'returned'})
        self.assertFalse(loan_new.has_unpaid_bills)
        loan_new.action_submit()
        loan_new.action_approve()
        self.assertEqual(loan_new.state, 'approved')

    def test_17_combo_kit_borrow_and_restrictions(self):
        """Kiểm tra mượn theo Bộ (Combo Kit), chặn mượn lẻ khi tắt allow_single_loan và chặn khi thiếu 1 món."""
        mic = self.env['equipment.item'].create({
            'name': 'Micro thu âm Kit Only',
            'category_id': self.cat_serial.id,
            'branch_id': self.branch.id,
            'serial_number': 'SN-MIC-KIT-01',
            'allow_single_loan': False,
        })
        kit = self.env['equipment.kit'].create({
            'name': 'Bộ Livestream Test',
            'branch_id': self.branch.id,
            'line_ids': [
                (0, 0, {'item_id': self.laptop.id, 'quantity': 1}),
                (0, 0, {'item_id': mic.id, 'quantity': 1}),
            ],
        })
        self.assertTrue(kit.is_complete_available)

        # 1. Cố mượn lẻ món đã tắt allow_single_loan -> bị chặn
        with self.assertRaises(UserError):
            mic.action_quick_borrow()

        today = fields.Date.today()
        single_loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=1),
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': mic.id, 'quantity': 1})],
        })
        with self.assertRaises(ValidationError):
            single_loan.action_submit()

        # 2. Mượn theo bộ -> tự bung 2 dòng, nhưng nếu 1 món đang bảo trì -> cảnh báo & chặn gửi duyệt
        mic.action_set_maintenance()
        self.assertFalse(kit.is_complete_available)
        self.assertIn(mic.name, kit.missing_summary)

        kit_loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'kit_id': kit.id,
            'date_from': today + timedelta(days=4),
            'date_to': today + timedelta(days=5),
        })
        self.assertEqual(len(kit_loan.line_ids), 2)
        self.assertTrue(kit_loan.kit_missing_warning)
        with self.assertRaises(ValidationError):
            kit_loan.action_submit()

        # 3. Đưa thiết bị về Sẵn sàng -> mượn trọn bộ thành công (kể cả qua Form UI)
        mic.action_set_available()
        self.assertFalse(kit_loan.kit_missing_warning)
        kit_loan.action_submit()
        kit_loan.action_approve()
        self.assertEqual(kit_loan.state, 'approved')

        with Form(self.env['equipment.loan'].with_user(self.user_borrower).with_context(
            default_branch_id=self.branch.id,
            default_kit_id=kit.id,
        )) as f:
            f.date_from = today + timedelta(days=7)
            f.date_to = today + timedelta(days=8)
            # Thử xóa 1 dòng của bộ trên Form -> hệ thống tự khôi phục lại đủ 2 dòng
            f.line_ids.remove(0)
            self.assertEqual(len(f.line_ids), 2)
            ui_loan = f.save()
        self.assertEqual(len(ui_loan.line_ids), 2)
        self.assertTrue(all(l.kit_id == kit for l in ui_loan.line_ids))
        ui_loan.action_submit()
        self.assertEqual(ui_loan.state, 'submitted')

    def test_18_gemini_ai_suggest_and_chat_mocked(self):
        """Kiểm tra AI Gợi ý thiết bị trên phiếu nháp và Chatbot AI (mock Gemini API)."""
        kit = self.env['equipment.kit'].create({
            'name': 'Bộ Trình Chiếu AI Test',
            'branch_id': self.branch.id,
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        today = fields.Date.today()
        loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=2),
            'date_to': today + timedelta(days=3),
            'purpose': 'Thuyết trình sản phẩm với khách hàng',
        })
        mock_suggest = {
            'kit_id': kit.id,
            'extra_items': [{'item_id': self.cable.id, 'quantity': 2}],
            'reason': 'Đề xuất Bộ Trình Chiếu kèm 2 cáp HDMI cho buổi thuyết trình.',
        }
        with patch.object(type(self.env['equipment.ai.service']), '_call_gemini', return_value=mock_suggest):
            loan.action_ai_suggest()

        self.assertEqual(loan.kit_id, kit)
        self.assertEqual(len(loan.line_ids), 2)
        self.assertIn('Đề xuất Bộ Trình Chiếu', loan.ai_suggestion_note)

        mock_chat = {
            'reply': 'Hiện có sẵn Bộ Trình Chiếu AI Test tại chi nhánh.',
            'draft_action': {
                'branch_id': self.branch.id,
                'kit_id': kit.id,
                'item_id': None,
                'date_from': str(today + timedelta(days=2)),
                'date_to': str(today + timedelta(days=3)),
                'purpose': 'Thuyết trình',
            },
        }
        with patch.object(type(self.env['equipment.ai.service']), '_call_gemini', return_value=mock_chat):
            chat_res = self.env['equipment.ai.service'].chat_assistant('Hôm nay có bộ nào rảnh?')
        self.assertEqual(chat_res['reply'], mock_chat['reply'])
        self.assertEqual(chat_res['draft_action']['kit_id'], kit.id)

        # Kiểm tra tắt AI thủ công -> chặn gọi Gemini
        ai_svc = self.env['equipment.ai.service']
        ai_svc.set_ai_enabled(False)
        self.assertFalse(ai_svc.is_ai_enabled())
        with self.assertRaises(UserError):
            ai_svc.chat_assistant('Test khi đã tắt AI')
        ai_svc.set_ai_enabled(True)
        self.assertTrue(ai_svc.is_ai_enabled())

    def test_19_user_reset_own_cancelled_loan_to_draft(self):
        """Người mượn thường có thể đưa phiếu đã hủy của chính mình về Nháp."""
        today = fields.Date.today()
        loan = self.env['equipment.loan'].with_user(self.user_borrower).create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=1),
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.cable.id, 'quantity': 1})],
        })
        loan.with_user(self.user_borrower).action_cancel()
        self.assertEqual(loan.state, 'cancelled')
        loan.with_user(self.user_borrower).action_reset_draft()
        self.assertEqual(loan.state, 'draft')

    def test_20_security_hardening(self):
        """Kiểm tra phân quyền RPC, escape HTML và chặn NaN trong webhook."""
        self.branch.write({
            'bank_bin': 'MB',
            'bank_account_no': '0123456789',
            'bank_account_name': '<script>alert(1)</script>',
        })
        self.assertNotIn('<script>alert(1)</script>', self.branch.preview_qr_html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', self.branch.preview_qr_html)

        inc = self.env['equipment.incident'].create({
            'item_id': self.laptop.id,
            'responsible_user_id': self.user_borrower.id,
            'incident_type': 'damage',
            'severity': 'high',
            'estimated_cost': 100000,
            'description': 'Test bảo mật',
        })
        self.assertNotIn('<script>alert(1)</script>', inc.payment_qr_html)
        self.assertFalse(inc._process_webhook_payment(float('nan')))

        with self.assertRaises(AccessError):
            inc.with_user(self.user_borrower).action_simulate_webhook_payment()

        with self.assertRaises(AccessError):
            self.laptop.with_user(self.user_manager).action_set_retired()
