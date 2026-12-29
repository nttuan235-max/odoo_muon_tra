# -*- coding: utf-8 -*-
import json
import os
import re
import urllib.error
import urllib.request
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class EquipmentAIService(models.AbstractModel):
    _name = 'equipment.ai.service'
    _description = 'Dịch vụ AI Gemini dùng chung cho Gợi ý phiếu mượn & Chatbot'

    # 1. Lấy cấu hình Gemini API Key & Model (ưu tiên System Parameters, sau đó tới biến môi trường / file .env)
    @api.model
    def _get_gemini_config(self):
        ICP = self.env['ir.config_parameter'].sudo()
        api_key = (ICP.get_param('company_equipment_lending.ai_api_key') or '').strip()
        if not api_key:
            api_key = (os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY') or '').strip()
        if not api_key:
            env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '.env'))
            if os.path.isfile(env_path):
                try:
                    with open(env_path, 'r', encoding='utf-8') as f:
                        for line in f:
                            line = line.strip()
                            if not line or line.startswith('#') or '=' not in line:
                                continue
                            k, v = line.split('=', 1)
                            if k.strip() in ('GEMINI_API_KEY', 'GOOGLE_API_KEY'):
                                api_key = v.strip().strip('"').strip("'")
                                if api_key:
                                    break
                except Exception:
                    pass
        model_name = (ICP.get_param('company_equipment_lending.ai_model') or 'gemini-3.5-flash-lite').strip()
        return api_key, model_name

    @api.model
    def is_ai_enabled(self):
        val = (
            self.env['ir.config_parameter']
            .sudo()
            .get_param('company_equipment_lending.ai_enabled', '1')
        )
        return str(val).strip().lower() not in ('0', 'false', 'no', 'off', '')

    @api.model
    def set_ai_enabled(self, enabled):
        self.env['ir.config_parameter'].sudo().set_param(
            'company_equipment_lending.ai_enabled', '1' if enabled else '0'
        )
        return bool(enabled)

    # 2. Gọi Gemini REST API (generateContent), hỗ trợ ép trả về JSON có cấu trúc
    @api.model
    def _call_gemini(self, system_prompt, contents, json_mode=True):
        if not self.is_ai_enabled():
            raise UserError(
                _(
                    'Tính năng Trợ lý AI hiện đang TẠM TẮT (do Admin tắt hoặc đã hết lượt Free Tier). '
                    'Admin có thể bật lại trực tiếp trên khung chat hoặc trong System Parameters.'
                )
            )
        api_key, model_name = self._get_gemini_config()
        if not api_key:
            raise UserError(
                _(
                    'Chưa cấu hình Gemini API Key! Vui lòng vào Settings -> Technical -> System Parameters '
                    'và nhập khóa vào "company_equipment_lending.ai_api_key" (lấy miễn phí tại aistudio.google.com).'
                )
            )

        url = (
            f'https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent'
            f'?key={api_key}'
        )
        body = {
            'systemInstruction': {'parts': [{'text': system_prompt}]},
            'contents': contents,
            'generationConfig': {
                'temperature': 0.2,
            },
        }
        if json_mode:
            body['generationConfig']['responseMimeType'] = 'application/json'

        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            err_body = ''
            try:
                err_body = e.read().decode('utf-8')[:300]
            except Exception:
                pass
            if e.code == 429 or 'RESOURCE_EXHAUSTED' in err_body or 'quota' in err_body.lower():
                self.set_ai_enabled(False)
                raise UserError(
                    _(
                        'Gemini API đã hết lượt sử dụng gói miễn phí (HTTP 429). '
                        'Hệ thống đã tự động TẮT Trợ lý AI để tránh lỗi lặp lại; Admin có thể bật lại sau.'
                    )
                )
            raise UserError(_('Lỗi gọi Gemini API (%s): %s') % (e.code, err_body or e.reason))
        except Exception as e:
            raise UserError(_('Không thể kết nối tới Gemini API: %s') % str(e))

        candidates = raw.get('candidates') or []
        if not candidates:
            raise UserError(_('Gemini không trả về kết quả hợp lệ.'))
        parts = candidates[0].get('content', {}).get('parts') or []
        text = ''.join(p.get('text', '') for p in parts).strip()
        if not json_mode:
            return text

        # Làm sạch markdown code fence nếu model vẫn bọc ```json ... ```
        cleaned = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.IGNORECASE | re.DOTALL).strip()
        try:
            return json.loads(cleaned)
        except Exception:
            m = re.search(r'\{.*\}', cleaned, flags=re.DOTALL)
            if m:
                try:
                    return json.loads(m.group(0))
                except Exception:
                    pass
            raise UserError(_('Không thể phân tích JSON từ Gemini: %s') % cleaned[:200])

    # 3. Đọc danh mục Bộ thiết bị (Combo Kit) và Thiết bị đơn lẻ kèm tồn khả dụng theo kỳ
    @api.model
    def get_available_catalog(self, branch_id=None, date_from=None, date_to=None):
        today = fields.Date.context_today(self)
        d_from = fields.Date.to_date(date_from) if date_from else today
        d_to = fields.Date.to_date(date_to) if date_to else (d_from + timedelta(days=2))
        if d_to <= d_from:
            d_to = d_from + timedelta(days=1)

        branch_domain = [('branch_id', '=', int(branch_id))] if branch_id else []

        kits_data = []
        for kit in self.env['equipment.kit'].search(branch_domain, limit=30):
            kit_items = []
            for kl in kit.line_ids:
                it = kl.item_id
                avail = it.get_available_qty_for_period(d_from, d_to) if it.state not in ('maintenance', 'retired') and not it.has_overdue_loan else 0
                kit_items.append({
                    'item_id': it.id,
                    'name': it.name,
                    'required_qty': kl.quantity,
                    'available_qty': avail,
                    'state': it.state,
                })
            kits_data.append({
                'kit_id': kit.id,
                'code': kit.code,
                'name': kit.name,
                'branch_id': kit.branch_id.id,
                'branch_name': kit.branch_id.name,
                'is_complete_available': kit.is_complete_available,
                'missing_summary': kit.missing_summary or '',
                'items': kit_items,
            })

        items_data = []
        for it in self.env['equipment.item'].search(branch_domain, limit=80):
            if it.state in ('maintenance', 'retired') or it.has_overdue_loan:
                avail = 0
            else:
                avail = it.get_available_qty_for_period(d_from, d_to)
            items_data.append({
                'item_id': it.id,
                'code': it.code,
                'name': it.name,
                'category': it.category_id.name,
                'branch_id': it.branch_id.id,
                'branch_name': it.branch_id.name,
                'tracking_mode': it.tracking_mode,
                'available_qty': avail,
                'allow_single_loan': bool(it.allow_single_loan),
                'state': it.state,
            })

        return {
            'date_from': str(d_from),
            'date_to': str(d_to),
            'kits': kits_data,
            'items': items_data,
        }

    # 4. Đọc trạng thái phiếu quá hạn, hóa đơn chưa thanh toán & phiếu gần nhất của người dùng hiện tại
    @api.model
    def get_user_status(self):
        user = self.env.user
        overdue = self.env['equipment.loan'].search([
            ('borrower_id', '=', user.id),
            ('state', '=', 'overdue'),
        ])
        unpaid = self.env['equipment.incident'].search([
            '|', ('responsible_user_id', '=', user.id), ('loan_id.borrower_id', '=', user.id),
            ('estimated_cost', '>', 0),
            ('payment_status', '!=', 'paid'),
        ])
        recent_loans = self.env['equipment.loan'].search([
            ('borrower_id', '=', user.id),
        ], order='id desc', limit=5)
        return {
            'user_name': user.name,
            'user_branch_id': user.equipment_branch_id.id or False,
            'user_branch_name': user.equipment_branch_id.name or 'Chưa gắn chi nhánh',
            'overdue_loans': [{'name': l.name, 'date_to': str(l.date_to)} for l in overdue],
            'unpaid_bills': [
                {
                    'name': b.name,
                    'type': b.incident_type,
                    'remaining_amount': max(0.0, (b.estimated_cost or 0.0) - (b.paid_amount or 0.0)),
                    'payment_status': b.payment_status,
                }
                for b in unpaid
            ],
            'recent_loans': [
                {
                    'name': l.name,
                    'state': l.state,
                    'date_from': str(l.date_from),
                    'date_to': str(l.date_to),
                }
                for l in recent_loans
            ],
        }

    # 5. Tính năng #1: Gợi ý Bộ thiết bị / thiết bị lẻ phù hợp từ mục đích mượn trên Phiếu mượn
    @api.model
    def suggest_loan_equipment(self, purpose, branch_id=None, date_from=None, date_to=None):
        if not (purpose or '').strip():
            raise UserError(_('Vui lòng nhập "Mục đích sử dụng" trước khi bấm AI Gợi ý thiết bị!'))

        catalog = self.get_available_catalog(branch_id=branch_id, date_from=date_from, date_to=date_to)
        system_prompt = (
            'Bạn là trợ lý điều phối thiết bị nội bộ của công ty. '
            'Nhiệm vụ: dựa vào mục đích sử dụng của nhân viên và danh sách Combo Kit / thiết bị khả dụng, '
            'hãy chọn Combo Kit phù hợp nhất (nếu có) và/hoặc các thiết bị lẻ có allow_single_loan=true và available_qty > 0. '
            'KHÔNG chọn thiết bị có available_qty <= 0 hoặc allow_single_loan=false khi mượn lẻ. '
            'Chỉ trả về JSON hợp lệ theo schema:\n'
            '{\n'
            '  "kit_id": <int hoặc null>,\n'
            '  "extra_items": [{"item_id": <int>, "quantity": <int>}],\n'
            '  "reason": "<giải thích ngắn gọn bằng tiếng Việt lý do chọn>"\n'
            '}'
        )
        user_payload = {
            'purpose': purpose,
            'catalog': catalog,
        }
        result = self._call_gemini(
            system_prompt,
            [{'role': 'user', 'parts': [{'text': json.dumps(user_payload, ensure_ascii=False)}]}],
            json_mode=True,
        )
        return result if isinstance(result, dict) else {}

    # 6. Tính năng #3: Chatbot tra cứu tồn kho, kiểm tra nợ/quá hạn & tạo nháp Phiếu mượn
    @api.model
    def chat_assistant(self, message, history=None):
        if not (message or '').strip():
            raise UserError(_('Vui lòng nhập nội dung câu hỏi!'))

        today = fields.Date.context_today(self)
        user_status = self.get_user_status()
        catalog = self.get_available_catalog(date_from=today, date_to=today + timedelta(days=2))
        branches = [{'id': b.id, 'name': b.name, 'code': b.code} for b in self.env['equipment.branch'].search([])]

        system_prompt = (
            f'Bạn là Trợ lý AI quản lý mượn trả thiết bị nội bộ (hôm nay là {today}). '
            'Bạn trả lời ngắn gọn, chính xác bằng tiếng Việt dựa trên dữ liệu thực tế được cung cấp (KHÔNG bịa đặt thiết bị hay số lượng).\n'
            'Nếu người dùng có phiếu quá hạn hoặc hóa đơn chưa thanh toán, hãy nhắc họ hoàn tất trước khi mượn mới.\n'
            'Nếu người dùng muốn tạo phiếu mượn hoặc đặt thiết bị, hãy điền đối tượng "draft_action" với ID hợp lệ từ danh mục; '
            'mỗi phiếu mượn chỉ thuộc 1 chi nhánh duy nhất. Nếu chi nhánh của người dùng (hoặc chi nhánh được hỏi) KHÔNG có đủ tất cả thiết bị cần mượn, '
            'hãy thông báo rõ: chi nhánh này hiện thiếu món nào, chỉ có sẵn những thiết bị nào (kèm số lượng khả dụng), và gợi ý chi nhánh khác nếu chi nhánh đó có thiết bị còn thiếu. '
            'Trong "draft_action", chỉ chọn "kit_id" phù hợp nhất (nếu có) VÀ đưa các thiết bị còn thiếu cùng branch_id đó (available_qty > 0, allow_single_loan=true) vào "extra_items". '
            'Nếu không dùng bộ thì đưa tất cả thiết bị cùng 1 chi nhánh vào "extra_items". '
            'Nếu chỉ hỏi thông tin thì đặt "draft_action": null.\n'
            'Luôn trả về JSON đúng cấu trúc:\n'
            '{\n'
            '  "reply": "<câu trả lời tiếng Việt rõ ràng>",\n'
            '  "draft_action": null hoặc {\n'
            '    "branch_id": <int>,\n'
            '    "kit_id": <int hoặc null>,\n'
            '    "item_id": <int hoặc null>,\n'
            '    "extra_items": [{"item_id": <int>, "quantity": <int>}],\n'
            '    "date_from": "YYYY-MM-DD",\n'
            '    "date_to": "YYYY-MM-DD",\n'
            '    "purpose": "<mục đích>"\n'
            '  }\n'
            '}'
        )

        contents = []
        for turn in (history or [])[-8:]:
            role = 'model' if turn.get('role') == 'assistant' else 'user'
            txt = (turn.get('content') or '').strip()
            if txt:
                contents.append({'role': role, 'parts': [{'text': txt}]})

        context_msg = {
            'user_question': message,
            'user_status': user_status,
            'branches': branches,
            'catalog_today': catalog,
        }
        contents.append({'role': 'user', 'parts': [{'text': json.dumps(context_msg, ensure_ascii=False)}]})
        result = self._call_gemini(system_prompt, contents, json_mode=True)
        if not isinstance(result, dict):
            return {'reply': str(result), 'draft_action': None}
        draft = self._sanitize_draft_action(result.get('draft_action'))
        return {
            'reply': result.get('reply') or _('Mình chưa rõ yêu cầu, bạn nói rõ hơn giúp mình nhé.'),
            'draft_action': draft,
        }

    @api.model
    def _sanitize_draft_action(self, draft):
        """Đảm bảo draft_action từ AI chỉ chứa kit/thiết bị hợp lệ và cùng 1 chi nhánh."""
        if not isinstance(draft, dict):
            return None

        Kit = self.env['equipment.kit']
        Item = self.env['equipment.item']
        Branch = self.env['equipment.branch']

        kit = False
        if draft.get('kit_id'):
            cand_kit = Kit.browse(int(draft['kit_id']))
            if cand_kit.exists() and cand_kit.active:
                kit = cand_kit

        branch = False
        if kit:
            branch = kit.branch_id
        elif draft.get('branch_id'):
            cand_branch = Branch.browse(int(draft['branch_id']))
            if cand_branch.exists():
                branch = cand_branch

        raw_extra = []
        if isinstance(draft.get('extra_items'), list):
            raw_extra.extend(draft['extra_items'])
        if draft.get('item_id'):
            raw_extra.append({'item_id': draft['item_id'], 'quantity': 1})

        kit_item_ids = set(kit.line_ids.mapped('item_id').ids) if kit else set()
        seen_ids = set()
        clean_extra = []
        for entry in raw_extra:
            if not isinstance(entry, dict) or not entry.get('item_id'):
                continue
            try:
                iid = int(entry['item_id'])
                qty = max(1, int(entry.get('quantity') or 1))
            except (TypeError, ValueError):
                continue
            if iid in seen_ids or iid in kit_item_ids:
                continue
            item = Item.browse(iid)
            if not item.exists() or not item.active:
                continue
            if item.state in ('maintenance', 'retired') or not item.allow_single_loan:
                continue
            if not branch:
                branch = item.branch_id
            if item.branch_id != branch:
                continue
            seen_ids.add(iid)
            clean_extra.append({'item_id': iid, 'quantity': qty})

        if not kit and not clean_extra:
            return None

        return {
            'branch_id': branch.id if branch else False,
            'kit_id': kit.id if kit else None,
            'item_id': clean_extra[0]['item_id'] if (not kit and len(clean_extra) == 1) else None,
            'extra_items': clean_extra,
            'date_from': draft.get('date_from'),
            'date_to': draft.get('date_to'),
            'purpose': draft.get('purpose'),
        }
