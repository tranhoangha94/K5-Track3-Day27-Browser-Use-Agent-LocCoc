"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.agent.action_history import repeated_opens, room_actions
from harness.runtime.types import Snapshot, StepContext

_ESCALATE_MODEL = "gemini-3.5-flash-lite"


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    _ = snapshot
    # [Bước TODO 6.1]: Tùy chọn nâng cấp — xử lý JSON lỗi, kết hợp `llm_tools["call_decision"]`,
    # hoặc thêm bước Verifier kiểm tra lại hành động rủi ro cao trước khi trả về.
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    resp = _safe_chat(
        llm_tools,
        system_prompt=sys_p,
        user_text=user_text,
        model=str(route.get("model") or ""),
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    if resp is None:
        resp = _safe_chat(
            llm_tools,
            system_prompt=sys_p,
            user_text=user_text,
            model=_ESCALATE_MODEL,
            reasoning_effort="low",
            max_output_tokens=900,
            temperature=0,
            send_image=False,
        )
    if resp is None:
        return {"type": "wait", "reason": "nha cung cap model loi tam thoi, thu lai buoc sau"}
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping) and parsed.get("type"):
        again = _repeat_count(dict(parsed), snapshot, ctx)
        if again:
            retry = _safe_chat(
                llm_tools,
                system_prompt=sys_p,
                user_text=(
                    user_text
                    + f"\n\nBạn vừa định bấm «{parsed.get('name')}» lần thứ {again + 1}. Lặp lại không tạo thông tin mới. "
                    "Đọc lại room_context và verified_facts, suy ra bước KHÁC tiến tới mục tiêu phòng, trả đúng một JSON."
                ),
                model=_ESCALATE_MODEL,
                reasoning_effort="low",
                max_output_tokens=900,
                temperature=0,
                send_image=False,
            )
            better = retry.get("parsed") if retry is not None else None
            if isinstance(better, Mapping) and better.get("type"):
                parsed = better
        return _guard_action(dict(parsed), snapshot, ctx)
    # Một lần sửa JSON khi model không trả object có type.
    repair = _safe_chat(
        llm_tools,
        system_prompt=sys_p,
        user_text=(
            user_text
            + "\n\nLần trả trước không phải JSON hợp lệ. Trả lại ĐÚNG MỘT JSON object có khóa type."
        ),
        model=str(route.get("model") or ""),
        reasoning_effort="none",
        max_output_tokens=400,
        temperature=0,
        send_image=False,
    )
    parsed = repair.get("parsed") if repair is not None else None
    if isinstance(parsed, Mapping) and parsed.get("type"):
        return _guard_action(dict(parsed), snapshot, ctx)
    return {"type": "wait", "reason": "model chua tra JSON hop le, quan sat lai"}


def _safe_chat(llm_tools: Mapping[str, Callable[..., Any]], **kwargs: Any) -> Mapping[str, Any] | None:
    """Một lời gọi model; lỗi tạm thời của nhà cung cấp trả None. Hết ngân sách hoặc trần lượt gọi vẫn ném lên."""
    try:
        resp = llm_tools["call_chat"](**kwargs)
    except Exception as exc:  # noqa: BLE001
        if type(exc).__name__ in {"BudgetExceededError", "StepCallCapError"}:
            raise
        return None
    return resp if isinstance(resp, Mapping) else None


def _repeat_count(action: Mapping[str, Any], snapshot: Snapshot, ctx: StepContext) -> int:
    if action.get("type") != "click_ref":
        return 0
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    name = str(action.get("name") or "")
    return dict(repeated_opens(memory, snapshot)).get(name, 0)


def _unopened_prop(snapshot: Snapshot, ctx: StepContext) -> Mapping[str, Any] | None:
    """Đồ vật trong phòng chưa từng được bấm, để đọc hết chữ trước khi hỏi thị giác."""
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    tried = {str(e.get("name") or "") for e in room_actions(memory) if e.get("ok")}
    for ref in snapshot.get("refs") or []:
        name = str(ref.get("name") or "")
        low = name.casefold()
        if ref.get("role") != "button" or ref.get("region") != "Căn phòng" or name in tried:
            continue
        if "cửa" in low or "đèn" in low:
            continue
        return ref
    return None


def _wheels_visible(snapshot: Snapshot) -> bool:
    return any("bánh số" in str(r.get("name") or "").casefold() for r in snapshot.get("refs") or [])


def _lock_prop(snapshot: Snapshot) -> Mapping[str, Any] | None:
    hits = [
        r for r in snapshot.get("refs") or []
        if r.get("role") == "button" and r.get("region") == "Căn phòng"
        and re.search(r"khoá|khóa", str(r.get("name") or "").casefold())
        and "cửa" not in str(r.get("name") or "").casefold()
    ]
    return hits[0] if len(hits) == 1 else None


def _image_count(snapshot: Snapshot) -> int:
    return sum(1 for ref in (snapshot.get("refs") or []) if ref.get("role") == "img")


def _click(ref: Mapping[str, Any], reason: str) -> dict[str, Any]:
    return {
        "type": "click_ref",
        "ref": ref.get("ref"),
        "name": ref.get("name"),
        "role": ref.get("role") or "button",
        "region": ref.get("region") or "",
        "reason": reason,
    }


def _room_button(snapshot: Snapshot, word: str) -> Mapping[str, Any] | None:
    hits = [
        r for r in (snapshot.get("refs") or [])
        if r.get("role") == "button" and r.get("region") == "Căn phòng" and word in str(r.get("name") or "").casefold()
    ]
    return hits[0] if len(hits) == 1 else None


def _guard_action(action: dict[str, Any], snapshot: Snapshot, ctx: StepContext) -> dict[str, Any]:
    """Chặn hai lỗi phiếu chấm: hỏi thị giác khi giá còn tối, và báo xong khi cửa chưa mở."""
    kind = str(action.get("type") or "")
    if kind == "done":
        return {"type": "wait", "reason": "phong chua xong, tiep tuc doc trang va thao tac"}
    if kind == "set_lock_wheels" and not _wheels_visible(snapshot):
        closer = next((r for r in snapshot.get("refs") or [] if str(r.get("name") or "").startswith("Cất lại")), None)
        if closer is not None:
            return _click(closer, "cat can canh de mo o khoa banh so")
        lock = _lock_prop(snapshot)
        if lock is not None:
            return _click(lock, "mo o khoa truoc khi xoay banh so")
        return action
    if kind != "visual_triage_shelf":
        return action
    if _image_count(snapshot) < 2:
        lamp = _room_button(snapshot, "đèn")
        if lamp is not None:
            return _click(lamp, "bat den truoc khi hoi thi giac")
        return {"type": "wait", "reason": "ke chua bay du anh"}
    query = str(action.get("query") or action.get("librarian_request") or action.get("target_description") or "").strip()
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    hint = str(memory.get("_request_hint") or "").strip()
    if hint:
        action["query"] = hint
        return action
    closer = next((r for r in snapshot.get("refs") or [] if str(r.get("name") or "").startswith("Cất lại")), None)
    prop = _unopened_prop(snapshot, ctx)
    if prop is not None:
        if closer is not None:
            return _click(closer, "cat can canh truoc khi doc do vat chua xem")
        return _click(prop, "chua co mo ta vat pham, doc het do vat co chu truoc khi hoi thi giac")
    if len(query) >= 12:
        return action
    return {"type": "wait", "reason": "chua doc duoc mo ta vat pham can lay"}
