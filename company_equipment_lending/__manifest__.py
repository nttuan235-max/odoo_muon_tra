# -*- coding: utf-8 -*-
{
    'name': 'Company Equipment Lending',
    'version': '16.0.1.0.0',
    'category': 'Operations/Inventory',
    'summary': 'Quản lý mượn trả thiết bị nội bộ dùng chung đa chi nhánh',
    'description': """
Company Equipment Lending (Odoo 16 CE)
======================================
Giải pháp quản lý mượn/trả thiết bị nội bộ dùng chung tại nhiều chi nhánh:
- Theo dõi 2 chế độ: Đơn chiếc theo Serial (chặn đặt trùng lịch) và Theo số lượng (tính tồn khả dụng theo khoảng thời gian).
- Quản lý vòng đời thiết bị (Sẵn sàng -> Đang mượn -> Bảo trì -> Thanh lý) và người đang giữ hiện tại.
- Quy trình duyệt phiếu mượn -> Bàn giao (Wizard + ảnh/checklist) -> Nhận trả (Wizard + ảnh/checklist).
- Tự động nhắc trước hạn, chuyển quá hạn (overdue) và cảnh báo (escalate) lên quản lý chi nhánh qua Cron & Chatter.
- Tự động sinh Biên bản sự cố / hỏng hóc (equipment.incident) và khóa thiết bị sang bảo trì khi có hư hỏng/mất mát.
- Xuất Biên bản bàn giao / nhận trả QWeb PDF 2 bên xác nhận.
    """,
    'author': 'Internal IT',
    'license': 'LGPL-3',
    'depends': ['base', 'mail'],
    'data': [
        'security/equipment_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/vietqr_bank_data.xml',
        'data/ir_config_parameter_data.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'report/equipment_loan_report.xml',
        'views/equipment_branch_views.xml',
        'views/equipment_category_views.xml',
        'views/equipment_item_views.xml',
        'views/equipment_kit_views.xml',
        'views/equipment_booking_calendar_views.xml',
        'views/equipment_loan_views.xml',
        'views/equipment_incident_views.xml',
        'views/equipment_handover_wizard_views.xml',
        'views/equipment_return_request_wizard_views.xml',
        'views/equipment_return_wizard_views.xml',
        'views/equipment_export_report_wizard_views.xml',
        'views/equipment_menus.xml',
    ],
    'demo': [
        'data/demo_data.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'company_equipment_lending/static/src/scss/equipment_lending.scss',
            'company_equipment_lending/static/src/js/equipment_date_picker.js',
            'company_equipment_lending/static/src/xml/equipment_date_picker.xml',
            'company_equipment_lending/static/src/js/model_viewer_widget.js',
            'company_equipment_lending/static/src/xml/model_viewer_widget.xml',
            'company_equipment_lending/static/src/js/loan_item_m2o_widget.js',
            'company_equipment_lending/static/src/js/loan_realtime_service.js',
            'company_equipment_lending/static/src/js/equipment_slide_panel.js',
            'company_equipment_lending/static/src/js/equipment_ai_chat.js',
            'company_equipment_lending/static/src/xml/equipment_ai_chat.xml',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
}
