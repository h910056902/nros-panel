# ocspeed 节点纯净度/合适度 —— 最终实施方案（v4.0 建议稿）

> 日期：2026-11-29。本文是**决策版**：明确选什么、不做什么、怎么落地。
> 调研版见 `ocspeed-purity-plan.md`，P2 可观测版见 `ocspeed-v3.5-plan.md`。

---

## 0. 决策先行（TL;DR）

**最合适的方案 = 「PC/Claude 侧做审计大脑 + 路由器侧只做轻量采集」的混合架构。**

| 决策 | 选择 | 理由 |
|---|---|---|
| 纯净度/合适度评分源 | **IPure API**（`ipure.dev`，免费无 key） | 实测可用；0-100 可解释评分 + 6 场景合适度 + MCP；每分可追溯 |
| 出口真实性/DNS泄露/AI服务可达 | **借鉴 egress-check**，但**不整包搬上路由器** | 它 2182 行 Python、ss/vless 需 core；路由器是 busybox，跑不动 |
| 路由器侧职责 | 只做「切节点 → curl 查 IPure → 写 JSONL」 | 最小改动，失败不阻塞现有测速 |
| Claude 入口 | **Skill（编排）+ IPure MCP（查询）+ 只读 router MCP（看状态）** | 用自然语言完成「这个节点适合 Claude 吗」「排个名」 |
| AI 解锁/流媒体深入检测 | **暂不内建**，先靠 IPure scenarios + egress-check verdicts（PC 侧） | node-quality 的 17 项解锁很强但太重，作为可选后续 |
| 写操作权限 | **MCP 只读；切节点只在 LuCI WebUI 人工确认** | 安全边界，符合 openwrt-mcp 的教训 |

一句话：**别把专业检测塞进路由器，让 Claude 成为检测大脑，路由器只提供数据和执行出口。**

---

## 1. 为什么这是"最合适"的（对比取舍）

```
                   纯净度  场景合适  DNS泄露 AI服务 路由器可跑  维护成本
IPure API            ✅      ✅        ❌     部分      curl即可    极低
egress-check         ❌      ❌        ✅      ✅        ❌(Python)  中
node-quality(Go)     ❌      ❌      部分     ✅17项     ❌          高
safeIP(纯前端)     部分      ❌        ✅     部分      ❌          低但要浏览器
```

结论：**没有单一项目覆盖全部，但 IPure 覆盖了 80% 的"你想知道的事"**，
剩下 20%（DNS 泄露、真实 HTTP 可达）用 egress-check 在 PC 侧补，不必上路由器。

---

## 2. 实测数据（方案可行性证据）

本机直接调用 `GET https://ipure.dev/api/lookup`（无 key）：

```
出口 IP: 43.207.173.52
purity:  29/100（高风险）  confidence: high
usageType: hosting   nativeType: broadcast
flags: isProxy=true, isVpn=true, isHosting=true
扣分项: 机房IP(+25) 已知VPN(+20) 广播IP(+15) AWS云段(+8) rDNS主机特征(+6)
scenarios: ai=50(勉强) social=50 streaming=50 gaming=50 ecommerce=50 email=56
reportUrl: https://ipure.dev/ip/43.207.173.52
```

**这证明**：餐厅级"快"的节点，实际可能是高风险机房 IP —— 正是当前 ocspeed 盲区。

IPure API 关键字段（已验证存在）：
`risk.purity / risk.confidence / risk.factors[].points / usageType / nativeType /
flags / blocklists / abuse / scenarios[].score+levelLabel+reason / feedback /
reportUrl / stale`。调用限制：30 次/分钟，新 IP 每天 5 次实时查询。

---

## 3. 目标形态（用户视角）

### 3.1 Claude 里（主要交互）
```
我:  /node-audit 当前节点
AI:  ── 节点 L1|新加坡01|中转 ─────────────
     延迟 412ms · 纯净度 29/100（高风险 · high 置信）
     类型 机房/AWS · 广播IP · VPN出口
     AI 场景 50/100「勉强可用」—— 机房IP是主要扣分
     建议：适合跑脚本，不适合登录 Claude/ChatGPT；换住宅节点
     报告: https://ipure.dev/ip/43.207.173.52
     ⚠️ 边界：仅公开数据源可见的IP层风险，不含平台内部风控/账号历史
```

```
我:  /node-audit rank --scenario ai --top 5
AI:  [表格] 节点 | 延迟 | 纯净度 | AI场景 | 结论 —— 按 AI 场景排序，不是按延迟
```

### 3.2 WebUI 里（次要，看板）
ocspeed 页面新增「节点体检」折叠面板：最近一次各节点 purity / 场景分 / 主要扣分，
数据来自 `$DATA/node-profile.jsonl`；无数据时显示"请用 Claude `/node-audit` 生成"。

---

## 4. 架构（三端职责严格分离）

```
┌─ Claude Code / Desktop ────────────────────────────────┐
│ Skill: node-audit                                      │
│   /check   /rank --scenario   /explain   /router-diag  │
│ 编排: 读 router 状态 → 拿节点出口IP → 调 IPure → 解释  │
└──────┬──────────────────┬──────────────────────────────┘
       │ MCP               │ MCP (read-only)
       ▼                   ▼
┌──────────────────┐  ┌──────────────────────────────────┐
│ IPure MCP        │  │ ocspeed-router MCP（新建）        │
│ inspect_ip       │  │ get_status / get_node_profiles / │
│ assess_for_use   │  │ get_failover_events (只读)       │
│ compare_egress   │  │ 经 SSH dispatcher 白名单          │
└──────────────────┘  └──────────────────────────────────┘
                              │ 读文件/API
                              ▼
┌─────────────────────────────────────────────────────────┐
│ 路由器 OpenClash (busybox)                             │
│ speedswitch.sh: 每轮对 Top5 节点 → mihomo controller   │
│   切节点 → curl ipure.dev/api/lookup → 写 profile.jsonl│
│ ocspeed.lua /status 增加 profiles 字段                 │
└─────────────────────────────────────────────────────────┘
```

---

## 5. 实施步骤（每步可独立验收）

### Step 0 — 建 Skill 骨架（PC 侧，零风险，先做）
- 目录：`skills/node-audit/`（放 nros-panel 仓库，与 ocspeed 同源）
- 文件：`SKILL.md`（触发词、工作流、边界声明）、`.mcp.json`（注册 IPure MCP）
- 核心脚本 `scripts/node_audit.py`（Python 标准库，仅 PC）：
  - `check <ip>`：GET ipure.dev/api/lookup → 打印可解释报告（分数/类型/扣分项/场景/报告链接/边界）
  - `rank --scenario ai --top 5 <ip1> <ip2>...`：逐个查（间隔 1s 避限流）→ 按场景分排序
  - `compare <ip1> <ip2>`：并排对比
- **验收**：`python node_audit.py check 43.207.173.52` 输出与实测一致

### Step 1 — 注册 IPure MCP + 写 SKILL.md 工作流
- `.mcp.json`：`ipure` → `https://ipure.dev/mcp`（Streamable HTTP，无 key）
- SKILL.md 明确：先查 ocspeed 当前节点出口 IP（`get_status`）→ 再 `inspect_ip` → 报告
- **验收**：Claude Code 里 `/node-audit 当前节点` 能端到端跑通

### Step 2 — ocspeed-router 只读 MCP（安全边界）
- 参考 `Alethephobe/openwrt-mcp` 的 SSH dispatcher 白名单：
  - 工具：`get_ocspeed_status`（读 Lua status API 或 speedswitch.sh status 输出）
  - `get_node_profiles`（读 `$DATA/node-profile.jsonl`）
  - `get_failover_events`（读 v3.5 的 JSONL）
- **只读**：无任何写/切节点工具；要切节点去 WebUI
- **验收**：Claude 能读到路由器状态；尝试写操作被 dispatcher 拒绝

### Step 3 — 路由器端轻量采集（灰度开关 `purity_enable=0`）
- `speedswitch.sh` 新增子命令 `purity`：
  - 从 `/proxies` 读候选节点 → 逐个用 controller 切到探针组 →
    `curl -s https://ipure.dev/api/lookup` → 提取 purity/scenario → 写 JSONL
  - 缓存 24h（同 IP 不重复查），失败写 `unknown` 不阻塞
- `ocspeed.lua /status` 增 `profiles`；`docs` 不变
- **验收**：开 `purity_enable=1` 跑 24h，原测速/故障转移不受影响，JSONL 有数据

### Step 4 — WebUI「节点体检」面板
- `ocspeed.htm` 加 `<details>`：表格显示节点 / 延迟 / purity / 场景分 / 主要扣分 / 报告链接
- **验收**：无 profile 显示空态；status 接口不 500

### Step 5 — 决策闸门（最后，默认关）
- UCI：`purity_gate_enable=0`、`min_purity=50`、`forbid_hosting_for_ai=0`
- 切节点候选先按 purity/场景过滤，再从"干净且快"里选
- **验收**：离线回放对比开启前后的误切率/AI 验证码率

### 可选 Step 6 — 深度检测（仅在需要时）
- 把 `egress-check.py` 放 PC 侧作为 Skill 的备选工具：`--verdicts --history --compare`
- `node-quality`（Go）作为"AI/流媒体解锁深度检测"独立工具，不集成进路由器

---

## 6. 风险与边界（必须写进 SKILL.md）

1. **限流**：IPure 30/min，新 IP 每天 5 次实时 → 批量查间隔 1s，缓存 24h
2. **隐私**：只发出口 IP，绝不发订阅内容/账号/密钥
3. **纯净度 ≠ 安全**：Skill 每次声明"看不到平台内部风控、账号历史、设备指纹、是否独享"
4. **机房 IP 不是绝对坏**：场景化判定，AI/social 严格，email/下载宽松
5. **MCP 只读**：Claude 不直接切节点，避免误操作断网

---

## 7. 完成标准（Definition of Done）

- [ ] `skills/node-audit/SKILL.md` + `.mcp.json` + `scripts/node_audit.py` 入库并推送
- [ ] Claude Code 里自然语言问「当前节点适合 Claude 编程吗」→ 得到可解释报告（含边界声明）
- [ ] `GET /status` 返回 `profiles`；WebUI 有节点体检面板
- [ ] `speedswitch.sh purity` 在路由器跑通，24h 不影响原测速
- [ ] 所有新功能有 UCI 开关，默认关，可灰度回滚