# Company Equipment Lending (Odoo 16 CE)

Module Odoo 16 Community Edition độc lập phục vụ **quản lý mượn/trả thiết bị nội bộ dùng chung đa chi nhánh** (laptop dự phòng, máy chiếu, bộ mic, chuột, dây cáp, v.v.).

---

## 1. Giải quyết 4 vấn đề cốt lõi

| Vấn đề thực tế | Giải pháp kỹ thuật trong module |
|---|---|
| **Đặt trùng thiết bị** | Phân biệt 2 chế độ theo dõi: **Đơn chiếc theo Serial** (chặn giao nhau khoảng `[date_from, date_to]`) và **Theo số lượng** (tính tồn khả dụng trong khoảng thời gian). Hỗ trợ **Calendar View** trực quan. |
| **Không rõ ai đang giữ đồ** | Gắn vòng đời trực tiếp trên thiết bị (`available → borrowed → maintenance → retired`), tự động cập nhật `current_holder_id` và `current_loan_id` ngay khi bàn giao / nhận trả. |
| **Trả trễ không có người nhắc** | Dùng `ir.cron` chạy hàng ngày kết hợp `mail.thread`, `mail.activity.mixin` để nhắc trước hạn, tự chuyển `overdue`, gửi email và cảnh báo (**escalate**) lên Quản lý chi nhánh khi trễ quá ngưỡng. |
| **Hỏng hóc không có biên bản** | Bắt buộc thao tác qua **Wizard Bàn giao** và **Wizard Nhận trả** (checklist tình trạng + ảnh trước/sau), xuất **Biên bản QWeb PDF** 2 bên xác nhận, và tự động sinh **Biên bản sự cố** (`equipment.incident`) đồng thời khóa thiết bị sang trạng thái `maintenance`. |

---

## 2. Kiến trúc dữ liệu (Models)

- **`equipment.branch`**: Chi nhánh / địa điểm đặt thiết bị (`name`, `code`, `address`, `manager_ids`).
- **`equipment.category`**: Loại thiết bị (`tracking_mode`: `serial` / `quantity`, `max_loan_days`).
- **`equipment.item`**: Thiết bị cụ thể (mã tài sản tự sinh `EQ/YYYY/XXXX`, `serial_number`, `branch_id`, `category_id`, `total_qty`, `borrowed_qty`, `available_qty`, `state`, `current_holder_id`, `current_loan_id`).
- **`equipment.loan`** *(kế thừa `mail.thread`, `mail.activity.mixin`)*: Phiếu mượn thiết bị (mã tự sinh `LOAN/YYYY/XXXX`, người mượn, chi nhánh, thời gian dự kiến & thực tế, trạng thái, lịch sử nhắc hạn/cảnh báo).
- **`equipment.loan.line`**: Chi tiết thiết bị mượn (số lượng, tình trạng & ảnh lúc giao/trả, cờ `has_issue`).
- **`equipment.incident`** *(kế thừa `mail.thread`, `mail.activity.mixin`)*: Biên bản sự cố / hỏng hóc / mất mát (mã `INC/YYYY/XXXX`, mức độ, chi phí dự kiến, người chịu trách nhiệm, quy trình xử lý).

### Luồng trạng thái phiếu mượn (`equipment.loan`)

```mermaid
stateDiagram-v2
    [*] --> draft: Tạo phiếu
    draft --> submitted: Gửi duyệt
    submitted --> approved: Quản lý chi nhánh duyệt
    approved --> borrowed: Bàn giao (Wizard)
    borrowed --> overdue: Quá hạn (Cron)
    borrowed --> returned: Nhận trả (Wizard)
    overdue --> returned: Nhận trả (Wizard)
    draft --> cancelled: Hủy
    submitted --> cancelled: Hủy
    approved --> cancelled: Hủy
    cancelled --> draft: Đưa về Nháp
```

---

## 3. Phân quyền (Security)

1. **Nhân viên (Người mượn)** (`group_equipment_user`):
   - Xem danh mục thiết bị, tạo và theo dõi phiếu mượn của chính mình, xem các sự cố liên quan đến mình.
2. **Quản lý kho chi nhánh** (`group_equipment_branch_manager`):
   - Duyệt phiếu, thực hiện Bàn giao / Nhận trả qua Wizard, quản lý thiết bị và xử lý sự cố thuộc chi nhánh mình quản lý.
3. **Quản trị viên thiết bị** (`group_equipment_admin`):
   - Toàn quyền cấu hình chi nhánh, loại thiết bị, thanh lý thiết bị và xem dữ liệu toàn công ty.

---

## 4. Tự động hóa (Cron & Email)

- **Cron job**: `Equipment Lending: Kiểm tra hạn trả & cảnh báo quá hạn` (chạy 1 lần/ngày, gọi `equipment.loan._cron_check_loan_deadlines()`):
  1. **Nhắc trước hạn**: Phiếu `borrowed` còn $\le 1$ ngày → gửi email + tạo Activity cho người mượn.
  2. **Quá hạn (`overdue`)**: Phiếu `borrowed` có `date_to < today` → tự chuyển `overdue` + gửi email cảnh báo + tạo Activity.
  3. **Cảnh báo (`escalated`)**: Phiếu `overdue` trễ $\ge$ `escalation_days` (mặc định 3 ngày) → gửi email + tạo Activity cảnh báo cho toàn bộ `manager_ids` của chi nhánh.

---

## 5. Cấu trúc thư mục

```text
company_equipment_lending/
├── __init__.py
├── __manifest__.py
├── README.md
├── models/
│   ├── equipment_branch.py
│   ├── equipment_category.py
│   ├── equipment_item.py
│   ├── equipment_loan.py
│   └── equipment_incident.py
├── wizard/
│   ├── equipment_handover_wizard.py
│   └── equipment_return_wizard.py
├── security/
│   ├── equipment_security.xml
│   └── ir.model.access.csv
├── data/
│   ├── ir_sequence_data.xml
│   ├── mail_template_data.xml
│   ├── ir_cron_data.xml
│   └── demo_data.xml
├── views/
│   ├── equipment_branch_views.xml
│   ├── equipment_category_views.xml
│   ├── equipment_item_views.xml
│   ├── equipment_loan_views.xml
│   ├── equipment_incident_views.xml
│   ├── equipment_handover_wizard_views.xml
│   ├── equipment_return_wizard_views.xml
│   └── equipment_menus.xml
├── report/
│   └── equipment_loan_report.xml
└── tests/
    └── test_equipment_lending.py
```

---

## 6. Cài đặt & Kiểm thử tự động

1. Copy thư mục `company_equipment_lending` vào đường dẫn `addons_path` của Odoo 16 CE.
2. Cài đặt module và chạy bộ unit test tích hợp:

```bash
odoo-bin -c /path/to/odoo.conf -d <ten_database> -i company_equipment_lending --test-enable --stop-after-init
```

Các test case tự động trong `tests/test_equipment_lending.py` bao gồm:
- `test_01_serial_double_booking_prevented`: Chặn đặt trùng lịch thiết bị Serial.
- `test_02_quantity_availability_over_period`: Kiểm tra tồn khả dụng theo khoảng thời gian cho thiết bị theo số lượng.
- `test_03_handover_return_and_incident_creation`: Quy trình bàn giao → nhận trả hỏng → tự sinh `equipment.incident` và khóa thiết bị sang `maintenance`.
- `test_04_cron_overdue_and_escalation`: Cron chuyển trạng thái `overdue` và cảnh báo lên Quản lý chi nhánh.
