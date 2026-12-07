"""tools 层性能与边界修复回归测试。"""

from __future__ import annotations

import time

from tools.score import stats


def test_rank_desc_min_ties_and_scale() -> None:
    vals = [10.0, None, 30.0, 20.0, 20.0, 5.0]
    assert stats.rank_desc(vals) == [4, None, 1, 2, 2, 5]

    keys = ["A", "A", "B", "B", "A"]
    gvals = [10.0, 10.0, 5.0, None, 20.0]
    assert stats.rank_desc_by_group(keys, gvals) == [2, 2, 1, None, 1]

    big = [float((i * 37) % 1000) for i in range(5000)]
    t0 = time.perf_counter()
    res = stats.rank_desc(big)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert len(res) == 5000 and res[0] is not None
    assert elapsed_ms < 200.0
