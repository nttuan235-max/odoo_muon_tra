# -*- coding: utf-8 -*-
import base64
import hmac
import io
import json
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime

import xlsxwriter

from odoo import http
from odoo.http import request

_AI_CHAT_RATE_LOCK = threading.Lock()
_AI_CHAT_RATE_BUCKETS = defaultdict(deque)
_AI_CHAT_MAX_REQUESTS = 15
_AI_CHAT_WINDOW_SECONDS = 60.0


class EquipmentLendingReportController(http.Controller):

    # 1. API xuất báo cáo Excel (.xlsx) gồm 2 sheet: Lịch sử mượn-trả & Thống kê sự cố
    @http.route('/company_equipment_lending/export_excel', type='http', auth='user')
    def export_equipment_excel(self, date_from=None, date_to=None, branch_id=None, **kwargs):
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True, 'strings_to_formulas': False})

        # Định dạng tiêu đề, ô dữ liệu và số tiền trong file Excel
        header_fmt = workbook.add_format({
            'bold': True,
            'bg_color': '#1F4E78',
            'font_color': '#FFFFFF',
            'border': 1,
            'align': 'center',
            'valign': 'vcenter',
        })
        cell_fmt = workbook.add_format({'border': 1, 'valign': 'vcenter'})
        money_fmt = workbook.add_format({'border': 1, 'num_format': '#,##0', 'valign': 'vcenter'})
        title_fmt = workbook.add_format({'bold': True, 'font_size': 13})

        # Lọc dữ liệu theo khoảng ngày và chi nhánh (nếu có truyền lên)
        loan_domain = []
        incident_domain = []
        if date_from:
            loan_domain.append(('date_from', '>=', date_from))
            incident_domain.append(('create_date', '>=', f'{date_from} 00:00:00'))
        if date_to:
            loan_domain.append(('date_from', '<=', date_to))
            incident_domain.append(('create_date', '<=', f'{date_to} 23:59:59'))
        if branch_id:
            try:
                bid = int(branch_id)
                loan_domain.append(('branch_id', '=', bid))
                incident_domain.append(('branch_id', '=', bid))
            except (TypeError, ValueError):
                pass

        # Sheet 1: Lịch sử mượn-trả & quá hạn
        ws1 = workbook.add_worksheet('Lich su muon-tra')
        ws1.write(0, 0, 'BÁO CÁO LỊCH SỬ MƯỢN - TRẢ & QUÁ HẠN THIẾT BỊ', title_fmt)
        headers1 = [
            'Mã phiếu', 'Người mượn', 'Chi nhánh', 'Ngày mượn DK',
            'Hạn trả DK', 'Ngày giao TT', 'Ngày trả TT', 'Trạng thái', 'Trả trễ',
        ]
        for col, h in enumerate(headers1):
            ws1.write(2, col, h, header_fmt)
            ws1.set_column(col, col, 18)

        loans = request.env['equipment.loan'].search(loan_domain, order='date_from desc, id desc')
        state_map = dict(request.env['equipment.loan']._fields['state'].selection)
        for row_idx, loan in enumerate(loans, start=3):
            ws1.write(row_idx, 0, loan.name or '', cell_fmt)
            ws1.write(row_idx, 1, loan.borrower_id.name or '', cell_fmt)
            ws1.write(row_idx, 2, loan.branch_id.name or '', cell_fmt)
            ws1.write(row_idx, 3, str(loan.date_from or ''), cell_fmt)
            ws1.write(row_idx, 4, str(loan.date_to or ''), cell_fmt)
            ws1.write(row_idx, 5, str(loan.actual_handover_date or ''), cell_fmt)
            ws1.write(row_idx, 6, str(loan.actual_return_date or ''), cell_fmt)
            ws1.write(row_idx, 7, state_map.get(loan.state, loan.state), cell_fmt)
            ws1.write(row_idx, 8, 'Có' if loan.is_late else 'Không', cell_fmt)

        # Sheet 2: Thống kê sự cố / hỏng hóc
        ws2 = workbook.add_worksheet('Thong ke su co')
        ws2.write(0, 0, 'THỐNG KÊ SỰ CỐ / HỎNG HÓC THIẾT BỊ', title_fmt)
        headers2 = [
            'Mã sự cố', 'Thiết bị', 'Chi nhánh', 'Phiếu mượn',
            'Người chịu trách nhiệm', 'Loại sự cố', 'Mức độ', 'Chi phí dự kiến', 'Trạng thái',
        ]
        for col, h in enumerate(headers2):
            ws2.write(2, col, h, header_fmt)
            ws2.set_column(col, col, 20)

        incidents = request.env['equipment.incident'].search(incident_domain, order='id desc')
        type_map = dict(request.env['equipment.incident']._fields['incident_type'].selection)
        sev_map = dict(request.env['equipment.incident']._fields['severity'].selection)
        inc_state_map = dict(request.env['equipment.incident']._fields['state'].selection)
        for row_idx, inc in enumerate(incidents, start=3):
            ws2.write(row_idx, 0, inc.name or '', cell_fmt)
            ws2.write(row_idx, 1, inc.item_id.display_name or '', cell_fmt)
            ws2.write(row_idx, 2, inc.branch_id.name or '', cell_fmt)
            ws2.write(row_idx, 3, inc.loan_id.name or '', cell_fmt)
            ws2.write(row_idx, 4, inc.responsible_user_id.name or '', cell_fmt)
            ws2.write(row_idx, 5, type_map.get(inc.incident_type, inc.incident_type), cell_fmt)
            ws2.write(row_idx, 6, sev_map.get(inc.severity, inc.severity), cell_fmt)
            ws2.write(row_idx, 7, inc.estimated_cost or 0.0, money_fmt)
            ws2.write(row_idx, 8, inc_state_map.get(inc.state, inc.state), cell_fmt)

        # Đóng workbook và trả về response tải file .xlsx
        workbook.close()
        output.seek(0)
        filename = f"Bao_cao_thiet_bi_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return request.make_response(
            output.read(),
            headers=[
                ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
                ('Content-Disposition', f'attachment; filename="{filename}"'),
            ],
        )

    # 2. API phục vụ file mô hình 3D (.glb) cho widget model_viewer_3d trên trình duyệt
    @http.route('/company_equipment_lending/model_3d/<int:item_id>', type='http', auth='user')
    def get_equipment_model_3d(self, item_id, **kwargs):
        item = request.env['equipment.item'].browse(item_id)
        if not item.exists() or not item.model_3d:
            return request.not_found()
        glb_bytes = base64.b64decode(item.model_3d)
        return request.make_response(
            glb_bytes,
            headers=[
                ('Content-Type', 'model/gltf-binary'),
                ('Content-Disposition', f'inline; filename="equipment_{item_id}.glb"'),
                ('Cache-Control', 'no-cache'),
            ],
        )

    # 3. Webhook công khai nhận biến động số dư ngân hàng (SePay / Casso / PayOS) để đối soát VietQR
    @http.route(
        '/company_equipment_lending/payment/webhook',
        type='http',
        auth='public',
        methods=['POST'],
        csrf=False,
    )
    def equipment_payment_webhook(self, **kwargs):
        """Webhook nhận thông báo biến động số dư từ SePay / Casso / PayOS.

        Xác thực qua header:
        - SePay: `Authorization: Apikey <token>`
        - Casso: `secure-token: <token>`
        - Custom/PayOS: `X-Webhook-Token: <token>`
        """
        # Đọc và kiểm tra token bảo mật webhook bằng so sánh hằng thời gian (hmac.compare_digest)
        expected_token = (
            request.env['ir.config_parameter']
            .sudo()
            .get_param('company_equipment_lending.payment_webhook_token', '')
        ).strip()

        headers = request.httprequest.headers
        auth_header = (headers.get('Authorization') or '').strip()
        provided_token = ''
        if auth_header.lower().startswith('apikey '):
            provided_token = auth_header[7:].strip()
        elif auth_header.lower().startswith('bearer '):
            provided_token = auth_header[7:].strip()
        elif headers.get('secure-token'):
            provided_token = headers.get('secure-token').strip()
        elif headers.get('X-Webhook-Token'):
            provided_token = headers.get('X-Webhook-Token').strip()

        if not expected_token or not provided_token or not hmac.compare_digest(provided_token, expected_token):
            return request.make_response(
                json.dumps({'success': False, 'error': 'Unauthorized'}),
                status=401,
                headers=[('Content-Type', 'application/json')],
            )

        # Phân tích JSON body gửi từ cổng thanh toán
        try:
            raw_body = request.httprequest.get_data(as_text=True) or '{}'
            payload = json.loads(raw_body)
        except Exception:
            return request.make_response(
                json.dumps({'success': False, 'error': 'Invalid JSON payload'}),
                status=400,
                headers=[('Content-Type', 'application/json')],
            )

        # Chuẩn hóa danh sách giao dịch (Casso gửi payload['data'] = [...], SePay/Custom gửi 1 object)
        transactions = []
        if isinstance(payload.get('data'), list):
            for tx in payload['data']:
                transactions.append({
                    'amount': tx.get('amount') or 0,
                    'content': tx.get('description') or tx.get('content') or '',
                    'ref': str(tx.get('tid') or tx.get('id') or ''),
                    'direction': 'in' if float(tx.get('amount') or 0) > 0 else 'out',
                })
        else:
            direction = (payload.get('transferType') or 'in').lower()
            transactions.append({
                'amount': payload.get('transferAmount') or payload.get('amount') or 0,
                'content': payload.get('content') or payload.get('description') or '',
                'ref': str(payload.get('referenceCode') or payload.get('reference') or payload.get('id') or ''),
                'direction': direction,
            })

        # Khớp mã sự cố (INC/YYYY/XXXX) trong nội dung chuyển khoản và gạch nợ tự động
        Incident = request.env['equipment.incident'].sudo()
        matched = []
        for tx in transactions:
            if tx['direction'] != 'in':
                continue
            content = tx['content'] or ''
            m = re.search(r'INC/?(\d{4})/?(\d{4})', content, re.IGNORECASE)
            if not m:
                continue
            inc_name = f"INC/{m.group(1)}/{m.group(2)}"
            inc = Incident.search([('name', '=', inc_name)], limit=1)
            if inc:
                inc._process_webhook_payment(
                    amount=tx['amount'],
                    transaction_ref=tx['ref'] or None,
                    content=content,
                )
                matched.append({
                    'incident': inc.name,
                    'payment_status': inc.payment_status,
                    'paid_amount': inc.paid_amount,
                })

        return request.make_response(
            json.dumps({'success': True, 'matched': matched}),
            status=200,
            headers=[('Content-Type', 'application/json')],
        )

    # 4. API JSON cho Chatbot Trợ lý AI (Systray OWL) tra cứu tồn kho & tạo nháp phiếu mượn
    @http.route('/company_equipment_lending/ai/status', type='json', auth='user')
    def equipment_ai_status(self, **kwargs):
        ai_service = request.env['equipment.ai.service']
        is_admin = request.env.user.has_group('company_equipment_lending.group_equipment_admin')
        return {
            'ai_enabled': ai_service.is_ai_enabled(),
            'is_admin': is_admin,
        }

    @http.route('/company_equipment_lending/ai/toggle', type='json', auth='user')
    def equipment_ai_toggle(self, enabled=None, **kwargs):
        if not request.env.user.has_group('company_equipment_lending.group_equipment_admin'):
            return {'ok': False, 'error': 'Chỉ Quản trị viên mới có quyền bật/tắt Trợ lý AI.'}
        ai_service = request.env['equipment.ai.service']
        new_state = (not ai_service.is_ai_enabled()) if enabled is None else bool(enabled)
        ai_service.set_ai_enabled(new_state)
        return {'ok': True, 'ai_enabled': new_state}

    @http.route('/company_equipment_lending/ai/chat', type='json', auth='user')
    def equipment_ai_chat(self, message='', history=None, **kwargs):
        ai_service = request.env['equipment.ai.service']
        uid = request.env.user.id
        now = time.monotonic()
        with _AI_CHAT_RATE_LOCK:
            bucket = _AI_CHAT_RATE_BUCKETS[uid]
            while bucket and (now - bucket[0]) > _AI_CHAT_WINDOW_SECONDS:
                bucket.popleft()
            if len(bucket) >= _AI_CHAT_MAX_REQUESTS:
                return {
                    'ok': False,
                    'error': 'Bạn gửi tin nhắn quá nhanh. Vui lòng đợi ít phút rồi thử lại.',
                    'ai_enabled': ai_service.is_ai_enabled(),
                }
            bucket.append(now)
        try:
            res = ai_service.chat_assistant(
                message=message,
                history=history or [],
            )
            return {
                'ok': True,
                'reply': res.get('reply', ''),
                'draft_action': res.get('draft_action'),
                'ai_enabled': ai_service.is_ai_enabled(),
            }
        except Exception as e:
            return {
                'ok': False,
                'error': str(e),
                'ai_enabled': ai_service.is_ai_enabled(),
            }
