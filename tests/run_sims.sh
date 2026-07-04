#!/usr/bin/env bash
# 整合模擬回歸閘:真 handler + 真 DB + 臨時資料 + 前後清除。
# 這四支不是 pytest(檔名非 test_*),獨立跑真實訊息流全鏈,任何人改訊息邏輯後都該跑。
#   flow_sim  — 正向流程全鏈(含精靈全鏈新增)
#   break_sim — 紅隊 v1(17 攻擊,資源層×時間層)
#   break_sim2— 紅隊 v2(9 接縫,角色動作分權/路由/排隊)
#   break_sim3— 紅隊 v3(開案精靈權杖攻擊 + 灰色路徑)
# 任一支非零退出即失敗。用法:bash tests/run_sims.sh
set -u
cd "$(dirname "$0")/.."
fail=0
for sim in flow_sim break_sim break_sim2 break_sim3; do
  echo "########## $sim ##########"
  uv run python "tests/$sim.py" || { echo "!! $sim FAILED"; fail=1; }
  echo
done
[ "$fail" = 0 ] && echo "✅ 所有模擬回歸閘通過" || echo "❌ 有模擬回歸閘失敗"
exit $fail
