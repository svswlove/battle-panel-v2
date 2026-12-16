# -*- coding: utf-8 -*-
"""Zero-dependency deterministic property-based testing micro-framework."""
from __future__ import annotations

import functools
import math
import random
import zlib
from dataclasses import dataclass
from typing import Any, Callable, Generic, Iterable, Sequence, TypeVar

T = TypeVar("T")
U = TypeVar("U")


def stable_seed(name: str, salt: int = 0) -> int:
    """Derive a cross-platform deterministic 32-bit seed from a test name."""
    return (zlib.crc32(name.encode("utf-8")) ^ (salt * 0x9E3779B1)) & 0xFFFFFFFF


@dataclass(frozen=True)
class Gen(Generic[T]):
    """Composable value generator driven by a deterministic ``random.Random``."""

    draw_fn: Callable[[random.Random], T]

    def draw(self, rng: random.Random) -> T:
        return self.draw_fn(rng)

    def map(self, fn: Callable[[T], U]) -> Gen[U]:
        return Gen(lambda rng: fn(self.draw_fn(rng)))

    def filter(self, pred: Callable[[T], bool], max_tries: int = 64) -> Gen[T]:
        def _draw(rng: random.Random) -> T:
            for _ in range(max_tries):
                v = self.draw_fn(rng)
                if pred(v):
                    return v
            raise RuntimeError("Gen.filter exceeded max_tries")

        return Gen(_draw)

    def flatmap(self, fn: Callable[[T], Gen[U]]) -> Gen[U]:
        return Gen(lambda rng: fn(self.draw_fn(rng)).draw(rng))


def just(value: T) -> Gen[T]:
    return Gen(lambda _rng: value)


def booleans() -> Gen[bool]:
    return Gen(lambda rng: bool(rng.getrandbits(1)))


def sampled_from(seq: Sequence[T]) -> Gen[T]:
    items = tuple(seq)
    if not items:
        raise ValueError("sampled_from requires a non-empty sequence")
    return Gen(lambda rng: rng.choice(items))


def one_of(*gens: Gen[Any]) -> Gen[Any]:
    if not gens:
        raise ValueError("one_of requires at least one generator")
    return Gen(lambda rng: rng.choice(gens).draw(rng))


def integers(lo: int = -1000, hi: int = 1000) -> Gen[int]:
    if lo > hi:
        raise ValueError(f"integers lo={lo} > hi={hi}")
    edges = tuple(sorted({v for v in (lo, hi, 0, 1, -1, lo + 1, hi - 1) if lo <= v <= hi}))
    return Gen(lambda rng: rng.choice(edges) if (edges and rng.random() < 0.22) else rng.randint(lo, hi))


def floats(lo: float = -1e4, hi: float = 1e4, *, allow_nan: bool = False, allow_inf: bool = False) -> Gen[float]:
    if lo > hi:
        raise ValueError(f"floats lo={lo} > hi={hi}")
    edges = [lo, hi] + [v for v in (0.0, 1.0, -1.0, 1e-6, -1e-6, 0.01) if lo <= v <= hi]

    def _draw(rng: random.Random) -> float:
        r = rng.random()
        if allow_nan and r < 0.04:
            return math.nan
        if allow_inf and r < 0.08:
            return math.inf if rng.getrandbits(1) else -math.inf
        return rng.choice(edges) if r < 0.22 else rng.uniform(lo, hi)

    return Gen(_draw)


def text(alphabet: str = "abcdefghijklmnopqrstuvwxyz0123456789_-", min_len: int = 0, max_len: int = 24) -> Gen[str]:
    return Gen(lambda rng: "".join(rng.choice(alphabet) for _ in range(rng.randint(min_len, max_len))))


def lists(elem: Gen[T], min_len: int = 0, max_len: int = 16) -> Gen[list[T]]:
    return Gen(lambda rng: [elem.draw(rng) for _ in range(rng.randint(min_len, max_len))])


def tuples(*gens: Gen[Any]) -> Gen[tuple[Any, ...]]:
    return Gen(lambda rng: tuple(g.draw(rng) for g in gens))


def fixed_dict(mapping: dict[str, Gen[Any]]) -> Gen[dict[str, Any]]:
    items = tuple(mapping.items())
    return Gen(lambda rng: {k: g.draw(rng) for k, g in items})


def dicts(key_gen: Gen[Any], val_gen: Gen[Any], min_len: int = 0, max_len: int = 10) -> Gen[dict[Any, Any]]:
    return Gen(lambda rng: {key_gen.draw(rng): val_gen.draw(rng) for _ in range(rng.randint(min_len, max_len))})


def ts_codes(*, include_etf: bool = True, include_global: bool = False) -> Gen[str]:
    def _draw(rng: random.Random) -> str:
        buckets = ["sh_main", "sz_main", "gem", "star", "bj"]
        if include_etf:
            buckets.extend(["sh_etf", "sz_etf"])
        if include_global:
            buckets.extend(["hk", "us"])
        k = rng.choice(buckets)
        if k == "sh_main":
            return f"60{rng.randint(0, 3)}{rng.randint(0, 999):03d}.SH"
        if k == "sz_main":
            return f"00{rng.randint(0, 2)}{rng.randint(0, 999):03d}.SZ"
        if k == "gem":
            return f"30{rng.randint(0, 1)}{rng.randint(0, 999):03d}.SZ"
        if k == "star":
            return f"688{rng.randint(1, 999):03d}.SH"
        if k == "bj":
            return f"{rng.choice(('43', '83', '87', '92'))}{rng.randint(0, 9999):04d}.BJ"
        if k == "sh_etf":
            return f"{rng.choice(('51', '56', '58'))}{rng.randint(0, 9999):04d}.SH"
        if k == "sz_etf":
            return f"{rng.choice(('15', '16'))}{rng.randint(0, 9999):04d}.SZ"
        if k == "hk":
            return f"{rng.randint(1, 99999):05d}.HK"
        sym = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(rng.randint(1, 5)))
        return f"{sym}.US"

    return Gen(_draw)


def trade_dates(start_year: int = 2020, end_year: int = 2026, fmt: str = "%Y%m%d") -> Gen[str]:
    def _draw(rng: random.Random) -> str:
        y, m, d = rng.randint(start_year, end_year), rng.randint(1, 12), rng.randint(1, 28)
        return f"{y:04d}-{m:02d}-{d:02d}" if "-" in fmt else f"{y:04d}{m:02d}{d:02d}"

    return Gen(_draw)


def ohlcv_bars(*, allow_zero_vol: bool = True) -> Gen[dict[str, float]]:
    def _draw(rng: random.Random) -> dict[str, float]:
        base = round(rng.uniform(1.0, 200.0), 2)
        o = round(base * rng.uniform(0.95, 1.05), 2)
        c = round(base * rng.uniform(0.95, 1.05), 2)
        h = round(max(o, c) * rng.uniform(1.0, 1.05), 2)
        l = round(max(0.01, min(o, c) * rng.uniform(0.95, 1.0)), 2)
        vol = 0 if (allow_zero_vol and rng.random() < 0.25) else rng.randint(100, 500000)
        return {"open": o, "high": h, "low": l, "close": c, "volume": float(vol), "amount": round(vol * c, 2)}

    return Gen(_draw)


def orderbooks(levels: int = 5) -> Gen[dict[str, Any]]:
    def _draw(rng: random.Random) -> dict[str, Any]:
        mid = round(rng.uniform(1.5, 150.0), 2)
        return {
            "last": mid,
            "bid_prices": [round(max(0.01, mid - 0.01 * (i + 1)), 2) for i in range(levels)],
            "bid_vols": [rng.randint(100, 50000) for _ in range(levels)],
            "ask_prices": [round(mid + 0.01 * (i + 1), 2) for i in range(levels)],
            "ask_vols": [rng.randint(100, 50000) for _ in range(levels)],
        }

    return Gen(_draw)


def xss_payloads() -> Gen[str]:
    base = (
        '<script>alert(1)</script>',
        '"><img src=x onerror=alert(1)>',
        "' onclick='alert(1)'",
        '<svg onload=alert(1)><path d="M0 0"/></svg>',
        '<a href="javascript:alert(1)">click</a>',
        '&lt;b&gt;ok&lt;/b&gt;<iframe src="x">',
        'normal text 600519.SH +3.2%',
    )
    return one_of(sampled_from(base), text('<>\"\'&/\\=();a1', 1, 24))


def _shrink_candidates(val: Any) -> Iterable[Any]:
    if isinstance(val, bool):
        if val:
            yield False
    elif isinstance(val, int):
        if val != 0:
            yield 0
            if val < 0:
                yield -val
            yield val // 2
            yield val - (1 if val > 0 else -1)
    elif isinstance(val, float):
        if math.isfinite(val) and val != 0.0:
            yield 0.0
            r = round(val, 2)
            if r != val:
                yield r
            yield val / 2.0
    elif isinstance(val, str) and val:
        yield ""
        if len(val) > 1:
            yield val[: len(val) // 2]
            yield val[:-1]
    elif isinstance(val, list) and val:
        yield []
        if len(val) > 1:
            yield val[: len(val) // 2]
            yield val[:-1]
        for i in range(min(len(val), 4)):
            for s in _shrink_candidates(val[i]):
                yield val[:i] + [s] + val[i + 1 :]
    elif isinstance(val, tuple):
        for i in range(len(val)):
            for s in _shrink_candidates(val[i]):
                yield val[:i] + (s,) + val[i + 1 :]
    elif isinstance(val, dict):
        for k in list(val.keys())[:4]:
            for s in _shrink_candidates(val[k]):
                c = dict(val)
                c[k] = s
                yield c


def _shrink(value: Any, fails: Callable[[Any], Exception | None], budget: int = 80) -> tuple[Any, Exception | None]:
    best_val, best_err = value, fails(value)
    orig_type = type(best_err)
    steps, improved = 0, True
    while improved and steps < budget:
        improved = False
        for cand in _shrink_candidates(best_val):
            steps += 1
            err = fails(cand)
            if err is not None and type(err) is orig_type:
                best_val, best_err, improved = cand, err, True
                break
            if steps >= budget:
                break
    return best_val, best_err


def check_property(
    name: str,
    gen: Gen[T],
    prop: Callable[[T], Any],
    *,
    trials: int = 80,
    seed: int | None = None,
    examples: Sequence[T] = (),
) -> None:
    """Run ``prop`` on adversarial ``examples`` and ``trials`` seeded samples."""
    actual_seed = stable_seed(name) if seed is None else seed
    rng = random.Random(actual_seed)

    def _run_once(val: Any) -> Exception | None:
        try:
            return AssertionError("property returned False") if prop(val) is False else None
        except Exception as exc:  # noqa: BLE001
            return exc

    for idx, ex in enumerate(examples):
        err = _run_once(ex)
        if err is not None:
            raise AssertionError(f"[PBT:{name}] failed on example #{idx} (seed={actual_seed}): {ex!r} -> {err}") from err

    for trial in range(trials):
        sample = gen.draw(rng)
        err = _run_once(sample)
        if err is not None:
            shrunk, shrunk_err = _shrink(sample, _run_once)
            raise AssertionError(
                f"[PBT:{name}] falsified on trial {trial}/{trials} (seed={actual_seed})\n"
                f"  minimal counterexample: {shrunk!r}\n"
                f"  original sample:        {sample!r}\n"
                f"  error:                  {shrunk_err}"
            ) from shrunk_err


def forall(
    gen: Gen[T], *, trials: int = 80, seed: int | None = None, examples: Sequence[T] = ()
) -> Callable[[Callable[[T], Any]], Callable[[], None]]:
    """Decorator turning a property function ``fn(sample)`` into a pytest test."""
    def _decorator(fn: Callable[[T], Any]) -> Callable[[], None]:
        @functools.wraps(fn)
        def _wrapper() -> None:
            check_property(fn.__name__, gen, fn, trials=trials, seed=seed, examples=examples)

        return _wrapper

    return _decorator
