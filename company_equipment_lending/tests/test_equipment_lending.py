# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestEquipmentLending(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_borrower = cls.env['res.users'].create({
            'name': 'Nguyen Van A',
            'login': 'borrower_a',
            'email': 'borrower_a@example.com',
            'groups_id': [(6, 0, [cls.env.ref('company_equipment_lending.group_equipment_user').id])],
        })
        cls.user_manager = cls.env['res.users'].create({
            'name': 'Tran Quan Ly',
            'login': 'branch_mgr',
            'email': 'branch_mgr@example.com',
            'groups_id': [(6, 0, [cls.env.ref('company_equipment_lending.group_equipment_branch_manager').id])],
        })
        cls.branch = cls.env['equipment.branch'].create({
            'name': 'Chi nhánh Test',
            'code': 'TEST_BR',
            'manager_ids': [(4, cls.user_manager.id)],
        })
        cls.cat_serial = cls.env['equipment.category'].create({
            'name': 'Laptop Test',
            'code': 'CAT_LAP',
            'tracking_mode': 'serial',
            'max_loan_days': 10,
        })
        cls.cat_qty = cls.env['equipment.category'].create({
            'name': 'Cable Test',
            'code': 'CAT_CAB',
            'tracking_mode': 'quantity',
            'max_loan_days': 10,
        })
        cls.laptop = cls.env['equipment.item'].create({
            'name': 'Laptop ThinkPad T14',
            'serial_number': 'SN-T14-999',
            'branch_id': cls.branch.id,
            'category_id': cls.cat_serial.id,
            'total_qty': 1,
        })
        cls.cable = cls.env['equipment.item'].create({
            'name': 'Cáp HDMI Test',
            'branch_id': cls.branch.id,
            'category_id': cls.cat_qty.id,
            'total_qty': 5,
        })

    def test_01_serial_double_booking_prevented(self):
        """Chặn đặt trùng lịch cho thiết bị theo dõi theo Serial."""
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

        loan2 = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=2),
            'date_to': today + timedelta(days=4),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        with self.assertRaises(ValidationError):
            loan2.action_submit()

        # Lịch nối tiếp không giao nhau (existing.date_to == new.date_from) -> hợp lệ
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

        # Chặn xóa phiếu không ở trạng thái draft (@api.ondelete) kể cả với Admin
        with self.assertRaises(UserError):
            loan1.unlink()

    def test_02_quantity_availability_over_period(self):
        """Kiểm tra tồn khả dụng trong khoảng thời gian cho thiết bị theo số lượng."""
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

        # Còn 2 cái khả dụng -> mượn 3 cái sẽ bị chặn
        loan2 = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today + timedelta(days=1),
            'date_to': today + timedelta(days=3),
            'line_ids': [(0, 0, {'item_id': self.cable.id, 'quantity': 3})],
        })
        with self.assertRaises(ValidationError):
            loan2.action_submit()

        # Mượn 2 cái -> hợp lệ
        loan2.line_ids.write({'quantity': 2})
        loan2.action_submit()
        self.assertEqual(loan2.state, 'submitted')

    def test_03_handover_return_and_incident_creation(self):
        """Kiểm tra vòng đời bàn giao -> nhận trả bị hỏng -> tự tạo sự cố & khóa bảo trì."""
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

        # Bàn giao qua Wizard
        handover_wiz = self.env['equipment.handover.wizard'].with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        handover_wiz.action_confirm_handover()

        self.assertEqual(loan.state, 'borrowed')
        self.assertEqual(self.laptop.state, 'borrowed')
        self.assertEqual(self.laptop.current_holder_id, self.user_borrower)
        self.assertEqual(self.laptop.current_loan_id, loan)

        # Nhận trả qua Wizard với tình trạng Hư hỏng
        return_wiz = self.env['equipment.return.wizard'].with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        return_wiz.line_ids.write({
            'condition': 'damaged',
            'note': 'Vỡ màn hình góc phải',
        })
        return_wiz.action_confirm_return()

        self.assertEqual(loan.state, 'returned')
        self.assertEqual(self.laptop.state, 'maintenance')
        self.assertFalse(self.laptop.current_holder_id)
        self.assertEqual(loan.incident_count, 1)
        incident = loan.incident_ids[0]
        self.assertEqual(incident.incident_type, 'damage')
        self.assertEqual(incident.responsible_user_id, self.user_borrower)

    def test_04_cron_overdue_and_escalation(self):
        """Kiểm tra Cron chuyển trạng thái quá hạn và cảnh báo quản lý chi nhánh."""
        today = fields.Date.today()
        loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today - timedelta(days=6),
            'date_to': today - timedelta(days=4),
            'escalation_days': 3,
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan.action_submit()
        loan.action_approve()
        handover_wiz = self.env['equipment.handover.wizard'].with_context(
            default_loan_id=loan.id
        ).create({'loan_id': loan.id})
        handover_wiz.action_confirm_handover()

        self.env['equipment.loan']._cron_check_loan_deadlines()
        self.assertEqual(loan.state, 'overdue')
        self.assertTrue(loan.overdue_notified)
        self.assertTrue(loan.escalated)

    def test_05_security_access_rights(self):
        """Kiểm tra phân quyền Borrower, Branch Manager và Admin."""
        today = fields.Date.today()
        other_branch = self.env['equipment.branch'].create({
            'name': 'Chi nhánh Khác',
            'code': 'OTHER_BR',
        })
        other_item = self.env['equipment.item'].create({
            'name': 'Laptop Chi Nhánh Khác',
            'serial_number': 'SN-OTHER-001',
            'branch_id': other_branch.id,
            'category_id': self.cat_serial.id,
            'total_qty': 1,
        })

        # 1. Borrower tạo phiếu nháp, sửa được khi còn Nháp, rồi gửi duyệt
        loan_borrower = self.env['equipment.loan'].with_user(self.user_borrower).create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan_borrower.with_user(self.user_borrower).write({'purpose': 'Họp khách hàng'})
        loan_borrower.with_user(self.user_borrower).action_submit()

        # Sau khi gửi duyệt (không còn Nháp), Borrower không được sửa/hủy/xóa phiếu
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).write({'purpose': 'Sửa sau khi gửi'})
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).action_cancel()
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).unlink()

        # Borrower không được duyệt phiếu và không được tạo chi nhánh
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).action_approve()
        with self.assertRaises(AccessError):
            self.env['equipment.branch'].with_user(self.user_borrower).create({
                'name': 'Unauthorized Branch', 'code': 'UNAUTH',
            })

        # 2. Branch Manager duyệt/từ chối được phiếu của chi nhánh mình quản lý
        loan_borrower.with_user(self.user_manager).action_reject()
        self.assertEqual(loan_borrower.state, 'cancelled')

        # Branch Manager không được cấu hình chi nhánh / loại thiết bị và không được sửa thiết bị chi nhánh khác
        with self.assertRaises(AccessError):
            self.env['equipment.category'].with_user(self.user_manager).create({
                'name': 'Unauthorized Cat', 'code': 'UNAUTH_CAT',
            })
        with self.assertRaises(AccessError):
            other_item.with_user(self.user_manager).write({'name': 'Hacked Name'})

        # Branch Manager không được duyệt phiếu thuộc chi nhánh khác
        other_loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': other_branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': other_item.id, 'quantity': 1})],
        })
        other_loan.action_submit()
        with self.assertRaises(AccessError):
            other_loan.with_user(self.user_manager).action_approve()
