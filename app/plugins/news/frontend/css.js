// 消息卡样式（2026-11-21）——零裸 hex，全部走 themes.css 语义 token。
// 视觉纪律（任务书 §3）：全页只有主色 + 灰两档；不用红绿表达涨跌；不做图表。
export const CSS = `
.news-card { display:flex; flex-direction:column; height:100%; min-height:0; color:var(--fg); }

/* ---- 视图切换位（时间流 / 时间轴）：这期只实现时间流，时间轴占位禁用 ---- */
/* 不引任何组件库：两个按钮 + 一条描边就是一个分段控件 */
.news-views { display:inline-flex; align-items:center; border:1px solid var(--line);
              border-radius:var(--radius-sm); overflow:hidden; }
.news-views button { border:0; background:transparent; color:var(--dim); font-size:11px;
                     padding:2px 8px; cursor:pointer; font-family:inherit; line-height:1.5; }
.news-views button + button { border-left:1px solid var(--line); }
.news-views button.on { background:var(--accent-bg); color:var(--fg-strong); }
.news-views button:disabled { opacity:.4; cursor:default; }

/* ---- 顶部一行：日期 · 数据截至 · 立即抓取 · 搜索 ---- */
/* 吸顶：列表长（50 条）时页头不随页面滚走。sticky 相对 .stage 滚动容器生效 */
.news-head { position:sticky; top:0; z-index:5; background:var(--bg); padding-top:2px; }
.news-top { display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:2px 2px 8px; }
.news-date { display:flex; align-items:center; gap:2px; }
.news-date b { font-size:13px; font-weight:600; color:var(--fg-strong); letter-spacing:.2px; }
.news-date span { font-size:11px; color:var(--dim); }
.news-nav { border:0; background:transparent; color:var(--dim); cursor:pointer; font-size:13px;
            padding:1px 5px; border-radius:var(--radius-sm); line-height:1; }
.news-nav:hover:not(:disabled) { color:var(--fg); background:var(--card2); }
.news-nav:disabled { opacity:.3; cursor:default; }

.news-asof { font-size:11px; color:var(--dim); display:flex; align-items:center; gap:6px; }
.news-asof b { font-weight:600; color:var(--fg); font-family:var(--font-num); }
.news-asof.stale b, .news-asof.stale .news-why { color:var(--warn-ink); }
.news-why { font-size:10.5px; color:var(--warn-ink); }

.news-spacer { flex:1 1 auto; }
.news-btn { border:1px solid var(--line); background:var(--card2); color:var(--fg);
            font-size:11.5px; padding:4px 10px; border-radius:var(--radius-sm); cursor:pointer;
            display:inline-flex; align-items:center; gap:5px; white-space:nowrap; }
.news-btn:hover:not(:disabled) { border-color:var(--accent); color:var(--fg-strong); }
.news-btn:disabled { opacity:.55; cursor:default; }
.news-btn.busy { border-color:var(--accent); }
.news-btn .spin { width:9px; height:9px; border-radius:50%; border:1.5px solid var(--accent);
                  border-right-color:transparent; animation:news-spin .7s linear infinite; }
@keyframes news-spin { to { transform:rotate(360deg); } }

.news-search { display:flex; align-items:center; gap:4px; border:1px solid var(--line);
               background:var(--card2); border-radius:var(--radius-sm); padding:3px 7px; }
.news-search input { border:0; background:transparent; color:var(--fg); font-size:11.5px;
                     width:150px; outline:none; font-family:inherit; }
.news-search input::placeholder { color:var(--dim); }
.news-search .clr { border:0; background:transparent; color:var(--dim); cursor:pointer;
                    font-size:12px; line-height:1; padding:0 2px; }
.news-search .clr:hover { color:var(--fg); }

/* ---- 筛选行：四个计数 chip ---- */
.news-chips { display:flex; align-items:center; gap:6px; padding:0 2px 8px; flex-wrap:wrap; }
.news-chip { border:1px solid transparent; background:transparent; color:var(--dim);
             font-size:11.5px; padding:3px 9px; border-radius:999px; cursor:pointer;
             display:inline-flex; align-items:baseline; gap:5px; }
.news-chip b { font-family:var(--font-num); font-weight:600; font-size:12px; color:var(--fg); }
.news-chip:hover:not(:disabled) { color:var(--fg); background:var(--card2); }
.news-chip.on { border-color:var(--accent); color:var(--fg-strong); background:var(--accent-bg); }
.news-chip.on b { color:var(--fg-strong); }
.news-chip:disabled { opacity:.45; cursor:default; }
.news-chip .na { font-size:10px; color:var(--warn-ink); }

/* ---- 列表 ---- */
.news-list { flex:1 1 auto; overflow-y:visible; min-height:0; border-top:1px solid var(--line-soft); }
.news-row { display:grid; grid-template-columns:46px 10px 24px 1fr auto; align-items:center;
            gap:8px; padding:0 6px 0 0; height:34px; cursor:pointer; position:relative;
            border-bottom:1px solid var(--line-soft); }
.news-row:hover { background:var(--card2); }
.news-row.mine::before { content:''; position:absolute; left:0; top:5px; bottom:5px; width:2px;
                         background:var(--accent); border-radius:1px; }
.news-t { font-family:var(--font-num); font-size:11.5px; color:var(--dim); text-align:right; }
.news-dot { width:6px; height:6px; border-radius:50%; justify-self:center; background:var(--dim); opacity:.5; }
.news-dot.u1 { background:var(--accent); opacity:1; }
.news-dot.u2 { background:transparent; border:1.5px solid var(--dim); opacity:.9; }
/* 星级：一个字符宽的三星串，灰阶；不用彩色、不加图标（任务书 §7.3） */
.news-star { font-size:8.5px; line-height:1; letter-spacing:-.5px; color:var(--dim); opacity:.5;
             white-space:nowrap; justify-self:center; font-family:var(--font-num); }
.news-star.s3 { color:var(--fg); opacity:.7; }
.news-star.s2 { color:var(--dim); opacity:.6; }
.news-star.s1 { color:var(--dim); opacity:.32; }
.news-main { min-width:0; display:flex; align-items:baseline; gap:7px; overflow:hidden; }
.news-tag { flex:0 0 auto; font-size:10.5px; color:var(--fg); background:var(--card2);
            border:1px solid var(--line-soft); border-radius:3px; padding:1px 5px;
            font-family:var(--font-num); white-space:nowrap; }
.news-tag[data-open-kline] { cursor:pointer; }
.news-tag[data-open-kline]:hover { border-color:var(--accent); color:var(--fg-strong); }
.news-dw-tags { display:flex; flex-wrap:wrap; gap:6px; margin:0 0 10px; }
.news-row.mine .news-tag { border-color:var(--accent); color:var(--fg-strong); }
.news-tag.more { color:var(--dim); border-style:dashed; }
.news-title { font-size:12.5px; color:var(--fg); overflow:hidden; text-overflow:ellipsis;
              white-space:nowrap; min-width:0; }
.news-row.seen .news-title { color:var(--dim); }
.news-src { font-size:10px; color:var(--dim); opacity:.75; width:34px; text-align:right;
            flex:0 0 auto; letter-spacing:.2px; white-space:nowrap; }
.news-empty { padding:28px 8px; text-align:center; color:var(--dim); font-size:12px; }
/* 两段视图（必看 / 跟我有关）的分段标题 */
.news-sec { display:flex; align-items:baseline; gap:6px; padding:10px 6px 4px;
            font-size:11px; color:var(--dim); letter-spacing:.4px; }
.news-sec b { font-family:var(--font-num); font-size:11px; color:var(--fg); font-weight:600; }
/* 必看段的同族折叠行：计数可见，点一下才展开（不隐藏） */
.news-fold { padding:5px 6px 5px 64px; font-size:11px; color:var(--dim); cursor:pointer;
             border-bottom:1px solid var(--line-soft); }
.news-fold:hover { color:var(--fg); background:var(--card2); }
.news-more { padding:10px; text-align:center; }
.news-more button { border:1px solid var(--line); background:transparent; color:var(--dim);
                    font-size:11.5px; padding:5px 14px; border-radius:var(--radius-sm); cursor:pointer; }
.news-more button:hover { color:var(--fg); border-color:var(--accent); }
.news-err { margin:0 2px 8px; padding:6px 9px; font-size:11.5px; border-radius:var(--radius-sm);
            color:var(--warn-ink); background:var(--warn-bg); border:1px solid var(--warn-ink); }

/* ---- 抽屉（右侧，不跳页；不动壳层） ---- */
.news-scrim { position:fixed; inset:0; background:var(--bg); opacity:.62; z-index:var(--z-scrim); }
.news-drawer { position:fixed; top:0; right:0; bottom:0; width:min(520px, 46vw); z-index:var(--z-drawer);
               background:var(--card); border-left:1px solid var(--line);
               box-shadow:var(--shadow-pop); display:flex; flex-direction:column; }
.news-dw-head { display:flex; align-items:center; gap:8px; padding:13px 16px 10px;
                border-bottom:1px solid var(--line-soft); }
.news-dw-head .k { font-size:11px; color:var(--dim); font-family:var(--font-num); }
.news-dw-head .x { margin-left:auto; border:0; background:transparent; color:var(--dim);
                   font-size:16px; line-height:1; cursor:pointer; padding:2px 4px; }
.news-dw-head .x:hover { color:var(--fg); }
.news-dw-body { flex:1 1 auto; overflow-y:auto; padding:14px 16px 18px; }
.news-dw-title { font-size:14.5px; font-weight:600; color:var(--fg-strong); line-height:1.5; margin-bottom:10px; }
.news-dw-star { font-size:11px; color:var(--dim); margin:-4px 0 10px; }
.news-dw-star .k { color:var(--fg); letter-spacing:-.5px; margin-right:2px; }
.news-dw-text { font-size:12.5px; line-height:1.85; color:var(--fg); white-space:pre-wrap; }
.news-dw-links { margin-top:14px; font-size:11.5px; }
.news-dw-links a { color:var(--accent); text-decoration:none; }
.news-dw-links a:hover { text-decoration:underline; }
.news-dw-rel { margin-top:18px; padding-top:12px; border-top:1px solid var(--line-soft); }
.news-dw-rel.top { margin:0 0 12px; padding:0 0 10px; border-top:0;
                  border-bottom:1px solid var(--line-soft); }
.news-dw-rel h5 { margin:0 0 6px; font-size:11px; font-weight:600; color:var(--dim); letter-spacing:.3px; }
.news-dw-rel .r { display:flex; gap:8px; align-items:baseline; font-size:11.5px; color:var(--fg); padding:2px 0; }
.news-dw-rel .r span { color:var(--dim); font-family:var(--font-num); flex:0 0 auto; }
.news-dw-rel .r.cur { color:var(--fg-strong); }
.news-dw-rel .r i { font-style:normal; font-size:10px; color:var(--dim); }
.news-dw-rel .r a { color:var(--accent); text-decoration:none; }
.news-dw-rel .r a:hover { text-decoration:underline; }
`;
