# panel-v2 Implicit Invariants, Formal Proofs & Counterexample Catalog

> **Executable companion suite**: `app/tests/test_invariants_formal.py` (with domain helpers `app/tests/inv_accounting.py`, `app/tests/inv_microstructure.py`, `app/tests/inv_pit_blind.py`, `app/tests/inv_numerical.py`, `app/tests/inv_bus_security.py`, `app/tests/inv_round2.py`).
>
> **Summary**: **37 formal invariants** specified across **10 domains** — Round 1 (Domains 1–6, 26 invariants, CE #1–#5) all **FIXED & VERIFIED**; Round 2 (Domains 7–10, 11 new invariants) proved & fuzz-verified with **7 new open production counterexamples (CE #6–#12)** tracked via `@pytest.mark.xfail(strict=True)` for Wave G3 remediation.

---

## Domain 1: Financial Accounting & Ledger Conservation

**Scope**: `app/plugins/sim/matching.py`, `app/plugins/paper/broker.py`, `app/plugins/paper/broker_acct.py`, `app/plugins/paper/orders.py`.

### Invariant 1.1 — Exact Ledger Conservation (Capitalized Buy-Fee Accounting)

- **Formal Specification**:
  Let state $S_t = (C_t, F_t, P_t, R_t)$ consist of settled cash $C_t$, frozen cash $F_t$, open positions $P_t = \{ (q_{k,i}, c_{k,i}) \}$ (lots with share quantity $q_{k,i} \in \mathbb{Z}_{>0}$ and unit cost basis $c_{k,i} \in \mathbb{R}$), and cumulative realized PnL $R_t$, starting from initial cash $C_0 > 0, P_0 = \emptyset, R_0 = 0$.
  Define total open cost basis $B_t = \sum_{k,i} q_{k,i} c_{k,i}$. Then across every sequence of valid transitions (`BUY`, `SELL`, `PARTIAL`, `CANCEL`, `ROLL_DAY`, integer-preserving `DIVIDEND`/`SPLIT`):
  $$C_t + B_t = C_0 + R_t \quad (\text{within bounded rounding tolerance } \varepsilon_{\text{round}})$$
  *(Note: Both `sim/matching.py` and `paper/broker_acct.py` capitalize BUY fees $f_{\text{buy}}$ into unit cost $c = \frac{\text{amt} + f_{\text{buy}}}{q}$ and deduct SELL fees $f_{\text{sell}}$ from both $C_t$ and $R_t$. Consequently, cumulative fees cancel algebraically between $B_t$ and $R_t$.)*
- **Inductive Proof**:
  - **Base case ($t=0$)**: $C_0 + B_0 = C_0 + 0 = C_0 + R_0$.
  - **Inductive step**: Assume $C_t + B_t = C_0 + R_t$.
    1. **BUY fill** $(q, p, f_{\text{buy}})$, $\text{amt} = q p$:
       $C_{t+1} = C_t - \text{amt} - f_{\text{buy}}$, $B_{t+1} = B_t + q \cdot \frac{\text{amt} + f_{\text{buy}}}{q} = B_t + \text{amt} + f_{\text{buy}}$, $R_{t+1} = R_t$.
       Thus $C_{t+1} + B_{t+1} = C_t + B_t = C_0 + R_{t+1}$.
    2. **SELL fill** $(q, p, f_{\text{sell}})$ closing FIFO/weighted cost $B_{\text{closed}}$:
       $C_{t+1} = C_t + \text{amt} - f_{\text{sell}}$, $B_{t+1} = B_t - B_{\text{closed}}$, $R_{t+1} = R_t + (\text{amt} - f_{\text{sell}} - B_{\text{closed}})$.
       Thus $C_{t+1} + B_{t+1} = (C_t + B_t) + (\text{amt} - f_{\text{sell}} - B_{\text{closed}}) = C_0 + R_{t+1}$.
    3. **Corporate Action** $(m > 0, c \ge 0)$ with $q_{k,i} \cdot m \in \mathbb{Z}_{>0}$:
       $C_{t+1} = C_t + \sum_i q_{k,i} c$, $B_{t+1} = \sum_i (q_{k,i} m) \frac{c_{k,i} - c}{m} = B_t - \sum_i q_{k,i} c$, $R_{t+1} = R_t$.
       Thus $C_{t+1} + B_{t+1} = C_t + B_t = C_0 + R_{t+1}$.
    4. **Cancel / Roll Day**: $C, B, R$ are unchanged. $\blacksquare$
- **Preconditions / Assumptions**: `round(..., 4)` on unit cost introduces at most $\pm 0.00005 \cdot q$ per fill; fractional-share splits ($q \cdot m \notin \mathbb{Z}$) truncate sub-share remainders.
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain1_sim_ledger_stateful_fuzz`, `test_domain1_paper_ledger_conservation_fuzz`).

### Invariant 1.2 — Cash Non-Negativity & Encumbrance Bounds

- **Formal Specification**: $C_t \ge 0$, $F_t \ge 0$, and $F_t \le C_t$ at every quiescent state.
- **Proof (`sim/matching.py`)**: Every `BUY` order is gated by `_check_cash(fill_px, fill_q)` *after* computing `fill_px` and `fill_q` (lines 843, 895), verifying `est_amt + est_fee <= cash - frozen_cash - pending_fees`. Hence $C_{t+1} \ge F_t \ge 0$. $\blacksquare$
- **Status (`sim/matching.py`)**: **PROVED & FUZZ-VERIFIED**.
- **Status (`paper/orders.py`)**: **FIXED & VERIFIED** (see **Counterexample #1** below).

### Invariant 1.3 — Sellability & T+1 vs ETF T+0 Discipline

- **Formal Specification**: For every held security $k$ on trade date $D$:
  $$0 \le \text{available\_qty}(k) \le \text{qty}(k), \quad \text{available\_qty}(k) + \text{frozen\_qty}(k) \le \text{qty}(k)$$
  and:
  - If $\text{is\_etf}(k)$: $\text{available\_qty}(k) = \text{qty}(k) - \text{frozen\_qty}(k)$ (T+0).
  - Otherwise: $\text{available\_qty}(k) = \max\bigl(0, \sum_{\text{buy\_date} < D} q_{k,i} - \text{frozen\_qty}(k)\bigr)$ (T+1).
- **Status (`sim/matching.py`)**: **PROVED & FUZZ-VERIFIED**.
- **Status (`paper/orders.py`)**: **FIXED & VERIFIED** (see **Counterexample #3** below).

### Invariant 1.4 — Zero Ghost Freezes

- **Formal Specification**: Whenever `pending_orders == []` (all pending orders filled, cancelled, or expired on `roll_day`), $F_t = 0$ and $\forall k,\ \text{frozen\_qty}(k) = 0$.
- **Proof**: Both `sim.matching.sync_frozen_fields` and `paper.orders._sync_freeze` recompute frozen amounts strictly as sums over active `REPORTED`/`PARTIAL` orders with `qty - filled_qty > 0`. An empty active set yields sum $0$. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED**.

### Invariant 1.5 — Trade-Log / Account-Ledger Reconciliation

- **Formal Specification**: In `PaperBroker`, any trade record in `paper_trades.json` reporting `filled_qty > 0` must have its fill reflected in `paper_account.json` (`cash` and `positions`).
- **Status**: **FIXED & VERIFIED** (see **Counterexample #2** below).

---

## Domain 2: A-Share Microstructure & Pricing Algebra

**Scope**: `app/shared/ashare_matching.py`.

### Invariant 2.1 — Tick Rounding Idempotence & Monotonicity

- **Formal Specification**: Let $\tau(x) = \text{round\_price}(x, \text{code})$ with $d \in \{2, 3\}$ decimal places using `Decimal.quantize(..., ROUND_HALF_UP)`. Then for all finite $x, y \in \mathbb{R}$:
  1. **Idempotence**: $\tau(\tau(x)) = \tau(x)$.
  2. **Monotonicity**: $x \le y \implies \tau(x) \le \tau(y)$.
- **Proof**: Python 3 `str(float(x))` yields the shortest round-trip decimal string, which is order-preserving on finite IEEE-754 floats. `ROUND_HALF_UP` is a monotone projection onto the lattice $10^{-d}\mathbb{Z}$, and any lattice point maps to itself, giving both monotonicity and idempotence. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain2_round_price_idempotence_and_monotonicity`).

### Invariant 2.2 — Limit-Up / Limit-Down Bounds & Symmetry Across All 5 Boards

- **Formal Specification**: For any `prev_close` $p_0 \ge \text{tick}$ and board ratio $r \in \{0.05\text{ (ST)}, 0.10\text{ (Main/ETF)}, 0.20\text{ (ChiNext/STAR/588)}, 0.30\text{ (BSE)}\}$, let $(p_{\uparrow}, p_{\downarrow}) = \text{calc\_limit\_prices}(p_0, \text{code}, \text{name})$. Then:
  1. **Tick alignment**: $\tau(p_{\uparrow}) = p_{\uparrow}$ and $\tau(p_{\downarrow}) = p_{\downarrow}$.
  2. **Ordering & Floor**: $\text{tick} \le p_{\downarrow} \le p_0 \le p_{\uparrow}$.
  3. **Symmetry**: Whenever $p_{\downarrow} > \text{tick}$, $|(p_{\uparrow} - p_0) - (p_0 - p_{\downarrow})| \le \text{tick}$.
- **Proof**: $p_{\uparrow} = \tau(p_0(1+r)) = p_0 + \tau(p_0 r)$ and $p_{\downarrow} = \max(\text{tick}, \tau(p_0(1-r)))$. Since $p_0 \in 10^{-d}\mathbb{Z}$, $p_0(1+r) + p_0(1-r) = 2p_0$, and rounding error of `ROUND_HALF_UP` is bounded in $[-\frac{\text{tick}}{2}, +\frac{\text{tick}}{2}]$, the difference between upper and lower offsets is bounded by $\text{tick}$. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain2_limit_prices_all_boards_and_symmetry`).

### Invariant 2.3 — 2% Continuous-Auction Price Cage Bounds

- **Formal Specification**: Given positive benchmark $b$ (`ask1 -> bid1 -> last -> ref_price` for BUY; `bid1 -> ask1 -> last -> ref_price` for SELL) and `strict=True, is_call_auction=False`:
  - BUY accepted $\iff p \le \tau(\max(1.02 b, b + 10 \cdot \text{tick}))$.
  - SELL accepted $\iff p \ge \max(\text{tick}, \tau(\min(0.98 b, b - 10 \cdot \text{tick})))$.
  - `is_call_auction=True` unconditionally exempts the cage.
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain2_price_cage_2pct_bounds`).

### Invariant 2.4 — 5-Level Order Book VWAP Convex Hull & Quantity Conservation

- **Formal Specification**: For any order `(side, qty > 0)` matched by `match_order_book`:
  1. **Quantity conservation**: $\text{filled\_qty} + \text{remaining\_qty} = \text{qty}$ and $\sum_{\ell \in \text{consumed}} \ell.\text{qty} = \text{filled\_qty}$.
  2. **Convex hull**: If $\text{filled\_qty} > 0$, then $\min_\ell \ell.\text{price} \le \text{vwap} \le \max_\ell \ell.\text{price}$.
  3. **Limit respect**: For limit orders with `filled_qty > 0`, BUY satisfies $\text{vwap} \le p_{\text{limit}}$ and SELL satisfies $\text{vwap} \ge p_{\text{limit}}$.
- **Proof**: Each consumed level has tick-aligned price $p_\ell = \tau(p_\ell)$ and positive weight $w_\ell = \ell.\text{qty} / \text{filled\_qty}$ with $\sum w_\ell = 1$. Thus $p_{\min} \le \sum w_\ell p_\ell \le p_{\max}$. By Invariant 2.1 (monotonicity + idempotence of $\tau$), $p_{\min} = \tau(p_{\min}) \le \tau(\sum w_\ell p_\ell) = \text{vwap} \le \tau(p_{\max}) = p_{\max}$. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain2_order_book_vwap_convex_hull_and_conservation`).

### Invariant 2.5 — Fee Algebra & ETF Stamp-Duty Exemption

- **Formal Specification**: For all `amount` $A \in \mathbb{R}$ and non-negative rates:
  1. $A \le 0 \implies \text{total} = 0$.
  2. Non-negativity: $\text{commission}, \text{transfer\_fee}, \text{stamp\_duty}, \text{total} \ge 0$.
  3. Additivity: $\text{total} = \text{round}(\text{commission} + \text{transfer\_fee} + \text{stamp\_duty}, 2)$.
  4. Monotonicity: $A_1 \le A_2 \implies \text{total}(A_1) \le \text{total}(A_2)$.
  5. ETF / BUY exemption: $(\text{side} = \text{BUY} \lor \text{is\_etf}(\text{code})) \implies \text{stamp\_duty} = 0.0$.
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain2_fee_algebra_and_etf_zero_stamp_duty`).

---

## Domain 3: Causal / Point-in-Time (PIT) Non-Interference & Blind Isolation

**Scope**: `app/core/sim_clock.py`, `docs/CONTRACT.md §4.13`, `app/plugins/sim/dojo.py`.

### Invariant 3.1 — SQLite Time-Veil Non-Interference Across All 15 Veiled Table Categories (21 Tables)

- **Formal Specification**: Let $D_1, D_2$ be two SQLite database states over any of the 5 whitelisted databases (`track_pool.db`, `amv_board.db`, `ths_index.db`, `news.db`, `buy_signal.db`) that are identical on all rows with timestamp/date $\le W$ (where $W = W_{\text{daily}}$ for daily tables and $W = \text{stream\_ts}$ for stream tables), and arbitrarily different (mutated values, extra rows) strictly after $W$ (and arbitrary everywhere for `buy_signal.db`). Then under `apply_sqlite_time_veil(conn, db_name, ctx)` with `ctx.mode == "replay"`, for every veiled table $T$:
  $$\text{Query}(D_1, T) \equiv \text{Query}(D_2, T) \quad \text{(bit-identical)}$$
- **Proof**: SQLite resolves unqualified table names in `temp` schema before `main` schema. `apply_sqlite_time_veil` creates `TEMP VIEW temp."T" AS SELECT * FROM main."T" WHERE pred(row, W)` where `pred` evaluates strictly to `False` for every row with date/ts $> W$ (and `1=0` for all tables in `buy_signal.db`). Hence the projection of $D_1$ and $D_2$ through `temp."T"` depends solely on rows satisfying `pred`, which are identical in $D_1$ and $D_2$. $\blacksquare$
- **Status**: **PROVED & ORACLE-VERIFIED** across all 21 tables / 5 DBs (`test_domain3_pit_non_interference_all_15_veiled_tables`).

### Invariant 3.2 — ContextVar Scoping & Cache-Scope Disjointness

- **Formal Specification**:
  1. `use_sim_context(ctx)` restores the prior `SimContext` unconditionally upon exit (even on exception).
  2. $\text{cache\_scope}(\text{live}) = \text{"live"} \neq \text{cache\_scope}(\text{replay}, \cdot)$, and `reveal=False` vs `reveal=True` produce distinct cache keys.
- **Status**: **PROVED & VERIFIED** (`test_domain3_sim_context_and_cache_scope_isolation`).

### Invariant 3.3 — Blind-Mode Bijection & Zero Information Leakage

- **Formal Specification**:
  1. `_synth_day_str(i)` and `_synth_day8(i)` are strictly increasing injections on $i \in \mathbb{Z}_{\ge 0}$ (bijections onto their image).
  2. When `blind=True` and `revealed=False`, `build_dojo_view()` emits zero occurrences of real `ts_code`, stock `name`, real `trade_date`, `sector_code`, or `sector_name` anywhere in the serialized JSON payload.
- **Status**: **PROVED & VERIFIED** (`test_domain3_blind_mode_bijection_and_zero_leakage`).

---

## Domain 4: Numerical & Statistical Invariants

**Scope**: `app/lib/amv_contrib.py`, `app/lib/panel_scores.py`, `app/lib/amv_regime.py`, `app/plugins/daxiao/calc.py`, `app/lib/indicators.py`.

### Invariant 4.1 — Exact 5-Factor AMV Conservation & Multi-Day Telescoping

- **Formal Specification**:
  1. Single stock (`amv_contrib.parts`): For all $x_0, x_1 \ge 0$ and arbitrary $a_0, a_1, sh_0, sh_1$:
     $$\text{px} + \text{sh} + \text{act} + \text{new} + \text{susp} = x_1 - x_0$$
  2. Multi-day board (`amv_contrib.board_parts`): Across trading days $d_0 < d_1 < \dots < d_k$ with market totals $T_0, T_k > 0$:
     $$\text{cover} = \sum_{f \in \text{PART\_KEYS}} \text{part}_f + \text{den} = \left(\frac{\sum x_{d_k}}{T_k} - \frac{\sum x_{d_0}}{T_0}\right) \times 1000 = \text{total}$$
- **Algebraic Proof**:
  - When $x_0, x_1 > 0$: $(x_1 - x_0 r_a) + x_0(r_{sh} - 1) + x_0(r_a - r_{sh}) + 0 + 0 = x_1 - x_0$. Boundary branches ($x_0 \le 0$ or $x_1 \le 0$) directly return $x_1$, $-x_0$, or $0$.
  - Summing over consecutive days $i = 0 \dots k-1$ telescopes $\sum_{i=0}^{k-1} (x_{i+1} - x_i) = x_k - x_0$. Dividing by $T_k$ and adding $\text{den} = -s_0 \frac{T_k/T_0 - 1}{T_k} = \frac{s_0}{T_k} - \frac{s_0}{T_0}$ gives $\frac{s_k - s_0}{T_k} + \frac{s_0}{T_k} - \frac{s_0}{T_0} = \frac{s_k}{T_k} - \frac{s_0}{T_0}$. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain4_amv_contrib_exact_conservation_and_telescoping`).

### Invariant 4.2 — Cross-Sectional Score Permutation Invariance, Tie Fairness & $[0, 100]$ Boundedness

- **Formal Specification**: For finite non-zero inputs in `panel_scores.score_map` and `rank_trail`:
  1. **Permutation invariance**: Reordering keys in `amv_by_date[d]` or `codes` leaves every stock's `score` and `rank_trail` unchanged.
  2. **Tie fairness**: Stocks with identical $\Delta \text{share}$ across all active windows receive identical `score` via average-rank assignment $\bar{r} = \frac{i + j - 1}{2}$.
  3. **Boundedness**: $0.0 \le \text{score} \le 100.0$.
- **Proof**: For $m > 1$, $0 \le \bar{r} \le m - 1 \implies p = (1 - \bar{r}/(m-1))\cdot 100 \in [0, 100]$. Weighted average over positive weights preserves $[0, 100]$ and depends only on the multiset of values, not insertion order. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain4_panel_scores_permutation_tie_and_bounds`).

### Invariant 4.3 — NaN / Inf Freedom & Rank Integrity in `panel_scores`

- **Formal Specification**: Non-finite (`NaN`/`Inf`) AMV inputs must be excluded from ranking and must never pollute finite stocks' ranks or receive a finite score.
- **Status**: **FIXED & VERIFIED** (see **Counterexample #4** below).

### Invariant 4.4 — AMV Regime State-Machine Equivalence

- **Formal Specification**: For any sequence `vals` (including `None` gaps), `stock_state(vals)` equals the last non-`None` entry of `stock_state_series(vals)`; all outputs lie in $\{ \text{None}, \text{多}, \text{偏多}, \text{空}, \text{偏空} \}$; every switch record in `compute_regime` satisfies `state[sw["i"]] == sw["dir"]` and `delay_any, delay_track >= 0`.
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain4_amv_regime_state_consistency`).

### Invariant 4.5 — `daxiao` & `kline` Indicator Boundedness & Convexity

- **Formal Specification**:
  1. For valid domain inputs ($\text{pe\_pct}, \text{pb\_pct} \in [0, 100]$), all `daxiao.calc` scoring functions return values in $[0, 100]$ and propagate `None` without fabricating defaults.
  2. `indicators.yellow_white_lines(closes)`: `white[i]` and `yellow[i]` (for $i \ge 113$) lie in $[\min(\text{closes}), \max(\text{closes})]$; `yellow[i] is None` for $i < 113$; constant series $c$ is a fixed point.
- **Proof**: Both EMA ($\alpha \in (0, 1)$) and SMA are convex combinations of input terms, so they preserve $[\min, \max]$ and fix constant sequences. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain4_daxiao_and_kline_indicators_bounds`).

---

## Domain 5: Plugin Bus DAG & Sandbox Security Invariants

**Scope**: `app/core/contract.py`, `app/core/manifest.py`, `app/core/context.py`, `app/plugins/review/render.py`, `app/plugins/review/paper_css.py`, `app/plugins/concept/source.py`.

### Invariant 5.1 — Plugin Bus DAG Topological Soundness, Cycle Completeness, Capability Uniqueness & Determinism

- **Formal Specification**: For any set of manifests $M$ with unique IDs, let $(O, E) = \text{resolve\_plugin\_order}(M)$. Then:
  1. **Partition**: $\text{ids}(O) \cap \text{keys}(E) = \emptyset$ and $\text{ids}(O) \cup \text{keys}(E) = \text{ids}(M)$.
  2. **Topological soundness**: $\forall m \in O,\ \forall d \in m.\text{depends}:\ d \in O \land \text{pos}_O(d) < \text{pos}_O(m)$.
  3. **Cycle completeness**: Every node on a directed cycle or transitively depending on a cycle (or failed/missing node) is in $E$.
  4. **Capability uniqueness**: No two plugins in $O$ declare the same `provides` capability.
  5. **Provider-before-domain**: Among root nodes (indegree 0), all `kind == "provider"` plugins strictly precede `domain`/`extension` plugins.
  6. **Determinism**: $(O, E)$ is invariant under arbitrary permutations of input list $M$.
- **Proof**: Capability deduplication sorts $M$ by `id` first (deterministic). Fixed-point error propagation removes all nodes missing a dep or depending on an errored node. Kahn's algorithm on the remaining subgraph maintains a ready queue sorted by `(0 if kind == "provider" else 1, id)`, which is deterministic, pops every node only after all predecessors have been emitted (topological soundness), and leaves exactly the nodes in or downstream of cycles unemitted (cycle completeness). $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain5_plugin_bus_dag_randomized_fuzz`).

### Invariant 5.2 — Sandbox Path-Traversal Containment & SVG Sanitization

- **Formal Specification**:
  1. `PluginContext._resolve_data_file(rel_path)` rejects empty strings, NUL bytes, absolute paths, and any path whose resolved target is not strictly inside `self.data_dir.resolve()`.
  2. `review.render._safe_svg_path`, `review.paper_css._inline_svg_paper`, and `concept.source.load_detail` reject path traversal (`..`, absolute paths, NUL bytes) and strip active `<script>` / `on*=` payloads before HTML embedding.
- **Status (`PluginContext._resolve_data_file`, `concept.load_detail`)**: **PROVED & FUZZ-VERIFIED** (`test_domain5_path_traversal_containment`).
- **Status (`review._safe_svg_path` & `review._inline_svg_paper`)**: **FIXED & VERIFIED** (see **Counterexample #5** below).

### Invariant 5.3 — Recursive Secret Redaction Completeness (`scrub`)

- **Formal Specification**: For any finite tree of nested `dict`, `list`, and `tuple` values, every dict entry whose key matches `SENSITIVE_KEY_RE` at any depth is replaced by `"***"` in `scrub(value)`.
- **Proof**: Structural induction on container nesting depth in `app/core/manifest.py::scrub`. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain5_scrub_recursive_secret_redaction`).

---

## Domain 6: Theme System Invariants

**Scope**: `themes/packs/*`, `themes/tools/validate_theme.py`.

### Invariant 6.1 — Official Theme Packs WCAG AA & A-Share Red-Up / Green-Down Semantics

- **Formal Specification**: Every official theme pack in `themes/packs/` (`dark`, `eyecare`, `galaxy`, `light`) satisfies:
  1. Strict schema & safety validation (`validate_pack_dir(..., strict=True)` passes with 0 errors and 0 warnings).
  2. WCAG 2.1 AA contrast: $\text{CR}(\text{--fg}, \text{--card}) \ge 4.5$ and $\text{CR}(\text{--fg}, \text{--bg}) \ge 4.5$.
  3. A-share red-up / green-down: `--up` has $R > G + 35 \land R > B + 35$; `--down` has $G > R + 15$.
  4. Performance guard: `--card-blur == "none"`.
- **Status**: **VERIFIED** (`test_domain6_official_theme_packs_wcag_aa_and_ashare_semantics`).

### Invariant 6.2 — WCAG Contrast Ratio Algebra

- **Formal Specification**: For all 6-digit hex colors $c_1, c_2$:
  1. $\text{CR}(c_1, c_1) = 1.0$.
  2. $\text{CR}(c_1, c_2) = \text{CR}(c_2, c_1) \in [1.0, 21.0]$, with $\text{CR}(\text{\#000000}, \text{\#ffffff}) = 21.0$.
  3. `_pick_on_color(c)` always chooses the higher-contrast foreground from `{"#0b111c", "#ffffff"}`, guaranteeing $\text{CR}(c, \text{\_pick\_on\_color}(c)) \ge 4.0$.
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain6_contrast_ratio_algebra_and_pick_on_color`).

---

## Counterexamples Found (All 5 Fixed & Verified in Wave 2B)

Every counterexample below is verified by a deterministic passing regression test in `app/tests/test_invariants_formal.py` (0 xfailed).

### COUNTEREXAMPLE #1 — `PaperOrderService.place()` Market BUY Negative-Cash Overdraft
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 1, Invariant 1.2 (`cash >= 0`).
- **Location**: `app/plugins/paper/orders.py` lines 425–439 & 458–506.
- **Minimal Reproducing Input**:
  - `PaperBroker(state_dir=td, initial_cash=1005.0)`
  - `quote = {"last": 10.0, "asks": [{"price": 10.20, "vol": 10}], "bids": [{"price": 9.99, "vol": 10}], "fresh": True}`
  - `svc.place("000001.SZ", "buy", 100, order_type="market", quote=quote)`
- **Actual**: Order fills at `ask1 = 10.20`, deducting `1020.11` from cash; `acct["cash"] == -15.11 < 0`.
- **Expected**: Re-validate `filled_price * filled_qty + fee <= available_cash - pending_fees` after `match_order_book` (or pre-check against `ask1..ask5` / `limit_up`), rejecting with `PaperOrderError(..., "no_cash")` instead of overdrawing cash.
- **Tracked Test**: `test_domain1_ce1_paper_market_buy_negative_cash`.

### COUNTEREXAMPLE #2 — `PaperBroker.cancel(retry_market=True, bar=...)` Trade-Log / Account-Ledger Desync
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 1, Invariant 1.5 (Trade-Log / Ledger Reconciliation).
- **Location**: `app/plugins/paper/broker.py` lines 358–369 vs `app/plugins/paper/broker_acct.py` line 161.
- **Minimal Reproducing Input**:
  - `r = b.order("000001.SZ", 100, 10.0, side="buy", order_type="limit", bar=None)` (`status="REPORTED"`)
  - `b.cancel(r["order_id"], retry_market=True, bar={"open": 10.5, "high": 10.6, "low": 10.4, "close": 10.5})`
- **Actual**: `paper_trades.json` records `status="CANCELLED"`, `filled_qty=100`, `filled_price=10.5`, `simulation.fill=True`, while `paper_account.json` remains untouched (`cash=10000.0`, `positions={}`), because `_bookkeeping_locked` returns immediately when `status not in ("FILLED", "PARTIAL")`.
- **Expected**: Either mark `status="FILLED"` when `retry_market` fills on `bar` so `_bookkeeping_locked` books the fill, or keep `filled_qty=0` if the order is `CANCELLED`.
- **Tracked Test**: `test_domain1_ce2_paper_cancel_retry_market_desync`.

### COUNTEREXAMPLE #3 — `PaperOrderService.available_qty()` T+1 Bypass Under Injected Clock
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 1, Invariant 1.3 (T+1 Sellability Discipline).
- **Location**: `app/plugins/paper/orders.py` lines 243–266 (`bought_today()` compares `created_at` against wall-clock `_today8()` instead of `broker.clock()` or `pos["today_bought"]`); also `app/plugins/paper/broker_acct.py` lines 57–65 (`roll_day(date=...)` accepts `date` parameter but ignores it).
- **Minimal Reproducing Input**:
  - `b = PaperBroker(state_dir=td, initial_cash=100000.0, clock=lambda: 1736044200.0)` (2025-01-05)
  - `svc = PaperOrderService(broker=b, state_dir=td, session_ok=lambda: True)`
  - `svc.place("000001.SZ", "buy", 100, order_type="limit", price=10.0, quote=...)`
  - `svc.available_qty("000001.SZ")`
- **Actual**: Ledger records `pos["today_bought"] == 100` (`pos["available_qty"] == 0`), yet `svc.available_qty("000001.SZ") == 100`, allowing immediate T+0 sale of a non-ETF stock.
- **Expected**: `svc.available_qty("000001.SZ") == 0` on T+0 (use `pos["today_bought"]` from the authoritative ledger or `broker._now_str()[:10]`).
- **Tracked Test**: `test_domain1_ce3_paper_t1_injected_clock_bypass`.

### COUNTEREXAMPLE #4 — `panel_scores.score_map` & `rank_trail` NaN Poisoning (NaN Ranked #1 / Score 100.0)
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 4, Invariant 4.3 (NaN/Inf-Freedom & Rank Integrity).
- **Location**: `app/lib/panel_scores.py` lines 70–71 (`score_map`) and lines 160–162 (`rank_trail`).
- **Minimal Reproducing Input**:
  - `dates = ["2026-01-02", "2026-01-01"]`, `totals = {"2026-01-02": 1000.0, "2026-01-01": 1000.0}`
  - `amv["2026-01-02"] = {"S0": float("nan"), "S1": 11.0, ..., "S11": 21.0}`, `amv["2026-01-01"] = {all: 10.0}`
- **Actual**: `if v` is truthy for `NaN`; Timsort places `-nan` at index 0, awarding `S0` `{"score": 100.0, "mkt_rank": 1}` (and `sec_rank: 1` in `rank_trail`), shifting every valid stock down by 1 rank.
- **Expected**: Filter with `v is not None and math.isfinite(v) and v != 0` so non-finite values are excluded from ranking.
- **Tracked Test**: `test_domain4_ce4_panel_scores_nan_poisoning`.

### COUNTEREXAMPLE #5 — `review` SVG Guard: Unsanitized `<script>` in `_inline_svg_paper` & NUL Byte Accepted in `_safe_svg_path`
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 5, Invariant 5.2 (Sandbox Path-Traversal Containment & SVG Sanitization).
- **Location**: `app/plugins/review/render.py` lines 119–130 (`_safe_svg_path`) and `app/plugins/review/paper_css.py` lines 537–561 (`_inline_svg_paper`).
- **Minimal Reproducing Input**:
  1. `review.render._safe_svg_path("C:/tmp", "a\x00.svg")`
  2. `review.paper_css._inline_svg_paper('<img src="evil.svg">', td)` where `evil.svg` contains `<svg><script>alert(1)</script></svg>`
- **Actual**:
  1. `_safe_svg_path` returns `'C:\\tmp\\a\x00.svg'` instead of `None`.
  2. `_inline_svg_paper` embeds raw `<svg><script>alert(1)</script></svg>` without calling `_sanitize_html` (unlike `review.render._inline_svg`).
- **Expected**:
  1. `_safe_svg_path` rejects `"\x00" in src` and returns `None`.
  2. `_inline_svg_paper` sanitizes embedded SVG content via `_sanitize_html` (or shared sanitizer) before returning HTML.
- **Tracked Test**: `test_domain5_ce5_review_svg_paper_xss_and_nul`.

---

## Domain 7: Sim Replay / Dojo PIT Boundary & Corporate Action Conservation

**Scope**: `app/core/sim_clock.py`, `app/core/trade_clock.py`, `app/plugins/sim/matching.py`, `app/plugins/sim/dojo.py`.

### Invariant 7.1 — Exact Trading-Session & `daily_watermark` Boundary Transitions

- **Formal Specification**: For any A-share trading day $D$ with immediately preceding trading day $D_{\text{prev}} < D$, and replay timestamp $T \in \{\text{09:24:59}, \text{09:25:00}, \text{09:30:00}, \text{11:30:00}, \text{13:00:00}, \text{14:59:59}, \text{15:00:00}\}$:
  1. `daily_watermark(D, T) == D_prev` for all $T < \text{15:00:00}$, and `daily_watermark(D, T) == D` for all $T \ge \text{15:00:00}$.
  2. `market_phase` transitions strictly at `09:25` (`pre_open` $\to$ `intraday`) and `15:00` (`intraday` $\to$ `post_close`); non-trading days always yield `non_trading` and watermark $D_{\text{prev}}$.
  3. `stream_ts(D, T)` is strictly increasing in $T$.
- **Proof**: `trade_clock.expected_data_date8` compares `(cur.hour, cur.minute) >= (15, 0)` on trading days, yielding $D$ iff $T \ge \text{15:00:00}$ and `prev_trading_date(D)` otherwise. `stream_ts` converts $(D, T)$ in `TZ_SHANGHAI` (fixed UTC+8, no DST) to Unix epoch seconds, which is strictly monotone. $\blacksquare$
- **Status**: **PROVED & VERIFIED** (`test_domain7_timestamp_and_daily_watermark_boundaries`).

### Invariant 7.2 — Multi-Day Corporate Action Conservation & Idempotence

- **Formal Specification**: Across arbitrary sequences of `roll_to_date(state, d_k, corp_actions=...)` with multiplier $m > 0$ and cash dividend $c \ge 0$ (including $c = 0$, fractional $m$, and zero-position tickers):
  1. **Zero-position immunity**: Corporate actions on tickers not held (`qty == 0`) mutate neither cash nor positions.
  2. **Idempotence**: Re-applying an already-settled `(ts_code, event_date)` key is a strict no-op (`applied_corp_actions` guard).
  3. **Bounded equity/ledger conservation**: For integer-preserving splits $q \cdot m \in \mathbb{Z}$, $|(C_t + B_t) - (C_0 + R_t)| \le \varepsilon_{\text{round}}$; for fractional splits, truncation loss is bounded by one post-split share cost.
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain7_corp_action_conservation_and_idempotence_fuzz`).

### Invariant 7.3 — Blind-Mode Zero-Leakage Across `dojo/view`, `dojo/kline`, `dojo/intraday` (Including Active Orders)

- **Formal Specification**: While `blind=True` and `revealed=False`, serialized payloads of `build_dojo_view`, `build_dojo_kline` (`d`/`w`/`m5`), and `build_dojo_intraday` — both before and after placing orders — must contain zero occurrences of real `ts_code`, 6-digit code, real stock `name`, real `trade_date` (`YYYYMMDD` or `YYYY-MM-DD`), `sector_code`, or `sector_name`.
- **Status (read-only paths)**: **VERIFIED** (`test_domain7_dojo_blind_kline_intraday_view_zero_leak`).
- **Status (with pending orders)**: **FIXED & VERIFIED** (`test_domain7_ce6_dojo_blind_pending_order_id_date_leak`).

---

## Domain 8: Pluggable Quotes/Feed Security & Global Symbol Algebra

**Scope**: `app/core/quotes.py`, `app/core/quotes_protocol.py`, `app/core/live_quotes.py`, `app/core/amvlive.py`.

### Invariant 8.1 — `HIST_ALLOWED_METHODS` Strict RPC Whitelist Enforcement

- **Formal Specification**: `quotes.hist_call(fn_name, ...)` raises `PermissionError` for every `fn_name` whose stripped form is not an exact member of `HIST_ALLOWED_METHODS` (rejecting live RPCs like `quotes.get_depth`/`minutes.today`, uppercase variants, dunder names, empty/None, and NUL/injection strings).
- **Proof**: `hist_call` checks `str(fn_name or "").strip() not in HIST_ALLOWED_METHODS` against an immutable `frozenset` before delegating to `_provider().hist_call`. $\blacksquare$
- **Status**: **PROVED & FUZZ-VERIFIED** (`test_domain8_hist_allowed_methods_whitelist_fuzz`).

### Invariant 8.2 — Global Symbol Algebra (`normalize`, `to_ts_code`, `resolve_global_index`)

- **Formal Specification**:
  1. `normalize(code)` returns a canonical 8-character lowercase A-share/index code matching `^(sh|sz|bj)\d{6}$` or `None` (mapping `920xxx`, `4xxxxx`, `8xxxxx` to `bj`).
  2. `to_ts_code(code)` returns `^\d{6}\.(SH|SZ|BJ)$` iff `normalize(code)` is valid, else `None`.
  3. `resolve_global_index(code)` decodes URL-encoded `%5E`/`%3D`, pads 4-digit HK codes (`0700.HK` $\to$ `00700.HK`), routes `08xxx` to GEM (`market=48`) and other HK stocks to mainboard (`market=31`), and returns `None` on empty/NaN/NUL/unicode invalid inputs.
- **Status (`resolve_global_index` & valid A-share inputs)**: **VERIFIED** (`test_domain8_global_symbol_algebra_valid_cases`).
- **Status (`normalize` / `to_ts_code` prefix validation)**: **FIXED & VERIFIED** (`test_domain8_ce7_quotes_normalize_unvalidated_prefix`).

### Invariant 8.3 — Replay Fail-Closed Isolation Across All Pluggable Facades

- **Formal Specification**: Whenever `sim_clock.is_replay()` is `True` and no `sim.quotes`/`sim.amv_live` hook overrides the response, every live facade entrypoint in `app/core/quotes.py`, `app/core/live_quotes.py`, and `app/core/amvlive.py` returns a safe empty/sealed default with **zero** calls to the underlying live provider.
- **Status**: **PROVED & SPY-VERIFIED** (`test_domain8_replay_fail_closed_all_facades`).

---

## Domain 9: Core HTTP Security & Control-Plane Isolation

**Scope**: `app/core/main.py`, `app/core/themes.py`.

### Invariant 9.1 — CSRF `Origin` / `Referer` Guard Completeness

- **Formal Specification**: Every state-mutating HTTP request (`POST`, `PUT`, `DELETE`, `PATCH`) carrying an `Origin` or `Referer` header whose parsed hostname is not in `{"localhost", "127.0.0.1", "::1", "testserver"}` (including `null` or schemeless values where `hostname is None`) must be rejected with HTTP `403`.
- **Status (`Origin` & schemed `Referer`)**: **VERIFIED** (`test_domain9_csrf_origin_and_sim_blocked_paths`).
- **Status (schemeless / `null` `Referer`)**: **FIXED & VERIFIED** (`test_domain9_ce8_csrf_schemeless_null_referer_bypass`).

### Invariant 9.2 — Static Plugin & Theme Pack Asset Containment

- **Formal Specification**:
  1. `GET /plugins/{plugin_id}/{asset_path:path}` must only serve files strictly inside `<plugin_dir>/frontend/`, `<plugin_dir>/assets/`, or the exact `manifest.frontend.module` file; backend Python sources and `plugin.json` must always return `404` regardless of `%2e%2e` or backslash encoding.
  2. `GET /themes/{pack_id}/{asset_path:path}` must reject `..`, NUL bytes, drive letters, and non-whitelisted files with `404`.
- **Status (`theme_pack_asset`)**: **VERIFIED** (`test_domain9_csrf_origin_and_sim_blocked_paths`).
- **Status (`plugin_asset`)**: **FIXED & VERIFIED** (`test_domain9_ce9_plugin_asset_intra_plugin_traversal`).

### Invariant 9.3 — Replay Control-Plane Blocking

- **Formal Specification**: Under replay (`x-sim-date` / `x-sim-session`), all control-plane and disk-mutating core endpoints (including trailing-slash variants and theme import/delete routes) must fail-closed with HTTP `409 sim_read_only` (or `404` for malformed paths like `//api/...`, `/API/...`).
- **Status (`_SIM_BLOCKED_CONTROL_PATHS`)**: **VERIFIED** (`test_domain9_csrf_origin_and_sim_blocked_paths`).
- **Status (`/api/themes/import`, `DELETE /api/themes/{pack_id}`)**: **FIXED & VERIFIED** (`test_domain9_ce10_themes_write_missing_replay_guard`).

---

## Domain 10: Domain Plugin Numerical & XSS Robustness

**Scope**: `app/lib/indicators.py`, `app/plugins/daxiao/calc.py`, `app/plugins/kline/intraday.py`, `app/plugins/concept/render.py`, `app/plugins/review/render.py`, `app/plugins/news/cleaning.py`.

### Invariant 10.1 — Numerical Safety Under Zero / Negative / NaN / Inf Prices

- **Formal Specification**: Domain numerical kernels (`daxiao.calc`, `indicators.yellow_white_lines`/`ma_series`, `kline.intraday._intraday_points`) must never raise `ZeroDivisionError`, `ValueError`, or `OverflowError` on zero, negative, `NaN`, or `Inf` inputs, and must never emit non-finite `NaN`/`Inf` values into JSON payloads or permanently poison rolling windows after a non-finite outlier exits.
- **Status (zero/negative baseline)**: **VERIFIED** (`test_domain10_valid_numerical_and_news_cleaning`).
- **Status (NaN/Inf & `build_branch1` zero[-21])**: **FIXED & VERIFIED** (`test_domain10_ce11_numerical_nan_inf_zero_crashes`).

### Invariant 10.2 — HTML / Markdown XSS Sanitizer Completeness

- **Formal Specification**: HTML sanitizers in `concept.render.md_to_html` and `review.render._sanitize_html` must strip/neutralize active script execution vectors including mixed-case `<ScRiPt>`, slash-separated event handlers (`<svg/onload=...>`, `<img/src=x/onerror=...>`) , `data:text/html` URIs, HTML-entity encoded `javascript:` URIs, and nested tag reassembly (`<scr<iframe/>ipt>`).
- **Status (`news.cleaning` robustness)**: **VERIFIED** (`test_domain10_valid_numerical_and_news_cleaning`).
- **Status (`concept` & `review` sanitizers)**: **FIXED & VERIFIED** (`test_domain10_ce12_xss_sanitizer_bypasses`).

---

## Round 2 Counterexamples (CE #6–#12 — All 7 Fixed & Verified in Wave G3)

### COUNTEREXAMPLE #6 — Blind Dojo Real `trade_date` Leakage via `pending_orders[].order_id`
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 7, Invariant 7.3 (Blind-Mode Zero-Leakage).
- **Location**: `app/plugins/sim/dojo.py` line 967 (`oid = f"dord_{cur_date}_{uuid.uuid4().hex[:8]}"`) and line 408 (`_scale_pending_orders_view`).
- **Minimal Reproducing Input**:
  - Create a blind dojo session on `trade_date="20260106"` (`blind=True, revealed=False`).
  - Call `dojo.place_dojo_order(uid, store, md, {"side": "BUY", "order_type": "limit", "qty": 100, "price": 95.0})` (produces `PENDING` order).
  - Call `dojo.build_dojo_view(state, store, md)`.
- **Actual**: `view["pending_orders"][0]["order_id"] == "dord_20260106_<hex>"`, leaking the real trade date `20260106` into the blind payload despite `trade_date` being masked to `"20200102"`.
- **Expected**: Generate blind-safe opaque order IDs (e.g. `f"dord_{uuid.uuid4().hex[:12]}"` without embedding `cur_date`) or redact `order_id` in `_scale_pending_orders_view`.
- **Tracked Test**: `test_domain7_ce6_dojo_blind_pending_order_id_date_leak`.

### COUNTEREXAMPLE #7 — `quotes.normalize()` & `to_ts_code()` Unvalidated `sh`/`sz`/`bj` Prefix Pass-Through
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 8, Invariant 8.2 (Global Symbol Algebra).
- **Location**: `app/core/quotes.py` lines 60–61 (`if low[:2] in ("sh", "sz", "bj") and len(low) >= 8: return low`).
- **Minimal Reproducing Input**:
  - `quotes.normalize("shabcdef")`, `quotes.normalize("sh000001;DROP")`, `quotes.normalize("sh000001\x00x")`, `quotes.normalize("sh123456789")`.
- **Actual**: Returns `"shabcdef"`, `"sh000001;drop"`, `"sh000001\x00x"`, `"sh123456789"`; `to_ts_code("sh000001\x00x")` returns `"000001\x00x.SH"`.
- **Expected**: Require `len(low) == 8 and low[2:].isdigit()` for `sh`/`sz`/`bj` prefixed inputs, returning `None` otherwise.
- **Tracked Test**: `test_domain8_ce7_quotes_normalize_unvalidated_prefix`.

### COUNTEREXAMPLE #8 — `_csrf_origin_guard` Bypass via Schemeless or `null` `Referer` Header
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 9, Invariant 9.1 (CSRF Origin/Referer Guard Completeness).
- **Location**: `app/core/main.py` lines 194–196 (`if (host := urlparse(referer).hostname) is not None and host not in allowed:`).
- **Minimal Reproducing Input**:
  - `POST /api/notify/test` with header `Referer: null` or `Referer: evil.com/attack` or `Referer: javascript:alert(1)` (no `Origin` header).
- **Actual**: `urlparse(referer).hostname` is `None`, so the guard skips rejection and the request reaches the endpoint (HTTP 400 instead of 403).
- **Expected**: Reject any non-empty `Referer` whose `urlparse(referer).hostname not in allowed` (matching `Origin` guard semantics).
- **Tracked Test**: `test_domain9_ce8_csrf_schemeless_null_referer_bypass`.

### COUNTEREXAMPLE #9 — `plugin_asset()` Intra-Plugin Source Leak via `frontend/%2e%2e/` & `frontend/..\` Traversal
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 9, Invariant 9.2 (Static Plugin Asset Containment).
- **Location**: `app/core/main.py` lines 448–458 (`plugin_asset`).
- **Minimal Reproducing Input**:
  - `GET /plugins/kline/frontend/%2e%2e/backend.py`
  - `GET /plugins/kline/frontend/%2e%2e/plugin.json`
  - `GET /plugins/kline/frontend/..\plugin.json`
- **Actual**: Returns HTTP `200` with full backend Python source code (`backend.py`, 4608 bytes) and `plugin.json` (1104 bytes), because `asset_path.startswith(ASSET_PREFIXES)` checks the unnormalized path before `.resolve()`, and containment checks `plugin_root` instead of the allowed `frontend/` or `assets/` subdirectories.
- **Expected**: Reject `".."` / `"\\"` / `"\x00"` in `asset_path` and verify `target` is either the exact `frontend.module` file or strictly inside `(base / "frontend").resolve()` / `(base / "assets").resolve()`.
- **Tracked Test**: `test_domain9_ce9_plugin_asset_intra_plugin_traversal`.

### COUNTEREXAMPLE #10 — `/api/themes/import` & `DELETE /api/themes/{pack_id}` Missing Replay Read-Only Guard
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 9, Invariant 9.3 (Replay Control-Plane Blocking).
- **Location**: `app/core/main.py` lines 23–27 (`_SIM_BLOCKED_CONTROL_PATHS`) and lines 251–259 (`import_theme_pack`, `delete_theme_pack`).
- **Minimal Reproducing Input**:
  - `POST /api/themes/import` with header `x-sim-date: 20260105`
  - `DELETE /api/themes/custom-probe` with header `x-sim-date: 20260105`
- **Actual**: Both requests bypass replay protection and execute disk-mutating theme handlers (returning HTTP 400 / 404 instead of 409 `sim_read_only`).
- **Expected**: Gate both endpoints with `if sim_clock.is_replay(): return _sim_ro_resp(...)` (or block in `_sim_clock_middleware`).
- **Tracked Test**: `test_domain9_ce10_themes_write_missing_replay_guard`.

### COUNTEREXAMPLE #11 — Domain 10 Numerical Crashes & Permanent NaN Poisoning (`daxiao.calc`, `indicators`, `kline.intraday`)
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 10, Invariant 10.1 (Numerical Safety Under Zero/Negative/NaN/Inf).
- **Location**:
  - `app/plugins/daxiao/calc.py` lines 20–24 (`temp_of`), line 15 (`clamp`), line 167 (`build_branch1`).
  - `app/lib/indicators.py` lines 50–54 (`ma_series`).
  - `app/plugins/kline/intraday.py` lines 88–92 (`_intraday_points`).
- **Minimal Reproducing Input**:
  1. `daxiao.calc.temp_of(float("nan"), 50.0, 50.0)` $\to$ `ValueError: cannot convert float NaN to integer`; `temp_of(float("inf"), 50.0, 50.0)` $\to$ `OverflowError`.
  2. `daxiao.calc.build_branch1(dates, closes, amounts, pe_pairs)` with `closes[-21] = 0.0` $\to$ `ZeroDivisionError`.
  3. `indicators.ma_series([10.0]*14 + [float("inf")] + [10.0]*20, 14)` $\to$ `ma[-1]` is `nan` (permanent `inf - inf` sliding-window corruption).
  4. `kline.intraday._intraday_points([{"t": "20260105 09:31", "c": float("nan"), "v": 100, "amount": 1000}], slots, 10.0)` $\to$ emits `close: nan`.
- **Expected**: Guard all float inputs with `math.isfinite`, guard `closes[-21] > 0`, avoid `inf - inf` sliding-sum corruption, and filter non-finite bars in `_intraday_points`.
- **Tracked Test**: `test_domain10_ce11_numerical_nan_inf_zero_crashes`.

### COUNTEREXAMPLE #12 — `concept.render.md_to_html` & `review.render._sanitize_html` XSS Sanitizer Bypasses
- **Status**: `FIXED & VERIFIED`
- **Invariant Violated**: Domain 10, Invariant 10.2 (HTML/Markdown XSS Sanitizer Completeness).
- **Location**: `app/plugins/concept/render.py` lines 38–41 and `app/plugins/review/render.py` lines 12–18.
- **Minimal Reproducing Input**:
  1. `<svg/onload=alert(1)>` and `<img/src=x/onerror=alert(1)>`
  2. `<a href="data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==">x</a>`
  3. `<a href="&#106;avascript:alert(1)">x</a>`
  4. `review.render._sanitize_html("<scr<iframe/>ipt>alert(1)</scr<iframe/>ipt>")`
- **Actual**:
  1. Slash-separated `onload=` / `onerror=` survive intact (regex requires `\s+` before `on[a-z]+=`).
  2. `data:text/html` and HTML-entity encoded `javascript:` survive intact.
  3. Single-pass tag stripping reassembles `<script>alert(1)</script>` in `review.render._sanitize_html`.
- **Expected**: Match `[\s/]+on[a-z]+\s*=`, block `data:` URIs, decode HTML entities before URI scheme inspection, and iterate tag stripping to a fixed point (or use an HTML parser allowlist).
- **Tracked Test**: `test_domain10_ce12_xss_sanitizer_bypasses`.
