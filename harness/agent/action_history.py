"""Đọc nhật ký thao tác của hạ tầng theo phòng hiện tại (dùng chung cho nén ngữ cảnh và vòng suy luận)."""
from __future__ import annotations

from collections import Counter
from typing import Any, Mapping

REPEAT_LIMIT = 2


def room_actions(memory: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Các thao tác liền cuối nhật ký có cùng phòng với thao tác gần nhất."""
    log = [e for e in (memory.get("tried_actions_log") or []) if isinstance(e, Mapping)]
    if not log:
        return []
    room = log[-1].get("room")
    tail: list[dict[str, Any]] = []
    for entry in reversed(log):
        if entry.get("room") != room:
            break
        tail.append(dict(entry))
    tail.reverse()
    return tail


def repeated_opens(memory: Mapping[str, Any], snapshot: Mapping[str, Any]) -> list[tuple[str, int]]:
    """Nút (không phải nút cất/đóng) đã bấm thành công nhiều lần trong phòng hiện tại và vẫn còn trên trang."""
    present = {str(r.get("name") or "") for r in (snapshot.get("refs") or [])}
    counts = Counter(
        str(e.get("name") or "")
        for e in room_actions(memory)
        if e.get("ok") and e.get("action_type") == "click_ref" and not str(e.get("name") or "").startswith("Cất lại")
    )
    return [(name, n) for name, n in counts.most_common() if n >= REPEAT_LIMIT and name in present]
