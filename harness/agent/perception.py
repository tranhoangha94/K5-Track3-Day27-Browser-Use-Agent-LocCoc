"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05


def _as_float(value: Any, default: float = 1.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _observe_page_impl(page: Any, seq: int) -> Snapshot:
    """Thu thập Snapshot DOM/WAI-ARIA sau khi trang ổn định, bỏ phần tử tàng hình."""
    snap_id = f"s{seq}"
    wait_dom_settled(page)
    raw = collect_raw(page, snap_id)
    # Cụm điều khiển có thể vừa đổi lựa chọn và còn aria-busy / fetch: chờ thêm rồi chụp lại.
    for _ in range(3):
        busy = bool(raw.get("busy")) if isinstance(raw, dict) else False
        pending = _as_float(raw.get("pending_fetch") if isinstance(raw, dict) else 0, 0.0)
        if not busy and pending <= 0:
            break
        wait_dom_settled(page, quiet_ms=200, timeout_ms=6000)
        raw = collect_raw(page, snap_id)

    refs: list[RefItem] = []
    for it in raw.get("items") or []:
        if _as_float(it.get("opacity", 1.0)) < INVISIBLE_OPACITY:
            continue
        role = str(it.get("role") or "")
        name = str(it.get("accessible_name") or "")
        region = str(it.get("region") or "")
        fingerprint = str(it.get("fingerprint") or f"{role}|{name}|{region}")
        refs.append({
            "ref": it["ref"],
            "role": role,
            "name": name,
            "region": region,
            "in_dialog": it.get("in_dialog"),
            "tag": it.get("tag"),
            "input_type": it.get("input_type"),
            "native_id": it.get("native_id"),
            "autocomplete": it.get("autocomplete"),
            "aria_invalid": it.get("aria_invalid"),
            "described_by": it.get("described_by"),
            "options": it.get("options"),
            "checked": it.get("checked"),
            "href": it.get("href"),
            "src": it.get("src"),
            "opacity": it.get("opacity"),
            "bbox": it.get("bbox"),
            "fingerprint": fingerprint,
        })

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập Snapshot DOM/WAI-ARIA; lỗi bất ngờ trả snapshot rỗng để bước sau chụp lại."""
    try:
        return _observe_page_impl(page, seq)
    except Exception:  # noqa: BLE001
        return {"snapshot_id": f"s{seq}", "refs": [], "text": "", "alerts": [], "statuses": []}
