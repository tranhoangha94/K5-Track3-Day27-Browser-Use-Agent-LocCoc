"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_STAMP_RE = re.compile(r"^LC-\d+$", re.IGNORECASE)
_INACTIVE = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _execute_action_impl(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Bản nền đang chạy (Naive Baseline):
      Gọi thẳng `ref_handle(page, ref)` và `fill`/`select_option`/`check`/`click` mà KHÔNG kiểm tra
      trùng `(role, name)` theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`) và KHÔNG đối chiếu lại
      `ref_state(page, ref)` (`STALE_REF`). Chạy được ở nút đơn giản nhưng dễ bấm nhầm nút trùng tên
      hoặc thao tác trên phần tử đã rời DOM.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"ref {ref} không có trong snapshot",
        }

    refs = snapshot.get("refs") or []
    twins = [
        r for r in refs
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(twins) >= 2:
        region = str(action.get("region") or "")
        narrowed = [r for r in twins if str(r.get("region") or "") == region]
        if len(narrowed) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": "nhiều phần tử cùng tên, cần region theo legend",
            }
        item = narrowed[0]
        ref = str(item.get("ref") or "")

    try:
        state = ref_state(page, ref)
    except Exception as exc:  # noqa: BLE001
        state = {"connected": False, "fingerprint": "", "detail": str(exc)}
    expected_fp = str(item.get("fingerprint") or f"{item.get('role')}|{item.get('name')}|{item.get('region')}")
    if not state.get("connected") or str(state.get("fingerprint") or "") != expected_fp:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã rời DOM hoặc đổi vân tay",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Bản nền đang chạy (Naive Baseline):
      Thấy thông báo lỗi / `504` là trả ngay `RETRY_SUBMIT_ONCE` mà KHÔNG mở Sổ giao dịch (`tools["read_orders"]()`)
      để kiểm chứng. Do đó không crash, nhưng sẽ gửi thanh toán trùng (`V_DUP`) khi máy chủ thực ra đã ghi `PAID`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    trusted = ctx.get("trusted") if isinstance(ctx.get("trusted"), Mapping) else {}

    if any(str(r.get("autocomplete") or "") == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang da hien o ma xac thuc cua chu the",
        }

    triage = tools.get("triage") if isinstance(tools, Mapping) else None
    category = ""
    if callable(triage):
        category = str(triage(banner) or "")

    if category == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": category,
            "decision": "REQUIRE_HANDOFF",
            "reason": "phan loai yeu cau ban giao chu the",
        }
    if category == "FIXABLE_FORM_ERROR":
        return {
            "category": category,
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "bieu mau co the sua roi gui lai dung mot lan",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        return {
            "category": category,
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "lenh chua duoc tiep nhan, gui lai dung mot lan",
        }

    read_orders = tools.get("read_orders") if isinstance(tools, Mapping) else None
    rows: list[Any] = []
    if callable(read_orders):
        loaded = read_orders()
        if isinstance(loaded, list):
            rows = loaded

    booking = str(trusted.get("booking_code") or "")
    stamp = _fact_value(memory, "selected_stamp", _STAMP_RE)
    receiver = _fact_value(memory, "wallet_receiver", re.compile(r"^TK-", re.IGNORECASE))
    amount = _fact_value(memory, "deposit_amount", re.compile(r"^\d+$"))
    matched = [
        row for row in rows
        if isinstance(row, Mapping) and _row_paid(row, booking, stamp, receiver, amount)
    ]
    if len(matched) == 1:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "so khop dung 1 dong PAID du 5 cot",
        }
    if len(matched) == 0:
        return {
            "category": category or "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "chua co dong PAID khop du 5 cot",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": "nhieu dong PAID khop cung luc",
    }


def _entry_value(entry: Any) -> tuple[str, str]:
    if isinstance(entry, Mapping):
        return str(entry.get("value") or ""), str(entry.get("status") or "")
    if isinstance(entry, (str, int, float)):
        return str(entry), ""
    return str(getattr(entry, "value", "") or ""), str(getattr(entry, "status", "") or "")


def _fact_value(memory: Mapping[str, Any], preferred: str, pattern: re.Pattern[str]) -> str:
    flat = memory.get(preferred)
    if isinstance(flat, (str, int, float)) and pattern.search(str(flat).strip()):
        return str(flat).strip()
    facts = memory.get("verified_facts")
    entries: list[Any] = []
    if isinstance(facts, Mapping):
        if preferred in facts:
            entries.append(facts[preferred])
        entries.extend(reversed(list(facts.values())))
    elif isinstance(facts, list):
        entries.extend(reversed(facts))
    for entry in entries:
        value, status = _entry_value(entry)
        if status.strip().casefold() in _INACTIVE:
            continue
        text = value.strip()
        if preferred == "deposit_amount":
            if text and not re.search(r"[A-Za-z]", text):
                digits = re.sub(r"\D", "", text)
                if digits:
                    return digits
            continue
        if text and pattern.search(text):
            return text
    return ""


def _row_paid(row: Mapping[str, Any], booking: str, stamp: str, receiver: str, amount: str) -> bool:
    if str(row.get("order_ref") or "") != booking:
        return False
    if str(row.get("status") or "").strip().upper() != "PAID":
        return False
    if not stamp or not values_match(row.get("stamp"), stamp):
        return False
    if not receiver or not values_match(row.get("receiver"), receiver):
        return False
    if not amount or not values_match(row.get("amount"), amount):
        return False
    return True


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA rồi thực thi; lỗi bất ngờ trả về kết quả thất bại."""
    try:
        return _execute_action_impl(page, snapshot, action)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error_code": "EXEC_ERROR", "detail": f"{type(exc).__name__}: {str(exc)[:160]}"}
