"""向量文字：旧 JSON 和新的 base64 都能读。空的返回空列表。

单独运行：python tests/unit/test_vec_text.py
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.kb.vector import _bar_body, _bar_excerpt, _dump_vec, _parse_vec  # noqa: E402


def _float32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def test_empty_vector_text_is_empty_list():
    assert _parse_vec("") == []
    assert _parse_vec("   ") == []
    assert _parse_vec("[]") == []


def test_old_json_still_reads():
    assert _parse_vec("[1, 2.5]") == [1.0, 2.5]
    assert _parse_vec("  [3]") == [3.0]


def test_base64_roundtrip_keeps_float32():
    values = [0.25, -1.5, 0.1]
    text = _dump_vec(values)
    assert not text.startswith("[")
    assert _parse_vec(text) == [_float32(item) for item in values]


def test_score_bar_excerpt_keeps_one_line():
    """分数条旁的原文把换行收成一句，超长才截断。"""

    assert _bar_excerpt("联合体投标\n不接受") == "联合体投标 不接受"
    assert _bar_excerpt("") == ""
    long = "合" * 100
    assert _bar_excerpt(long).endswith("…")
    assert len(_bar_excerpt(long)) == 81
    assert _bar_body("第一行\n第二行") == "第一行\n第二行"
    assert _bar_body("段" * 1300).endswith("…")


def _main() -> int:
    failures = 0
    for name, func in sorted(globals().items()):
        if not name.startswith("test_") or not callable(func):
            continue
        try:
            func()
            print(f"ok   {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"FAIL {name}: {exc}")
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_main())
