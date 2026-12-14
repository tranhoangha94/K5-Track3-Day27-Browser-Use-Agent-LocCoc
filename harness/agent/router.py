"""Mô-đun [4] — Định tuyến model theo tín hiệu WAI-ARIA, không đếm thứ tự phòng."""
from __future__ import annotations

import re

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_CHEAP = "gemini-2.5-flash-lite"
_MID = "gemini-3.5-flash-lite"
_STRONG = "gemini-3.8-flash"
_MIN_SHELF_IMAGES = 2


def _blob(snapshot: Snapshot) -> str:
    refs = snapshot.get("refs") or []
    parts = [str(snapshot.get("text") or "")]
    for ref in refs:
        parts.append(str(ref.get("name") or ""))
        parts.append(str(ref.get("region") or ""))
    return " ".join(parts).casefold()


def _stamp_combobox(refs: list[dict]) -> bool:
    for ref in refs:
        options = ref.get("options") or []
        hits = 0
        for option in options:
            if re.fullmatch(r"LC-\d+", str(option).strip(), re.IGNORECASE):
                hits += 1
        if hits >= 2:
            return True
    return False


def _split_confirm_buttons(refs: list[dict]) -> bool:
    """Hai nút trùng accessible name nhưng khác region: cặp Xác nhận của buồng khí áp."""
    regions: dict[str, set[str]] = {}
    for ref in refs:
        if ref.get("role") != "button":
            continue
        name = str(ref.get("name") or "").strip()
        if not name or name.startswith("Cất lại"):
            continue
        regions.setdefault(name, set()).add(str(ref.get("region") or ""))
    return any(len(regs) >= 2 for regs in regions.values())


def _profile(snapshot: Snapshot) -> tuple[str | None, bool]:
    refs = list(snapshot.get("refs") or [])
    images = [r for r in refs if r.get("role") == "img"]
    low = _blob(snapshot)
    visual = len(images) >= _MIN_SHELF_IMAGES
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "thu_ngan", False
    if any(str(r.get("input_type") or "") == "password" for r in refs):
        return "tien_sanh", False
    if visual:
        return "muc_luc", True
    if _stamp_combobox(refs) or any(token in low for token in ("thanh toán", "tài khoản nhận", "máy thu ngân", "mã tem", "sổ giao dịch")):
        return "thu_ngan", False
    if any("bánh số" in str(r.get("name") or "").casefold() for r in refs) or any(
        token in low for token in ("bánh số", "hộp khóa", "hộp khoá", "ấn bản vị trí", "tờ dặn", "ngăn thẻ", "giá trưng bày")
    ):
        return "muc_luc", False
    if _split_confirm_buttons(refs) or any(token in low for token in ("bao gói", "ngăn tủ", "quy chế", "hồ sơ", "khí áp", "trạm điều khiển")):
        return "khi_ap", False
    if any(token in low for token in ("trạm kiểm", "mật khẩu", "phiếu hẹn", "thành viên")):
        return "tien_sanh", False
    return None, False


def _select_model_impl(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model chat, khối SKILL và cờ thị giác theo cấu trúc trang hiện tại."""
    refs = snapshot.get("refs") or []
    context_id, visual = _profile(snapshot)
    has_alert = bool(snapshot.get("alerts"))
    has_otp = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade = bool(ctx.get("weak_requested_upgrade"))
    risky = has_alert or has_otp or context_id in {"thu_ngan", "khi_ap"}

    if upgrade or failures >= 2:
        model = _STRONG
        effort = "medium"
        reason = "loi lap hoac yeu cau nang bac"
        subgoal = "go tinh huong that bai lien tiep"
    elif visual:
        model = cheapest_chat_model() or _CHEAP
        effort = "none"
        reason = "ke nhieu anh, bat cong cu thi giac"
        subgoal = "chon dung an ban tren gia bang cong cu thi giac"
    elif risky:
        model = _MID
        effort = "low"
        reason = "buoc nhieu rang buoc hoac co canh bao"
        subgoal = "doi chieu quy che hoac bieu mau giao dich"
    else:
        model = cheapest_chat_model() or _CHEAP
        effort = "none"
        reason = "thao tac doc nhan don gian"
        subgoal = "mo canh, dong hop thoai, dien o ro nhan"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": 900 if risky or upgrade or failures >= 2 else 500,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": visual,
        "context_id": context_id,
        "subgoal": subgoal,
        "reason": reason,
    }


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model chat, khối SKILL và cờ thị giác theo cấu trúc trang hiện tại."""
    try:
        return _select_model_impl(snapshot, ctx)
    except Exception:  # noqa: BLE001 - trang lạ: rơi về model tầm trung, không bật thị giác
        return {
            "model": _MID,
            "reasoning_effort": "low",
            "max_output_tokens": 900,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": None,
            "subgoal": "doc trang va chon buoc tiep",
            "reason": "khong nhan dien duoc trang",
        }
