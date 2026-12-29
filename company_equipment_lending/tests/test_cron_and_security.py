# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCronAndSecurity(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_borrower = cls.env['res.users'].create({
            'name': 'Sec Borrower',
            'login': 'sec_borrower',
            'email': 'sec_borrower@example.com',
            'groups_id': [(6, 0, [cls.env.ref('company_equipment_lending.group_equipment_user').id])],
        })
        cls.user_manager = cls.env['res.users'].create({
            'name': 'Sec Manager',
            'login': 'sec_manager',
            'email': 'sec_manager@example.com',
            'groups_id': [(6, 0, [cls.env.ref('company_equipment_lending.group_equipment_branch_manager').id])],
        })
        cls.branch = cls.env['equipment.branch'].create({
            'name': 'Chi nhánh Sec',
            'code': 'SEC_BR',
            'manager_ids': [(4, cls.user_manager.id)],
        })
        cls.cat_serial = cls.env['equipment.category'].create({
            'name': 'Laptop Sec',
            'code': 'SEC_LAP',
            'tracking_mode': 'serial',
            'max_loan_days': 14,
        })
        cls.laptop = cls.env['equipment.item'].create({
            'name': 'Laptop Sec 01',
            'serial_number': 'SN-SEC-001',
            'branch_id': cls.branch.id,
            'category_id': cls.cat_serial.id,
            'total_qty': 1,
        })

    def test_01_cron_upcoming_overdue_and_escalation(self):
        """Test Cron nhắc sắp đến hạn 24h, chuyển overdue và cảnh báo theo ir.config_parameter."""
        today = fields.Date.today()

        # 1. Phiếu sắp đến hạn trong 24h
        loan_soon = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today - timedelta(days=2),
            'date_to': today + timedelta(days=1),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan_soon.action_submit()
        loan_soon.action_approve()
        self.env['equipment.handover.wizard'].with_context(
            default_loan_id=loan_soon.id
        ).create({'loan_id': loan_soon.id}).action_confirm_handover()

        self.env['equipment.loan']._cron_check_loan_deadlines()
        self.assertTrue(loan_soon.due_soon_notified)
        self.assertTrue(loan_soon.activity_ids)

        # Trả thiết bị để dùng cho case quá hạn
        self.env['equipment.return.wizard'].with_context(
            default_loan_id=loan_soon.id
        ).create({'loan_id': loan_soon.id}).action_confirm_return()

        # 2. Phiếu quá hạn >= ngưỡng ir.config_parameter
        loan_late = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today - timedelta(days=6),
            'date_to': today - timedelta(days=4),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        loan_late.action_submit()
        loan_late.action_approve()
        self.env['equipment.handover.wizard'].with_context(
            default_loan_id=loan_late.id
        ).create({'loan_id': loan_late.id}).action_confirm_handover()

        self.env['equipment.loan']._cron_check_loan_deadlines()
        self.assertEqual(loan_late.state, 'overdue')
        self.assertTrue(loan_late.overdue_notified)
        self.assertTrue(loan_late.escalated)
        self.assertTrue(loan_late.is_late)
        self.assertTrue(loan_late.last_reminder_datetime)

        # Thiết bị đang quá hạn chưa trả -> vẫn ở Đang mượn, date_status = 'overdue', không thể đặt lịch trước
        self.assertEqual(self.laptop.state, 'borrowed')
        self.assertTrue(self.laptop.has_overdue_loan)
        self.assertEqual(self.laptop.get_available_qty_for_period(today, today + timedelta(days=1)), 0)
        self.assertEqual(self.laptop.date_available_qty, 0)
        self.assertEqual(self.laptop.date_status, 'overdue')
        with self.assertRaises(Exception):
            self.laptop.action_quick_borrow()
        with self.assertRaises(Exception):
            self.laptop.write({'state': 'available'})

        # Kiểm tra Admin / Quản lý bấm gửi nhắc nhở thủ công ngay lập tức
        notif = loan_late.with_user(self.user_manager).action_send_manual_reminder()
        self.assertEqual(notif['tag'], 'display_notification')

        # Giả lập đã qua 13 tiếng -> Cron tự gửi nhắc lại 12h/lần
        old_time = fields.Datetime.now() - timedelta(hours=13)
        loan_late.write({'last_reminder_datetime': old_time})
        self.env['equipment.loan']._cron_check_loan_deadlines()
        self.assertGreater(loan_late.last_reminder_datetime, old_time)

    def test_02_security_access_rights(self):
        """Kiểm tra AccessError đúng ma trận phân quyền Borrower, Branch Manager và Admin."""
        today = fields.Date.today()
        other_branch = self.env['equipment.branch'].create({
            'name': 'Chi nhánh Khác Sec',
            'code': 'SEC_OTHER',
        })
        other_item = self.env['equipment.item'].create({
            'name': 'Laptop Chi Nhánh Khác Sec',
            'serial_number': 'SN-SEC-OTHER',
            'branch_id': other_branch.id,
            'category_id': self.cat_serial.id,
            'total_qty': 1,
        })

        # Borrower tạo phiếu nháp, sửa khi còn Nháp; Manager/Admin không thấy phiếu Nháp của Borrower trước khi gửi duyệt
        loan_borrower = self.env['equipment.loan'].with_user(self.user_borrower).create({
            'borrower_id': self.user_borrower.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        self.assertFalse(
            self.env['equipment.loan'].with_user(self.user_manager).search([('id', '=', loan_borrower.id)])
        )
        self.assertFalse(
            self.env['equipment.loan'].with_user(self.env.ref('base.user_admin')).search([('id', '=', loan_borrower.id)])
        )
        loan_borrower.with_user(self.user_borrower).write({'purpose': 'Họp dự án'})
        loan_borrower.with_user(self.user_borrower).action_submit()

        # Sau khi gửi duyệt, Borrower không được sửa/hủy/xóa/duyệt
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).write({'purpose': 'Sửa sau gửi'})
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).action_cancel()
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).unlink()
        with self.assertRaises(AccessError):
            loan_borrower.with_user(self.user_borrower).action_approve()
        with self.assertRaises(AccessError):
            self.env['equipment.branch'].with_user(self.user_borrower).create({
                'name': 'Unauthorized Branch', 'code': 'UNAUTH_SEC',
            })

        # Branch Manager từ chối được phiếu chi nhánh mình quản lý
        loan_borrower.with_user(self.user_manager).action_reject()
        self.assertEqual(loan_borrower.state, 'cancelled')

        # Branch Manager không được tạo loại thiết bị hay thao tác chi nhánh khác
        with self.assertRaises(AccessError):
            self.env['equipment.category'].with_user(self.user_manager).create({
                'name': 'Unauthorized Cat', 'code': 'UNAUTH_CAT_SEC',
            })
        with self.assertRaises(AccessError):
            other_item.with_user(self.user_manager).write({'name': 'Hacked Name'})

        other_loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_borrower.id,
            'branch_id': other_branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=2),
            'line_ids': [(0, 0, {'item_id': other_item.id, 'quantity': 1})],
        })
        other_loan.action_submit()
        # Branch Manager không thấy phiếu mượn, dòng mượn hay sự cố của chi nhánh khác; không thấy menu Cấu hình
        self.assertFalse(
            self.env['equipment.loan'].with_user(self.user_manager).search([('id', '=', other_loan.id)])
        )
        self.assertFalse(
            self.env['equipment.loan.line'].with_user(self.user_manager).search([('loan_id', '=', other_loan.id)])
        )
        other_incident = self.env['equipment.incident'].create({
            'item_id': other_item.id,
            'loan_id': other_loan.id,
            'responsible_user_id': self.user_borrower.id,
            'incident_type': 'damage',
            'severity': 'high',
            'description': 'Sự cố chi nhánh khác',
        })
        self.assertFalse(
            self.env['equipment.incident'].with_user(self.user_manager).search([('id', '=', other_incident.id)])
        )
        menu_config = self.env.ref('company_equipment_lending.menu_equipment_config')
        self.assertFalse(self.user_manager.has_group('company_equipment_lending.group_equipment_admin'))
        self.assertEqual(menu_config.groups_id, self.env.ref('company_equipment_lending.group_equipment_admin'))
        with self.assertRaises(AccessError):
            other_loan.with_user(self.user_manager).action_approve()

        # 3. Kiểm tra Borrower thấy chính xác lịch bận & tồn ngày xem (context check_date) của người khác
        mgr_loan = self.env['equipment.loan'].create({
            'borrower_id': self.user_manager.id,
            'branch_id': self.branch.id,
            'date_from': today,
            'date_to': today + timedelta(days=3),
            'line_ids': [(0, 0, {'item_id': self.laptop.id, 'quantity': 1})],
        })
        mgr_loan.action_submit()
        mgr_loan.action_approve()

        laptop_as_borrower = self.laptop.with_user(self.user_borrower).with_context(
            check_date=str(today + timedelta(days=1))
        )
        self.assertEqual(laptop_as_borrower.date_available_qty, 0)
        self.assertEqual(laptop_as_borrower.date_status, 'booked')
        self.assertTrue(laptop_as_borrower.upcoming_booking_info)

        laptop_free_day = self.laptop.with_user(self.user_borrower).with_context(
            check_date=str(today + timedelta(days=4))
        )
        self.assertEqual(laptop_free_day.date_available_qty, 1)
        self.assertEqual(laptop_free_day.date_status, 'available')

        # 4. Kiểm tra Borrower xem được lịch đặt trên equipment.booking.calendar (gồm cả phiếu mới gửi duyệt)
        cal_records = self.env['equipment.booking.calendar'].with_user(self.user_borrower).search([
            ('item_id', '=', self.laptop.id),
        ])
        self.assertTrue(cal_records)
        self.assertEqual(cal_records[0].date_from, today)
        self.assertEqual(cal_records[0].date_to, today + timedelta(days=3))
        self.assertIn(self.laptop.name, cal_records[0].display_name)
