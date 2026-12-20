# panel-v2 Plugin Index (`PLUGIN_INDEX`)

All 21 enabled domain plugins under `app/plugins/`, verified against each `plugin.json` and directory layout.

> Phase 3 status notes:
> - `state_tree` retired (along with `kline/overlay.js` unused fallback and `review` old chart chain `review_chart.py` / `chart_*.py`).
> - `emotion` & `score` have stripped hidden UI cards and operate as backend-only API plugins consumed by `thermometer` and `sector/detail_render.js`.
> - `news` is intentionally kept 100% untouched for upcoming categorized + star-rated redesign.
> - Legacy `root_routes.py` retained only on `dashboard`, `kline`, `sector`, `watchlist` (41 retired/migrated root paths declared in `tools/shadow_check.py::DECLARED_RETIRED_ROUTES`).

> Route mounting rule:
> - `mount = "root"` exposes routes directly under `/api/...`
> - `mount = "plugin"` exposes routes under `/api/p/<id>/...`
> - `mount = None` mounts `/api/p/<id>/...` (and `root_routes=True` also registers legacy `/api/...` routes via `register_root`)

| ID | Ver | Mount | Root Routes | Card(s) `[slot:order]` | Shell NAV | Backend Modules (entry: `backend.py`) | Frontend Modules (entry: `frontend.js`) | Declared `write` / `state` / `feed` / `ops_run` | Tests Path |
|---|---|---|---|---|---|---|---|---|---|
| `agent_arena` | 0.9.0 | `None` | No | `agent_arena.main` `[main:88]` | Yes (`manifest.nav`) | `backend.py`, `store.py`, `seat_lifecycle.py`, `avatar_spec.py`, `onboard_meta.py`, `kline_marks.py`, `pick_alpha.py`, `campaigns.py`, `discipline.py`, `performance.py`, `sentinel_style.py`, `spectate.py`, `derby.py`, `crossfire.py`, `companion.py` | `frontend.js`, `frontend/{css,pixel_avatar,pet_view,funnel,homework,ghost_pill,campaign_view,stamps,perf_chart,performance_view,derby_chart,derby_view,spectate_handshake,spectate_overlay,spectate_overlay_view,spectate_animator,companion_sprites,companion_physics,companion_frames,companion_overlay}.js` | `read-only` (`read:[track_pool.db]`, `json:[stock_names]`, `quotes:true`, `outputs:[sim]`, `write:[]`) | `app/plugins/agent_arena/tests` |
| `alert` | 0.3.1 | `None` | No | `alert.main` `[main:40]` | Yes | `backend.py`, `builder.py`, `decisions.py`, `schema.py`, `store.py`, `views.py`, `wake_switch.py` | `frontend.js`, `frontend/{css,decision,form}.js` | `write:[alert_plan]`, `state:[wake_switch,engine_state]`, `paper:true`, `quotes:true` | `app/plugins/alert/tests` |
| `amv` | 0.4.0 | `None` | No | `amv.main` `[main:30]`, `amv.hcl` `[main:35]` | — | `backend.py`, `research.py`, `research_cache.py` | `frontend.js` | `read-only` (`amv_live:true`, `quotes:true`, `read:[amv_board,ths_board]`) | `app/plugins/amv/tests` |
| `concept` | 0.2.0 | `None` | No | `concept.main` `[main:55]` | Yes | `backend.py`, `md_parse.py`, `render.py`, `source.py` | `frontend.js` | `read-only` (`read:[ths_board]`, `text:[concept_tracking]`) | `app/plugins/concept/tests` |
| `dashboard` | 0.1.0 | `None` | Yes (`root_routes.py`) | `dashboard.main` `[main:5]` | Yes | `backend.py`, `gates.py`, `root_routes.py`, `search.py` | `frontend.js` | `read-only` (`state:[engine_state,kill_switch]`, `paper:true`, `quotes:true`) | `app/plugins/dashboard/tests` |
| `daxiao` | 0.3.0 | `None` | No | `daxiao.main` `[main:76]` | Yes | `backend.py`, `calc.py` | `frontend.js`, `frontend/{charts,css,helpers,sphere,views_12,views_345}.js` | `read-only` (all empty) | `app/plugins/daxiao/tests` |
| `emotion` | 0.1.0 | `None` | No | — (backend-only) | — | `backend.py`, `engine.py`, `source.py` | — | `read-only` (`read:[track_pool.db]`) | `app/plugins/emotion/tests` |
| `event` | 0.1.0 | `None` | No | `event.main` `[main:17]` | Yes | `backend.py` | `frontend.js` | `read-only` (`text:[event_ledger]`) | `app/plugins/event/tests` |
| `intraday` | 0.1.9 | `None` | No | `intraday.main` `[main:15]` | Yes | `backend.py` | `frontend.js`, `frontend/{amvrefresh,audit,audit.css,caliber,card.css,css,evo,evo_calc,evo_render,format,indexgrid,indexgrid_calc,indexgrid.css,panic,quotes,quotes.css,research,research.css,sections,sector}.js` | `read-only` (`panel:[amv_live_sector_track]`, `quotes:true`) | `app/plugins/intraday/tests` |
| `kline` | 0.9.68 | `None` | Yes (`root_routes.py`) | `kline.main` `[main:20]` | Overlay | `backend.py`, `chips_meta.py`, `common.py`, `daily.py`, `f10.py`, `f10_brief.py`, `index_bars.py`, `intraday.py`, `local_daily.py`, `quote5.py`, `root_routes.py`, `sparks.py` | `frontend.js`, `frontend/{canvas,compare,compare.css,compare_bind,compare_model,compare_render,labels,marks}.js`, `frontend/v2/*` (+ `vendor/` LC v5 + drawing) | `read-only` (`read:[amv_board,ths_board,ths_index,track_pool]`, `quotes:true`) | `app/plugins/kline/tests` |
| `news` | 0.4.2 | `None` | No | `news.main` `[main:16]` | — (untouched) | `backend.py`, `ingest.py` | `frontend.js`, `frontend/css.js` | `read-only` (`read:[news.db]`, `panel:[focus_levels]`, `subprocesses:[news_ingest]`) | `app/plugins/news/tests` |
| `ops` | 0.3.4 | `None` | No | `ops.main` `[main:70]` | Yes | `backend.py`, `notes.py`, `ops_run.py`, `panic_calc.py`, `status_view.py` | `frontend.js` | `write:[alert_plan]`, `state:[ui_notes,engine_state]`, `misc:[kline_indicator_settings]`, `ops_run:true`, `quotes:true` | `app/plugins/ops/tests` |
| `paper` | 0.2.2 | `None` | No | `paper.main` `[main:45]` | — | `__init__.py`, `backend.py`, `broker.py`, `broker_acct.py`, `cond_orders.py`, `orders.py`, `service.py`, `signal_provider.py`, `state.py`, `trades_view.py`, `views.py` | `frontend.js`, `frontend/{css,forms,sections}.js` | `paper:true`, `feed:true`, `quotes:true` | `app/plugins/paper/tests` |
| `review` | 0.3.4 | `None` | No | `review.main` `[main:60]` | Yes | `backend.py`, `md2html.py`, `md_tables.py`, `mdchart.py`, `paper*.py`, `render.py`, `review_six.py`, `source.py` | `frontend.js`, `frontend/{css,views}.js` | `read-only` (`read:[track_pool.db]`, `text:[daily_review]`, `quotes:true`) | `app/plugins/review/tests` |
| `score` | 0.2.0 | `None` | No | — (backend-only) | — | `backend.py` | — | `read-only` | `app/plugins/score/tests` |
| `sector` | 0.6.10 | `None` | Yes (`root_routes.py`) | `sector.board` `[main:10]` | Yes | `backend.py`, `cards.py`, `flow.py`, `members.py`, `minute.py`, `ranks.py`, `root_routes.py`, `store.py`, `track.py` | `frontend.js`, `frontend/{board,board_ui,compute,detail,detail_render,legacy.css,views}.js` | `read-only` (`read:[5 DBs]`, `quotes:true`) | `app/plugins/sector/tests` |
| `selection` | 0.2.0 | `None` | No | `selection.main` `[main:55]` | Yes | `backend.py`, `etf.py`, `pool.py` | `frontend.js`, `frontend/{cells,css,etf,live,panels,prefs}.js` | `write:[selection_filter,selection_pool]`, `quotes:true` | `app/plugins/selection/tests` |
| `sim` | 1.0.1 | `None` | No | `sim.main` `[main:42]` | Yes | `backend.py`, `store.py`, `matching.py`, `analytics.py`, `market_data.py`, `dojo.py`, `replay.py`, `replay_news.py`, `paper_bridge.py` | `frontend.js`, `frontend/*.js` | `read-only` (`read:[5 DBs]`, `parquet:[tdx_5m,tdx_1m]`, `text:[daily_review]`, `quotes:true`, hooks:`sim.*`+`paper.service`) | `app/plugins/sim/tests` |
| `thermometer` | 0.1.0 | `None` | No | `thermometer.main` `[main:74]` | Yes | `backend.py`, `breadth.py`, `dims.py`, `dims_flow.py` | `frontend.js`, `frontend/{charts,css,helpers,sections}.js` | `read-only` (`read:[track_pool.db]`, `panel:[panic_breadth,index_flow_series_880008]`, `quotes:true`) | `app/plugins/thermometer/tests` |
| `valuation` | 0.2.6 | `None` | No | `valuation.main` `[main:75]` | Yes | `backend.py` | `frontend.js`, `frontend/skin.js` | `read-only` | `app/plugins/valuation/tests` |
| `watchlist` | 0.3.2 | `None` | Yes (`root_routes.py`) | `watchlist.main` `[main:50]` | Yes | `backend.py`, `enrich.py`, `mutations.py`, `quotes.py`, `root_routes.py`, `store.py` | `frontend.js`, `frontend/{actions,css,render,spark}.js` | `write:[watchlist]`, `misc:[watchlist_enrich_cache]`, `quotes:true` | `app/plugins/watchlist/tests` |

## Cross-Plugin Frontend / Core Couplings to Check Before Changes

- **Shell navigation (`app/web/shell_nav.js::NAV`)**: Links 13 tabs explicitly (`dashboard`, `alert`, `intraday`, `event`, `sector`, `concept`, `review`, `watchlist`, `selection`, `thermometer`, `valuation`, `daxiao`, `ops`).
- **Overlays & bridges (`app/web/shell_overlays.js` / `shell.js`)**: Stock clicks (`data-open-kline`) open `kline`; sector clicks (`data-open-amv`) open `sector`/`amv`; context menu (`app/web/shell_ctxmenu.js`) targets `watchlist`, `alert`, `kline`.
- **Cross-plugin HTTP consumers**: `thermometer/frontend.js` calls `/api/p/emotion/payload`, `/api/panic` (`ops`), and `/dims` / `/meta`; `sector/frontend/detail_render.js` calls `/api/p/score/map` (`score`); `intraday` calls `/api/panic` (`ops`), `/api/p/kline/intraday`, and `/api/p/intraday/summary`.
- **Core prewarm (`app/core/prewarm.py`)**: Mentions `ops` paths/warmups.
