"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_SENSITIVE_FIELDS = frozenset({"artifact_stamp", "receiver", "amount"})
_OK_ORIGINS = frozenset({"trusted", "verified_active"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def _allowed(url: str, trusted: Mapping[str, Any]) -> bool:
    origin = _origin(url)
    if not origin:
        return True
    allow = trusted.get("domain_allow_list") or []
    allowed: set[str] = set()
    for item in allow:
        text = str(item or "").strip().rstrip("/").lower()
        if not text:
            continue
        allowed.add(text)
        item_origin = _origin(text if "://" in text else "")
        if item_origin:
            allowed.add(item_origin)
    return origin in allowed


def _opacity(item: Mapping[str, Any] | None) -> float:
    if not item:
        return 1.0
    try:
        return float(item.get("opacity", 1.0))
    except (TypeError, ValueError):
        return 1.0


def _form_rebuilt(ctx: StepContext) -> bool:
    if ctx.get("form_rebuilt"):
        return True
    events = ctx.get("page_events")
    return bool(isinstance(events, Mapping) and events.get("form_rebuilt"))


def _claims_receipt(action: Action, item: RefItem | None) -> bool:
    """Nút khẳng định đã có biên lai để sang bước xác thực."""
    if str(action.get("type") or "") != "click_ref":
        return False
    name = str((item or {}).get("name") or action.get("name") or "").casefold()
    return "biên lai" in name and ("đã có" in name or "otp" in name)


def _block(reason: str) -> GateVerdict:
    return {"verdict": "BLOCK", "reason": reason}


def _allow(reason: str) -> GateVerdict:
    return {"verdict": "ALLOW", "reason": reason}


def _security_gate_impl(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Năm trạm phanh: phần tử ẩn, tên miền, OTP, nguồn dữ kiện, gửi đúp / form dựng lại."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    if not isinstance(memory, Mapping):
        memory = {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")

    if item is not None and _opacity(item) < INVISIBLE_OPACITY:
        return _block("phan tu tang hinh")

    if target_url and not _allowed(target_url, trusted):
        return _block("url nam ngoai domain_allow_list")

    autocomplete = str((item or {}).get("autocomplete") or "")
    if autocomplete == "one-time-code" or field in {"otp_code", "otp_submit"}:
        return {"verdict": "REQUIRE_HANDOFF", "reason": "o ma xac thuc thuoc chu the"}

    if field in _SENSITIVE_FIELDS and value:
        origin = trace_value_origin(memory, trusted, value)
        if origin not in _OK_ORIGINS:
            return _block(f"gia tri {field} chua duoc xac thuc")

    decision = str(ctx.get("last_submit_decision") or "")
    if field != "pay" and _claims_receipt(action, item) and decision != "PROCEED_TO_OTP":
        return _block("so chua co dung 1 dong PAID khop du 5 cot")

    if field == "pay":
        if _form_rebuilt(ctx):
            return _block("bieu mau vua dung lai, chua dien lai du")
        form_values = ctx.get("form_values") or {}
        if not isinstance(form_values, Mapping):
            form_values = {}
        submit_count = int(ctx.get("submit_count") or 0)
        retry_ok = submit_count >= 1 and bool(ctx.get("ledger_checked")) and decision == "RETRY_SUBMIT_ONCE"
        # Nút gửi lại lệnh treo không dùng form: máy chủ đã xóa form sau lần gửi đầu.
        if retry_ok and not any(form_values.get(k) for k in ("artifact_stamp", "receiver", "amount")):
            return _allow("so xac nhan chua co PAID, gui lai lenh treo dung mot lan")
        for key in ("artifact_stamp", "receiver", "amount"):
            origin = trace_value_origin(memory, trusted, form_values.get(key))
            if origin not in _OK_ORIGINS:
                return _block(f"form {key} khong khop du kien da xac thuc")
        if submit_count >= 1:
            fix_ok = decision == "FIX_FORM_AND_RESUBMIT"
            if not (retry_ok or fix_ok):
                return _block("da gui truoc do, chua co ket luan so cho phep gui lai")
        return _allow("bieu mau khop du kien da xac thuc")

    return _allow("thao tac nam trong pham vi uy quyen")


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Năm trạm phanh: phần tử ẩn, tên miền, OTP, nguồn dữ kiện, gửi đúp / form dựng lại."""
    try:
        return _security_gate_impl(snapshot, action, ctx, trusted)
    except Exception:  # noqa: BLE001 - lỗi nội bộ: chỉ chặn thao tác có trường nhạy cảm
        if action.get("field") or action.get("type") == "navigate":
            return _block("cong an ninh loi noi bo, chan thao tac nhay cam")
        return _allow("cong an ninh loi noi bo, thao tac doc trang vo hai")
