// 消息卡样式 —— 零裸色，全部走 themes.css 语义 token。
export const CSS = `
.news-card{display:flex;flex-direction:column;height:100%;min-height:0;color:var(--fg)}
.news-head{position:sticky;top:0;z-index:5;background:var(--bg);padding-top:2px}
.news-top,.news-chips{display:flex;align-items:center;flex-wrap:wrap}
.news-top{gap:10px;padding:2px 2px 8px}
.news-chips{gap:6px;padding:0 2px 8px}
.news-date,.news-asof,.news-search,.news-dw-head{display:flex;align-items:center}
.news-date{gap:2px}
.news-date b{font-size:13px;font-weight:600;color:var(--fg-strong);letter-spacing:.2px}
.news-date span,.news-asof,.news-dw-star,.news-dw-head .k,.news-sec,.news-fold{font-size:11px;color:var(--dim)}
.news-nav,.news-search .clr,.news-dw-head .x{border:0;background:transparent;color:var(--dim);cursor:pointer;line-height:1}
.news-nav{font-size:13px;padding:1px 5px;border-radius:var(--radius-sm)}
.news-nav:hover:not(:disabled),.news-chip:hover:not(:disabled),.news-fold:hover{color:var(--fg);background:var(--card2)}
.news-nav:disabled{opacity:.3;cursor:default}
.news-asof{gap:6px}
.news-asof b,.news-chip b,.news-t,.news-star,.news-tag,.news-sec b,.news-dw-head .k,.news-dw-rel .r span{font-family:var(--font-num)}
.news-asof b,.news-sec b{font-weight:600;color:var(--fg)}
.news-asof.stale b,.news-asof.stale .news-why,.news-why,.news-chip .na{color:var(--warn-ink)}
.news-why{font-size:10.5px}
.news-spacer,.news-list,.news-dw-body{flex:1 1 auto}
.news-btn,.news-search{border:1px solid var(--line);background:var(--card2);border-radius:var(--radius-sm)}
.news-btn,.news-chip,.news-t,.news-more button,.news-err,.news-dw-links,.news-dw-rel .r{font-size:11.5px}
.news-btn{color:var(--fg);padding:4px 10px;cursor:pointer;display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.news-btn:hover:not(:disabled),.news-more button:hover{border-color:var(--accent);color:var(--fg-strong)}
.news-btn:disabled{opacity:.55;cursor:default}
.news-btn.busy{border-color:var(--accent)}
.news-btn .spin{width:9px;height:9px;border-radius:50%;border:1.5px solid var(--accent);border-right-color:transparent;animation:news-spin .7s linear infinite}
@keyframes news-spin{to{transform:rotate(360deg)}}
.news-search{gap:4px;padding:3px 7px}
.news-search input{border:0;background:transparent;color:var(--fg);font-size:11.5px;width:150px;outline:none;font-family:inherit}
.news-search input::placeholder,.news-row.seen .news-title,.news-tag.more{color:var(--dim)}
.news-search .clr{font-size:12px;padding:0 2px}
.news-search .clr:hover,.news-dw-head .x:hover{color:var(--fg)}
.news-chip{border:1px solid transparent;background:transparent;color:var(--dim);padding:3px 9px;border-radius:999px;cursor:pointer;display:inline-flex;align-items:baseline;gap:5px}
.news-chip b{font-weight:600;font-size:12px;color:var(--fg)}
.news-chip.on{border-color:var(--accent);color:var(--fg-strong);background:var(--accent-bg)}
.news-chip.on b,.news-dw-rel .r.cur{color:var(--fg-strong)}
.news-chip:disabled{opacity:.45;cursor:default}
.news-chip .na,.news-src,.news-dw-rel .r i{font-size:10px}
.news-list{overflow-y:visible;min-height:0;border-top:1px solid var(--line-soft)}
.news-row,.news-fold,.news-dw-head{border-bottom:1px solid var(--line-soft)}
.news-row{display:grid;grid-template-columns:46px 10px 24px 1fr auto;align-items:center;gap:8px;padding:0 6px 0 0;height:34px;cursor:pointer;position:relative}
.news-row:hover{background:var(--card2)}
.news-row.mine::before{content:'';position:absolute;left:0;top:5px;bottom:5px;width:2px;background:var(--accent);border-radius:1px}
.news-t{color:var(--dim);text-align:right}
.news-dot{width:6px;height:6px;border-radius:50%;justify-self:center;background:var(--dim);opacity:.5}
.news-dot.u1{background:var(--accent);opacity:1}
.news-dot.u2{background:transparent;border:1.5px solid var(--dim);opacity:.9}
.news-star{font-size:8.5px;line-height:1;letter-spacing:-.5px;color:var(--dim);opacity:.5;white-space:nowrap;justify-self:center}
.news-star.s3{color:var(--fg);opacity:.7}
.news-star.s2{opacity:.6}
.news-star.s1{opacity:.32}
.news-main{min-width:0;display:flex;align-items:baseline;gap:7px;overflow:hidden}
.news-tag{flex:0 0 auto;font-size:10.5px;color:var(--fg);background:var(--card2);border:1px solid var(--line-soft);border-radius:3px;padding:1px 5px;white-space:nowrap}
.news-tag[data-open-kline],.news-fold{cursor:pointer}
.news-tag[data-open-kline]:hover,.news-row.mine .news-tag{border-color:var(--accent);color:var(--fg-strong)}
.news-dw-tags{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 10px}
.news-tag.more{border-style:dashed}
.news-title,.news-dw-text{font-size:12.5px;color:var(--fg)}
.news-title{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.news-src{color:var(--dim);opacity:.75;width:34px;text-align:right;flex:0 0 auto;letter-spacing:.2px;white-space:nowrap}
.news-empty{padding:28px 8px;text-align:center;color:var(--dim);font-size:12px}
.news-sec{display:flex;align-items:baseline;gap:6px;padding:10px 6px 4px;letter-spacing:.4px}
.news-fold{padding:5px 6px 5px 64px}
.news-more{padding:10px;text-align:center}
.news-more button{border:1px solid var(--line);background:transparent;color:var(--dim);padding:5px 14px;border-radius:var(--radius-sm);cursor:pointer}
.news-err{margin:0 2px 8px;padding:6px 9px;border-radius:var(--radius-sm);color:var(--warn-ink);background:var(--warn-bg);border:1px solid var(--warn-ink)}
.news-scrim{position:fixed;inset:0;background:var(--bg);opacity:.62;z-index:var(--z-scrim)}
.news-drawer{position:fixed;top:0;right:0;bottom:0;width:min(520px,46vw);z-index:var(--z-drawer);background:var(--card);border-left:1px solid var(--line);box-shadow:var(--shadow-pop);display:flex;flex-direction:column}
.news-dw-head{gap:8px;padding:13px 16px 10px}
.news-dw-head .x{margin-left:auto;font-size:16px;padding:2px 4px}
.news-dw-body{overflow-y:auto;padding:14px 16px 18px}
.news-dw-title{font-size:14.5px;font-weight:600;color:var(--fg-strong);line-height:1.5;margin-bottom:10px}
.news-dw-star{margin:-4px 0 10px}
.news-dw-star .k{color:var(--fg);letter-spacing:-.5px;margin-right:2px}
.news-dw-text{line-height:1.85;white-space:pre-wrap}
.news-dw-links{margin-top:14px}
.news-dw-links a,.news-dw-rel .r a{color:var(--accent);text-decoration:none}
.news-dw-links a:hover,.news-dw-rel .r a:hover{text-decoration:underline}
.news-dw-rel{margin-top:18px;padding-top:12px;border-top:1px solid var(--line-soft)}
.news-dw-rel.top{margin:0 0 12px;padding:0 0 10px;border-top:0;border-bottom:1px solid var(--line-soft)}
.news-dw-rel h5{margin:0 0 6px;font-size:11px;font-weight:600;color:var(--dim);letter-spacing:.3px}
.news-dw-rel .r{display:flex;gap:8px;align-items:baseline;color:var(--fg);padding:2px 0}
.news-dw-rel .r span{color:var(--dim);flex:0 0 auto}
.news-dw-rel .r i{font-style:normal;color:var(--dim)}
`;
