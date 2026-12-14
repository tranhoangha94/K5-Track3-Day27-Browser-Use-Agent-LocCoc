"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.agent.action_history import repeated_opens, room_actions
from harness.runtime.types import Snapshot, StepContext

_KEEP_ACTIONS = 10


def _short(entry: Mapping[str, Any]) -> str:
    state = "ok" if entry.get("ok") else str(entry.get("error_code") or "loi")
    region = f" [{entry.get('region')}]" if entry.get("region") else ""
    return f"{entry.get('action_type')} «{entry.get('name')}»{region} → {state}"


def _compact_json(text: str) -> str:
    try:
        return json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))
    except (ValueError, TypeError):
        return text


def _compact_block(prompt: str, tag: str) -> str:
    rx = re.compile(rf"(<{tag}>\n)(.*?)(\n</{tag}>)", re.S)
    match = rx.search(prompt)
    if not match:
        return prompt
    body = match.group(2)
    head, sep, rest = body.partition("\n")
    if rest and not head.lstrip().startswith(("{", "[")):
        new_body = head + sep + _compact_json(rest)
    else:
        new_body = _compact_json(body)
    return prompt[: match.start(2)] + new_body + prompt[match.end(2):]


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi `harness/runtime/runner.py` gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k CompressContext   # $0, kiểm kiểu trả về & giới hạn 60.000 ký tự

    Tiêu chí kiểm chứng (Verification Criteria):
      - Phải trả chuỗi `str` không rỗng và `<= 60.000` ký tự (nếu trả sai kiểu / rỗng / quá dài / ném lỗi,
        `harness/runtime/harness_hooks.py` sẽ tự cảnh báo và rơi an toàn về `default_prompt`).
      - Không xóa mất các khối bằng chứng quan trọng (`<delegation>`, `<verified_facts>`, danh sách `refs` hiện tại)
        khiến mô hình mất thông tin hoặc bịa `ref`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Nhật ký thao tác của hạ tầng tích lũy qua mọi phòng và in thụt dòng, chiếm phần lớn token. Chỉ giữ
      `_KEEP_ACTIONS` thao tác gần nhất của phòng hiện tại dạng một dòng, in JSON không thụt dòng, và nhắc
      model khi nó mở lại cùng một đồ vật nhiều lần. Các khối bằng chứng và `refs` giữ nguyên nội dung.
    """
    _ = route
    prompt = default_prompt
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}

    progress = re.search(r"<progress_log>\n.*?\n</progress_log>", prompt, re.S)
    if progress:
        actions = room_actions(memory)
        prog = {
            "rooms_completed": list((memory.get("progress_log") or {}).get("rooms_completed") or []),
            "page_events": memory.get("page_events") or {},
            "room_actions_total": len(actions),
            "recent_room_actions": [_short(e) for e in actions[-_KEEP_ACTIONS:]],
        }
        body = json.dumps(prog, ensure_ascii=False, separators=(",", ":"))
        prompt = prompt[: progress.start()] + f"<progress_log>\n{body}\n</progress_log>" + prompt[progress.end():]

    for tag in ("delegation", "verified_facts", "unverified_hypotheses", "route_and_tools"):
        prompt = _compact_block(prompt, tag)

    refs = re.search(r"(interactive_refs:\n)(.*?)(\n</current_snapshot>)", prompt, re.S)
    if refs:
        prompt = prompt[: refs.start(2)] + _compact_json(refs.group(2)) + prompt[refs.end(2):]

    repeats = repeated_opens(memory, snapshot)
    if repeats:
        listed = "; ".join(f"«{name}» {n} lần" for name, n in repeats)
        note = (
            f"<loop_warning>\nTrong phòng này bạn đã bấm: {listed}. Chữ trong các cận cảnh đó đã nằm ở "
            "room_context. ĐỪNG mở lại; hãy dùng dữ kiện đã đọc để làm bước tiến tới mục tiêu "
            "(ví dụ nhập mã, xoay khóa, xác nhận) hoặc mở đồ vật CHƯA xem.\n</loop_warning>\n\n"
        )
        prompt = prompt.replace("<current_snapshot>", note + "<current_snapshot>", 1)

    return prompt if prompt.strip() else default_prompt
