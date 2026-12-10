"""切片段数。点「切片」看最多段，点「索引」不看。

单独运行：python tests/unit/test_chunk_limit.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.kb.chunk import split_chunks  # noqa: E402
from app.kb.flow import _cut  # noqa: E402
from app.kb.vector import _index_parts  # noqa: E402

_BODY = "。" * 2000


def _flow(max_chunks: int) -> dict:
    return {
        "chunk": "chars",
        "chunk_size": 400,
        "chunk_overlap": 60,
        "max_chunks": max_chunks,
    }


def test_split_chunks_stops_at_the_given_limit():
    """按字数切时，0 表示切完，正数到了就停。"""

    assert len(split_chunks(_BODY, size=400, overlap=60, limit=0, collapse=False)) > 2
    assert len(split_chunks(_BODY, size=400, overlap=60, limit=2, collapse=False)) == 2


def test_manual_cut_uses_max_chunks():
    """单份资料里点「切片」会看最多段。"""

    assert len(_cut(_BODY, _flow(0), 20000)) > 2
    assert len(_cut(_BODY, _flow(2), 20000)) == 2


def test_index_parts_ignores_the_limit_argument():
    """点「索引」写死切完。多传一份段数上限，结果仍和切完一样。"""

    row = SimpleNamespace(title="合同", tags="")
    capped = _index_parts(row, _BODY, 400, 60, 3)
    whole = _index_parts(row, _BODY, 400, 60, 0)
    assert capped == whole
    assert len(capped) > 3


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
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_main())
