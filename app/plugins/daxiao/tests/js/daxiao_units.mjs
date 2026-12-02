// 大霄观测 · 前端纯函数单测（node，无浏览器、无网络）
//   node app/plugins/daxiao/tests/js/daxiao_units.mjs
// 守的是「前端重算」与 calc.py 的取整/分档完全一致——两处口径只此一份对照表。
import { tempOf, zoneOf } from '../../frontend.js';

let failed = 0;
function eq(name, got, want) {
  const g = JSON.stringify(got);
  const w = JSON.stringify(want);
  if (g === w) { console.log('  ok   ' + name); return; }
  failed++;
  console.log('  FAIL ' + name + ' -> got ' + g + ', want ' + w);
}

// 三项加权（与 calc.py::temp_of 同值）
eq('沪深300：57.16 / 中性50 / 资金50 → 53.6', tempOf(57.16, 50, 50), 53.6);
eq('上证50：90.7 / 偏热70 / 资金63.33 → 79', tempOf(90.7, 70, (90 + 50 + 50) / 3), 79);
eq('25.2 / 50 / 50 → 37.6（半进位）', tempOf(25.2, 50, 50), 37.6);
eq('全 0 → 0（0 不当缺失）', tempOf(0, 0, 0), 0);
eq('全 100 → 100', tempOf(100, 100, 100), 100);
eq('缺 PE 分位 → null', tempOf(null, 50, 50), null);
eq('缺情绪 → null', tempOf(50, null, 50), null);
eq('缺资金 → null', tempOf(50, 50, null), null);

// 四档（闭区间在低档）
eq('0 → 钻石底', zoneOf(0)[0], '钻石底区');
eq('25 → 钻石底', zoneOf(25)[0], '钻石底区');
eq('25.1 → 婴儿底', zoneOf(25.1)[0], '婴儿底区');
eq('45 → 婴儿底', zoneOf(45)[0], '婴儿底区');
eq('45.1 → 合理', zoneOf(45.1)[0], '合理区');
eq('65 → 合理', zoneOf(65)[0], '合理区');
eq('65.1 → 地球顶', zoneOf(65.1)[0], '地球顶区');
eq('缺失 → 缺失档', zoneOf(null)[0], '缺失');
eq('动作：钻石底', zoneOf(10)[1], '买入·重仓播种');
eq('动作：地球顶', zoneOf(90)[1], '卖出·摘熟苹果止盈');

if (failed) {
  console.log('\n' + failed + ' 项失败');
  process.exit(1);
}
console.log('\n全部通过');
