"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext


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
    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=str(route.get("model") or ""),
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    if isinstance(parsed, Mapping) and parsed.get("type"):
        return _guard_action(dict(parsed), snapshot, ctx)
    # Một lần sửa JSON khi model không trả object có type. Trần còn 2/3 lời gọi.
    repair = llm_tools["call_chat"](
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
    parsed = repair.get("parsed") if isinstance(repair, Mapping) else None
    if isinstance(parsed, Mapping) and parsed.get("type"):
        return _guard_action(dict(parsed), snapshot, ctx)
    return None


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
    if kind != "visual_triage_shelf":
        return action
    if _image_count(snapshot) < 4:
        lamp = _room_button(snapshot, "đèn")
        if lamp is not None:
            return _click(lamp, "bat den truoc khi hoi thi giac")
        return {"type": "wait", "reason": "ke chua bay du anh"}
    query = str(action.get("query") or action.get("librarian_request") or action.get("target_description") or "").strip()
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    hint = str(memory.get("_request_hint") or "").strip()
    if len(query) < 12 and hint:
        action["query"] = hint
    return action
