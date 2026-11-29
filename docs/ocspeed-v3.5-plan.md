# ocspeed v3.5 规划稿（P2：可观测 + 自适应 + 分类感知）

> 本文只做规划，未改动任何脚本行为。基于 2026-10-06 真机代码盘点：
> **v3.4（P0+P1）已全量同步到部署源 nros-panel**（commit 1522226）。
> v3.5 的目标是补上 failover-plan.md 里仍未落地的 P2 三项。

---

## 0. 一句话结论

v3.4 解决了「故障转移跑不跑、切得对不对」，但**看不到为什么切**：
`$DATA/last_failover` 只有一个时间戳 + 文本日志，无法回答
「这一周切了几次 / 几次是误切 / 最近一次为什么切」。
v3.5 把每次切换/跳过变成结构化事件，并在 WebUI 加「故障转移」面板。

---

## 1. 现状（v3.4 已实现）

| 项 | 状态 | 位置 |
|---|---|---|
| 打开 failover + backup | ✅ | UCI 默认值 + cron 三段（enable/disable 重建） |
| 本地链路对照探针 | ✅ | `local_link_ok()`：WAN up + 直连 ping，出口挂了不切 |
| 多探针共识 / 对照节点 | ✅ | `failover_refnodes=3` 对照节点判真故障 |
| 硬故障突破静默期 | ✅ | `failover_hard_break=1` |
| 备用池同源约束 | ✅ | `failover_avoid_same_landing=1` |
| 切换净收益门槛 | ✅ | `switch_min_gain=30` + `switch_good_ratio=70` |
| 切后验证 + 回滚 | ✅ | `failover_verify=1` + `failover_rollback=1` |
| 4 路并发探测 | ✅ | `backup_do` 并行化，MTTR < 60s |
| 切换限速 | ✅ | `switch_min_interval=120`（真故障例外） |
| **结构化故障历史** | ❌ | 只有 last_failover 时间戳 + 文本日志 |
| **WebUI 故障转移面板** | ❌ | 顶部只有 foToggle 快捷开关 + foInfo 文案 |
| **阈值自适应** | ❌ | `switch_min_gain` 固定 30ms |
| **分类感知转移** | ❌ | sites.json 已有分类，但未接入判据 |

---

## 2. 目标（可验收）

| 指标 | 现状 | 目标 |
|---|---|---|
| 可解释性 | 文本日志 grep | WebUI 面板显示最近 10 次事件 + 判据 |
| 误切率统计 | 手动数日志 | 面板自动算「切换成功率 / 误切率」 |
| 阈值噪声基线 | 拍脑袋 30ms | 同落地中转/直连延迟差的中位数自适应 |
| AI 类故障 | 主组跟着切 | 只切 AI 分流组，不动主组 |

---

## 3. 方案分层

### P2-1 结构化故障历史（JSONL）

新增 `$DATA/failover.jsonl`，每行一个事件：

```json
{"ts":1789493360,"act":"switch","why":"probe-x2","from":"L1|新加坡01|中转|流媒体|4x","fromd":null,"to":"L1|日本03|中转|流媒体|4x","tod":612,"cost":4.1,"local":"wan-up,ping-8.8ms"}
```

- `act` ∈ `switch` / `rollback` / `skip-local` / `skip-noise` / `skip-cooldown` / `switch-limit`
- 写入点：`failover_check` 各 return 分支、`do_switch` 成功/失败/回滚分支
- 用 `printf ... >> $DATA/failover.jsonl`，与已有 `set_progress` 同款 JSON 拼接（要注意节点名 JSON 转义）
- 保留文本日志兼容：`log failover` 照旧写，JSONL 是增量

验收：`sh speedswitch.sh failover` 跑一次，文件每行 `python -m json.tool` 能过。

### P2-2 WebUI「故障转移」面板

在 ocspeed.htm 加一个 `<details>` 面板（放在日志区上方），通过新增 LuCI API：

- `/status` 返回新增 `failover_events`（最近 10 条 JSONL）和 `failover_stats`（切换次数/成功率/误切率）
- `ocspeed.lua` 新增 `read_failover_jsonl()`：读文件最后 10 行，`json` 解码失败时返回空数组（不能让整个 status 500）
- 前端渲染表格：时间 / 动作 / 原因 / 从→到 / 延迟 / 本地链路 / 耗时
- 误切定义：切换后 5 分钟内又切回原节点（`to` 等于上一次的 `from`）

验收：无 failover.jsonl 时面板显示「暂无事件」，status 接口仍 200。

### P2-3 阈值自适应（噪声基线）

利用订阅里「同落地中转/直连成对」的结构（`L1|落地|线路类型|...`）：

- 每轮全量测速后，取最近 N=10 轮中同落地对的 `d` 差值
- 中位数作为 `noise_base`
- 实际 `min_gain = max(UCI switch_min_gain, noise_base * 2)`
- 新 UCI：`switch_adaptive_gain=1`（默认 0，灰度）

验收：离线回放 history.log，对比固定 30ms 与自适应的切换次数。

### P2-4 分类感知转移

sites.json 已有 AI/视频/流媒体分类测速结果。判据扩展：

- 若「AI 类全超时但 gstatic 正常」→ 只切 AI 流量分组（新 UCI `ai_group`）
- 不动主策略组；无 `ai_group` 配置时降级为只告警
- 日志/JSONL 记 `why=ai-only`

前置：用户侧把 AI 流量分流到独立策略组（配置项）。

---

## 4. 改动点与风险

| 项 | 改动位置 | 风险 | 回滚 |
|---|---|---|---|
| P2-1 | speedswitch.sh 写日志 | JSON 转义错误 → 面板空；文本日志不受影响 | 关 `failover_jsonl=0` |
| P2-2 | ocspeed.lua + ocspeed.htm | status 接口变重；坏 JSON 导致 500 | 读 JSON 失败返回空数组 |
| P2-3 | speedswitch.sh 阈值计算 | 基线偏高 → 切得少 | `switch_adaptive_gain=0` |
| P2-4 | speedswitch.sh + UCI | 需要用户配 AI 分流组 | 不配则只告警 |

所有改动「先加开关、默认关」，可逐条灰度。

---

## 5. 建议实施顺序

1. **P2-1 JSONL** —— 纯增量，无 UI 风险，先让判据可追溯
2. **P2-2 WebUI 面板** —— 用户能直接看到收益，是"完善页面"的重点
3. **P2-3 自适应阈值** —— 需离线回放验证后再灰度
4. **P2-4 分类感知** —— 依赖用户分流配置，最后做

---

## 6. 验收（不用等真故障）

- **JSONL 格式**：手工触发 skip-local/skip-noise/switch 三类事件，逐行 JSON 校验
- **面板降级**：临时 mv failover.jsonl，status 接口仍 200，面板显示空态
- **离线回放**：拿 history.log 的历史 top5 数据，用新旧判据各跑一遍，对比切换次数
- **分类故障**：手动把 AI 站点在节点上测超时，确认主组不动、只告警/切 AI 组