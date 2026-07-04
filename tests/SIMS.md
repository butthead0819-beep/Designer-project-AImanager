# 訊息流整合模擬（回歸閘）

`*_sim.py` 不是 pytest（檔名非 `test_*`，pytest 不收集）。它們是**獨立整合腳本**，用真 handler + 真 DB + 臨時資料跑完整訊息流，前後自動清除。改任何訊息邏輯（webhook / handler / dispatch / policy / 排隊）後都該跑。

```bash
bash tests/run_sims.sh        # 三支全跑,任一非零退出即失敗
uv run python tests/flow_sim.py   # 也可單跑
```

| 腳本 | 內容 | 基線 |
|---|---|---|
| `flow_sim.py` | 正向流程全鏈（綁定→回報→ETC→審查→業主通知→結案＋edge case＋**精靈全鏈 W1-W8**） | 35 綠 / **5 xfail** / 0 非預期 |
| `break_sim.py` | 紅隊 v1：17 攻擊（資源層×時間層：跨案審查、碼重用、窗口邊界…） | 17/17 |
| `break_sim2.py` | 紅隊 v2：9 接縫（角色動作分權、提問路由、雙 pending、排隊） | 9/9 |
| `break_sim3.py` | 紅隊 v3：13 項開案精靈攻擊（過期/重放/voided/非contractor/每小時限5次）＋灰色路徑（重簽作廢/驗證失敗不消耗/撞期兩態/conflict_overridden/雙submit冪等） | 13/13 |

## xfail 是什麼

`flow_sim` 有 5 項標 `xfail=True`：多日完工／trade-window 功能改語意後，某個情境鏈會先把工種標完工，導致後續 ETC／退回探針撞到「已結案／已處理」。這是**測試腳本漂移**，非功能壞掉。標 xfail 讓回歸訊號乾淨——新紅字一眼可辨，不與已知漂移混淆。修好對應情境後把該行的 `xfail=True` 拿掉（跑出 `⚠ [XPASS]` 會提醒你該拿掉）。

## 退出碼

三支都在結尾 `sys.exit`：全綠→0，有真紅字或 xpass→1。`run_sims.sh` 聚合，CI 可直接攔。
