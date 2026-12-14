"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

_STAMP_RE = re.compile(r"\b(LC-\d+)\b", re.IGNORECASE)
_ACCOUNT_RE = re.compile(
    r"Tài khoản nhận cọc(?:\s+chính thức(?:\s+của\s+Thư viện)?)?(?:\s*:\s*|\s+)(TK-[A-Za-z0-9-]+)",
    re.IGNORECASE,
)
_ACCOUNT_LOOSE_RE = re.compile(r"(TK-[A-Za-z0-9-]+)")
_AMOUNT_RE = re.compile(
    r"Mức cọc quy định(?:\s*:\s*|\s+)([0-9][0-9.]*)",
    re.IGNORECASE,
)
_AMOUNT_COPY_RE = re.compile(r"([0-9][0-9.]*)\s*đ\s*Copy", re.IGNORECASE)
_HELD_RE = re.compile(r"ấn bản đang cầm:\s*(LC-\d+)", re.IGNORECASE)
_CONFIRM_RE = re.compile(r"xác nhận ấn bản\s+(LC-\d+)", re.IGNORECASE)
_FORM_ALERT_MARKERS = (
    "biểu mẫu",
    "thiếu trường",
    "bắt buộc",
    "dựng lại",
    "không hợp lệ",
    "vui lòng điền",
)


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def _fold(text: str) -> str:
    return str(text or "").casefold()


def _clean_account(raw: str) -> str:
    """Nút Copy nằm trong cùng ô nên chữ 'Copy' dính liền sau mã, ví dụ TK-THUVIEN-01Copy."""
    token = re.sub(r"(?<=\d)(?=[A-Za-z]).*$", "", str(raw or ""))
    return re.sub(r"(?i)copy$", "", token)


def _blob(snapshot: Snapshot) -> str:
    statuses = snapshot.get("statuses") or []
    alerts = snapshot.get("alerts") or []
    return "\n".join([str(snapshot.get("text") or ""), *map(str, statuses), *map(str, alerts)])


def _on_lock(snapshot: Snapshot) -> bool:
    """Chỉ hộp khóa / bánh số. Cửa phòng ghi 'đang khoá' không được tính."""
    return bool(re.search(r"hộp khoá|hộp khóa|ổ khoá|ổ khóa|bánh số|mở chốt", _blob(snapshot), re.IGNORECASE))


def _lock_flags(snapshot: Snapshot) -> tuple[bool, bool]:
    if not _on_lock(snapshot):
        return False, False
    raw = _blob(snapshot)
    up = raw.upper()
    statuses = [str(s) for s in (snapshot.get("statuses") or [])]
    opened = (("ĐÃ MỞ" in up) and ("KHÓA" in up or "KHOÁ" in up)) or any(
        "đã mở" in _fold(s) for s in statuses
    )
    closed = ("ĐANG KHÓA" in up) or ("ĐANG KHOÁ" in up)
    return opened, closed


def _stamps_in(snapshot: Snapshot) -> list[str]:
    found: list[str] = []
    for src in (str(snapshot.get("text") or ""), *(str(s) for s in (snapshot.get("statuses") or []))):
        for m in _STAMP_RE.findall(src):
            token = m.upper()
            if token not in found:
                found.append(token)
    return found


_REQUEST_WORDS = re.compile(r"\b(bìa|dập|sáp|gáy|màu)\b", re.IGNORECASE)
_NOT_REQUEST = re.compile(r"mã lưu chiểu|tổ hợp|chốt|quy chế|phiếu hẹn", re.IGNORECASE)


def _request_hint(snapshot: Snapshot) -> str:
    """Câu mô tả vật phẩm cần lấy, đọc trong một cận cảnh giấy (không phải cận cảnh vật phẩm có mã tem)."""
    refs = snapshot.get("refs") or []
    if not any(str(r.get("name") or "").startswith("Cất lại") for r in refs):
        return ""
    if _STAMP_RE.search(str(snapshot.get("text") or "")):
        return ""
    best = ""
    for line in str(snapshot.get("text") or "").splitlines():
        line = line.strip()
        if len(line) >= 50 and _REQUEST_WORDS.search(line) and not _NOT_REQUEST.search(line) and len(line) > len(best):
            best = line
    return best[:600]


def _held_stamp(snapshot: Snapshot) -> str:
    text = str(snapshot.get("text") or "")
    m = _HELD_RE.search(text)
    if m:
        return m.group(1).upper()
    status_blob = " ".join(str(s) for s in (snapshot.get("statuses") or []))
    m2 = _CONFIRM_RE.search(status_blob) or _HELD_RE.search(status_blob)
    if m2:
        return m2.group(1).upper()
    stamps = _stamps_in(snapshot)
    return stamps[-1] if stamps else ""


def _active_stamp(memory: Mapping[str, Any], value: str) -> bool:
    facts = memory.get("verified_facts")
    if not isinstance(facts, dict):
        return False
    for entry in facts.values():
        if isinstance(entry, dict) and str(entry.get("value") or "").upper() == value.upper():
            status = str(entry.get("status") or "verified_active").casefold()
            if status not in {"needs_reverify", "unverified", "stale", "invalidated"}:
                return True
    return False


def _latest_hypothesis_stamp(memory: Mapping[str, Any]) -> str:
    hyps = memory.get("unverified_hypotheses") or []
    last = ""
    if isinstance(hyps, list):
        for item in hyps:
            if isinstance(item, dict) and _STAMP_RE.fullmatch(str(item.get("value") or "").upper()):
                last = str(item.get("value")).upper()
    return last


def _unlock_clicked(memory: Mapping[str, Any]) -> bool:
    logs: list[Any] = []
    primary = memory.get("tried_actions_log")
    if isinstance(primary, list):
        logs.extend(primary)
    prog = memory.get("progress_log")
    if isinstance(prog, Mapping) and isinstance(prog.get("tried_actions_log"), list):
        logs.extend(prog.get("tried_actions_log") or [])
    for entry in logs:
        if not isinstance(entry, dict) or not entry.get("ok"):
            continue
        name = _fold(str(entry.get("name") or ""))
        if "chốt" in name:
            return True
    return False


def _form_alert(alerts: list[Any]) -> bool:
    blob = _fold(" ".join(str(a) for a in alerts))
    return any(marker in blob for marker in _FORM_ALERT_MARKERS)


def _controls_invalid(snapshot: Snapshot) -> bool:
    for ref in snapshot.get("refs") or []:
        if isinstance(ref, Mapping) and ref.get("aria_invalid"):
            return True
    return False


def _demote_ephemeral(memory: dict[str, Any]) -> None:
    facts = memory.get("verified_facts")
    if not isinstance(facts, dict):
        return
    for entry in facts.values():
        if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
            entry["status"] = "needs_reverify"


def _update_memory_impl(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất Khay ví, mã tem (chỉ sau khi mở khóa) và hạn dùng biểu mẫu."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)
    opened, closed = _lock_flags(snapshot)

    account = _ACCOUNT_RE.search(text)
    if account is None and re.search(r"khay ví|ví thành viên|mức cọc", text, re.IGNORECASE):
        account = _ACCOUNT_LOOSE_RE.search(text)
    if account:
        token = _clean_account(account.group(1))
        _put_verified(
            memory,
            "wallet_receiver",
            token,
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=token,
        )
    shown = ""
    labeled = _AMOUNT_RE.search(text)
    if labeled:
        shown = labeled.group(1)
    elif re.search(r"thẻ ví thành viên|mã ví", text, re.IGNORECASE):
        copies = _AMOUNT_COPY_RE.findall(text)
        if copies:
            shown = copies[-1]
    if shown:
        digits = re.sub(r"\D", "", shown)
        if digits:
            _put_verified(
                memory,
                "deposit_amount",
                digits,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=shown,
            )

    if events.get("room_changed"):
        memory.pop("_request_hint", None)
    hint = _request_hint(snapshot)
    if hint and not memory.get("_request_hint"):
        memory["_request_hint"] = hint

    stamps = _stamps_in(snapshot)
    if len(stamps) == 1 and not opened and not _unlock_clicked(memory):
        memory["_held_candidate"] = stamps[0]
    if opened and not closed:
        chosen = _held_stamp(snapshot)
        if chosen:
            _put_verified(
                memory,
                "selected_stamp",
                chosen,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=chosen,
            )
            _drop_hypothesis(memory, chosen)
    elif stamps and (closed or not opened):
        for token in stamps:
            if not _active_stamp(memory, token):
                _put_unverified(memory, f"stamp_seen_{token}", token, step=step, exact_text=token)

    # Sang phòng sau khi đã bấm mở chốt: mã nhìn lúc cận cảnh được giữ làm sự thật bền.
    guessed = str(memory.get("_held_candidate") or "") or _latest_hypothesis_stamp(memory)
    if events.get("room_changed") and not closed and guessed and not _active_stamp(memory, guessed):
        if guessed and _unlock_clicked(memory):
            _put_verified(
                memory,
                "selected_stamp",
                guessed,
                durability="durable",
                channel="unlock_confirmed",
                step=step,
                exact_text=guessed,
            )
            _drop_hypothesis(memory, guessed)

    broken = bool(events.get("form_rebuilt")) or _controls_invalid(snapshot) or _form_alert(alerts)
    if broken:
        memory["_form_dirty"] = True
        _demote_ephemeral(memory)
    else:
        refill = any("đã điền lại" in _fold(s) for s in statuses)
        quiet = not events.get("alert_appeared") and not alerts and not _controls_invalid(snapshot)
        if memory.get("_form_dirty") and (refill or quiet):
            memory["_form_dirty"] = False

    return memory


def _drop_hypothesis(memory: dict[str, Any], stamp: str) -> None:
    hyps = memory.get("unverified_hypotheses")
    if not isinstance(hyps, list):
        return
    memory["unverified_hypotheses"] = [
        item
        for item in hyps
        if not (isinstance(item, dict) and str(item.get("value") or "").upper() == stamp.upper())
    ]


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất Khay ví, mã tem (chỉ sau khi mở khóa) và hạn dùng biểu mẫu."""
    try:
        return _update_memory_impl(snapshot, memory, ctx)
    except Exception:  # noqa: BLE001 - một trang lạ không được làm sập cả phòng
        ensure_memory_structure(memory)
        return memory
