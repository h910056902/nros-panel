# ocspeed × Claude 节点纯净度/合适度检测 —— 专业增强方案

> 调研日期：2026-11-29。目标：把 ocspeed 从「只测延迟」升级为
> **「节点是否干净、是否适合你的用途、为什么不适合」**的专业节点评估系统，
> 并用 Claude Agent Skills + MCP 把它接进 AI 工作流。

---

## 0. 一句话结论

当前 ocspeed（v3.4）只回答「哪个节点快、故障了怎么切」，但**不回答**：
- 这个节点的出口 IP 干不干净？是不是机房 IP / VPN 出口 / 上过黑名单？
- ChatGPT / Claude / Gemini 会不会因为这个 IP 被风控或地区限制？
- 它适合「注册账号」还是「看流媒体」还是「写代码」？
- 有没有 DNS 泄露、假出口、X-Forwarded-For 泄露？

本方案把**延迟质量**（已有）+ **IP 纯净度** + **分场景合适度** + **出口真实性** +
**Claude 可调用性**合成一个可解释、可灰度的专业系统。

---

## 1. GitHub 调研结论（可直接借鉴的现成能力）

| 项目 | ⭐ | 能借鉴什么 | 链接 |
|---|---|---|---|
| **minner-fun/ipure-skills** | 新 | 0-100 纯净度评分、住宅/机房、原生/广播、VPN/Tor、黑名单、滥用历史、**6 大场景合适度**、MCP server（`inspect_ip` / `assess_ip_for_use_case` / `compare_egress_ips`）。免费无 key，实测可用 | github.com/minner-fun/ipure-skills |
| **LiHuan02/egress-check** | 新 | 单文件 CLI：出口 IP/Geo/ASN、匿名等级、DNS 是否远程解析、6 大 AI 服务 verdicts、订阅全节点评分排名、JSONL history + compare | github.com/LiHuan02/egress-check |
| **tsix2019/safeIP** | 2 | 纯前端多源分流检测：AI 服务看到的国家、WebRTC/DNS 泄露、IP 评分、指纹/时区一致性、全球 ping | github.com/tsix2019/safeIP |
| **xiecang/node-quality** | 15 | Go 双内核（mihomo + sing-box）真实流量评估、17 项 AI/流媒体解锁检测、强类型筛选、故障归因 | github.com/xiecang/node-quality |
| **Alethephobe/openwrt-mcp** | 新 | **只读 MCP** 经 SSH dispatcher 给 Claude 暴露路由器状态，严格白名单、无写权限——正好是「Claude 看路由器」的安全范式 | github.com/Alethephobe/openwrt-mcp |
| **jacklv-coder/ipcheck** | 2 | 针对 Claude Code / Codex 的真实服务路由：TTFB/P95/抖动/代理路径/coding readiness，零依赖 | github.com/jacklv-coder/ipcheck |
| **canerinali/egress-tap** | 2 | 记录 AI Agent 实际访问域名，生成最小权限网络白名单 | github.com/canerinali/egress-tap |

**实测**：直接调用 `https://ipure.dev/api/lookup`（无 key）成功，返回 `risk.purity`、usageType、flags、
6 个 scenarios、reportUrl。当前本机出口 IP `43.207.173.52` 纯净度 **29（高风险 / hosting / proxy / vpn）**。
说明方案的数据源是**真实可用且零门槛**的。

---

## 2. 核心设计：四维节点画像 + 场景化决策

把每个节点从「一个延迟数字」升级为四个维度：

```
节点画像 = {
  perf:   延迟 / 抖动 / 吞吐 / 丢包        ← ocspeed 现有
  purity: IP 纯净度 / 类型 / 黑名单 / 滥用   ← IPure（新增）
  egress: 出口一致性 / 匿名度 / DNS泄露 / 服务可达 ← egress-check（新增）
  fit:    分场景合适度（AI/社交/流媒体/游戏/电商/邮件） ← IPure scenarios（新增）
}
```

### 2.1 评分公式（可解释，不用黑箱）

总分 = 加权和，**每一种扣分都能追溯到信号和数据源**：

| 维度 | 权重（示例） | 信号 |
|---|---|---|
| 延迟/稳定性 40% | 初赛 gstatic 延迟 + 决赛 gemini 延迟 + 抖动 | ocspeed 现有 |
| 纯净度 30% | IPure purity + 机房/代理/VPN 标记 + 黑名单命中 | IPure API |
| 出口真实性 15% | 声明地区 vs 实际 Geo/ASN、DNS 远程解析、无 XFF 泄露 | egress-check |
| 场景合适度 15% | 使用场景对应的 IPure scenario score | IPure API |

**场景可切换权重**：用户选「AI 编程」→ AI+延迟权重升高；选「流媒体」→ streaming+地区权重升高。
这比单纯「最快节点」专业得多：机房 IP 即使 20ms，也会因为 `scenario.ai=restricted` 被排除。

### 2.2 硬性排除规则（hard veto，不参与加权）

以下任一命中即排除出「AI 编程候选池」（可配置）：
- `risk.purity < 50`
- `usageType == hosting` 且 场景 = AI / social
- flags 中 `isTor` / `isVpn` 且非住宅出口
- blocklists 有非 benign 命中
- 出口国家与允许地区不符（如只接受 US/JP/SG）

---

## 3. 系统架构（三端协同）

```
┌─────────────────────────────────────────────────────────────┐
│ Claude Code / Desktop（用户）                              │
│  · Skill: /check-node <name|ip>                            │
│  · Skill: /rank-nodes --scenario ai                        │
│  · MCP: ipure + ocspeed-router (read-only)                 │
└───────────────┬──────────────────────────────┬──────────────┘
                │ MCP tools                     │ SSH (read-only dispatcher)
                ▼                               ▼
┌───────────────────────────────┐   ┌───────────────────────────────┐
│ IPure MCP / HTTP API          │   │ 路由器（OpenClash）           │
│ · inspect_ip                  │   │ · openwrt-mcp（只读）         │
│ · assess_ip_for_use_case      │   │ · ocspeed.lua status API      │
│ · compare_egress_ips          │   │ · speedswitch.sh              │
└───────────────────────────────┘   └───────────────────────────────┘
                │                               │
                └──────────┬────────────────────┘
                           ▼
              ┌─────────────────────────────────┐
              │ ocspeed 本地评测引擎             │
              │ · 每轮对 Top-N 节点记录画像       │
              │ · 写入 $DATA/node-profile.jsonl   │
              │ · WebUI 展示纯净度/合适度/排名     │
              └─────────────────────────────────┘
```

### 3.1 路由器端（busybox 友好，不引入 Python）

- `speedswitch.sh` 每轮全量测速后，对 Top-N（默认 5）节点的**出口 IP** 做 HTTP 调用：
  - 通过 mihomo controller 把节点切到探针组 → 用 `curl` 请求 `ipure.dev/api/lookup`
  - 失败不阻塞主流程，记 `unknown` 且不参与评分（避免 IPure 限流拖垮测速）
- 新增 `$DATA/node-profile.jsonl`：每行一个节点快照（ts / name / ip / purity / usageType / flags / scenarios / latency / verdicts / reason）
- 保留现有 gstatic/gemini 测速，纯净度作为**切换决策的新闸门**

### 3.2 Claude Skill 层（PC 侧，不是路由器）

新增 Skill `ocspeed-node-audit`（可直接 fork `ipure-skills` 的写法）：
- `/check-node <节点名>`：读 ocspeed status → 拿到出口 IP → 调 IPure MCP → 输出可解释报告
- `/rank-nodes --scenario ai --top 5`：对候选节点批量评分排名
- `/explain-switch <事件id>`：结合 v3.5 JSONL 故障历史解释「为什么切/为什么没切」
- `/router-diag`：通过 openwrt-mcp（只读）看 WAN/DNS/路由/OpenClash 状态

关键是**边界声明**：Skill 每次输出都要说明「这是公开数据源能看到的 IP 层面风险，
看不到平台内部风控、账号历史、设备指纹」，不说「保证不封」。

### 3.3 MCP 层

- **IPure MCP**（现成）：`https://ipure.dev/mcp`，无 key，直接注册
- **ocspeed-router MCP**（新建，参考 openwrt-mcp 只读架构）：
  - 工具：`get_ocspeed_status` / `get_node_profiles` / `get_failover_events` / `get_openclash_proxies`
  - 传输：stdio 或 SSH dispatcher 白名单（不放写操作，切节点仍由 LuCI 完成）
  - 风险：只读 MCP 不能切节点，所有写操作留在 WebUI 人工确认

---

## 4. 分场景能力矩阵（专业性的体现）

| 场景 | 重点信号 | 排除信号 | 推荐节点画像 |
|---|---|---|---|
| AI 编程（Claude/Codex/Gemini） | AI verdicts 可达、TTFB/P95、地区支持 | hosting/VPN 标记、`scenario.ai=restricted`、验证码 | 住宅/商业 ISP、原生 IP、低抖动 |
| 社交注册（X/Discord/TG） | 住宅/移动 IP、未被滥用 | 机房 IP、代理标记、黑名单、注册频率异常 | 住宅或移动、低 abuse |
| 流媒体（Netflix/YouTube） | 地区解锁、原生 IP | 广播 IP、地区不符 | 原生 IP、目标地区正确 |
| 游戏（Steam/PSN） | 低延迟、ASN 质量 | VPN/relay、高抖动 | 低延迟、稳定 ASN |
| 电商/广告账号 | 住宅 IP、独享性 | 数据中心、代理、ISP 类型不匹配 | 住宅/移动 + 低 abuse |
| 邮件发送 | IP 信誉、黑名单 | Spamhaus 命中、滥用历史 | 干净历史 + 低滥用 |

这张表直接进入 ocspeed WebUI：用户选「AI 编程」，节点列表按该场景分数排序，
而不是统一按延迟排序。

---

## 5. 实施路线（每阶段可独立验收）

### 阶段 A：数据与 API 原型（PC 端，零风险）
1. 写独立脚本 `scripts/node_audit.py`（Python，仅 PC 侧），输入节点名/IP → 调 IPure API → 输出 JSON/表格
2. 复用 egress-check 的 `--subscription --verdicts --history --compare` 模式，验证对本机订阅可用
3. 产出 `docs/node-audit-usage.md`，不碰路由器

### 阶段 B：Claude Skill + MCP（PC 端）
1. 建 Skill `ocspeed-node-audit`（SKILL.md + 脚本），支持 `/check-node`、`/rank-nodes`、`/explain-switch`
2. 注册 IPure MCP（`.mcp.json`），可选建只读 ocspeed-router MCP
3. 验收：在 Claude Code 里用自然语言问「当前节点适合 Claude 编程吗」，Skill 返回可解释报告

### 阶段 C：路由器端采集（低风险，灰度）
1. `speedswitch.sh` 加 `purity_enable=0`（默认关）：Top-N 节点切到探针组后查 IPure，写 `node-profile.jsonl`
2. `ocspeed.lua` 的 `/status` 返回 `profiles`；`ocspeed.htm` 加「节点体检」Tab 展示纯净度/合适度
3. 验收：开 `purity_enable=1` 观察 24h，确认 IPure 限流不影响原测速

### 阶段 D：决策闸门（谨慎）
1. 把纯净度/场景分数作为**切换过滤器**：`min_purity=50` + `forbid_hosting_for_ai=1`（默认关）
2. 与 v3.4 故障转移联动：只从「干净且快」的候选里切
3. 验收：离线回放 history.log + node-profile.jsonl，对比误切率和 AI 服务可用性

### 阶段 E：自适应与安全
1. 根据使用中反馈（captcha / 429 / 风控）动态调整节点分数（参考 IPure `feedback` 字段）
2. 只读 MCP + 审计日志：Claude 只读，不直接切节点；每次 AI 建议切换都留痕

---

## 6. 风险与边界

| 风险 | 缓解 |
|---|---|
| IPure 限流（30/min，新 IP 每天 5 次实时） | 只查 Top-N，缓存结果 24h，失败不阻塞 |
| 免费 API 的隐私 | 只发出口 IP，不发订阅内容/账号/密钥 |
| 机房 IP 不一定不能用 | 场景化判定，AI/social 严格，邮件/下载宽松 |
| 纯净度≠账号安全 | Skill 每次声明：看不到平台内部风控、设备指纹、账号历史 |
| Claude MCP 写权限 | ocspeed-router MCP 只读；切换只在 WebUI 人工确认 |

---

## 7. 下一步建议

先做 **阶段 A 原型**：在 PC 上写 `node_audit.py` 调用 IPure + egress-check，
拿当前订阅验证：列出「Top5 最快节点」中哪些其实是机房/VPN/黑名单 IP。
这一步不碰路由器、不改变任何线上行为，但能立刻证明方案价值。

确认数据有用后，再做 **阶段 B 的 Claude Skill**，把「节点体检」变成你日常可直接调用的能力。