---
name: node-audit
description: 节点纯净度与合适度检测 —— 用 IPure 判断「这个代理/节点干不干净、适不适合 Claude/AI 编程、注册、流媒体、游戏、电商、邮件」。当用户问「当前节点能不能用」「这个 IP 干不干净」「是不是机房/VPN/住宅 IP」「为什么老弹验证码/被风控」「这几个节点用哪个」，或在用代理跑账号/AI 任务前需要预检出口 IP 时使用。结合 ocspeed 的路由器数据给出可解释、带边界声明的结论。基于免费 IPure 接口，无需 API key。
license: MIT
---

# 节点纯净度/合适度检测（ocspeed × IPure）

回答一个问题：**这个出口 IP 干不干净、适不适合我即将做的事？**
每扣一分都能追溯到判据和数据源；每次都说明检测边界。

## 何时用

- 「当前 ocspeed 节点适合 Claude / Codex / ChatGPT 吗？」
- 「这个机场节点是不是机房 IP / VPN 出口 / 上过黑名单？」
- 「为什么这个节点老弹验证码 / 账号被风控？」
- 「这几个 IP 哪个适合注册 X / 看 Netflix / 打 Steam / 发邮件？」

## 何时不要用

- DNS 配置、网站部署、单纯网络不通的排障（用路由诊断）
- 需要平台**内部**风控数据的问题（「我的账号是不是被标记了」）

## 数据源与工具

1. **IPure MCP**（首选）：`https://ipure.dev/mcp`，无 key，Streamable HTTP。
   - `inspect_ip` —— 单 IP 评分、类型、标记、黑名单、场景、未知项
   - `assess_ip_for_use_case` —— 单 IP 对某场景是否合适
   - `compare_egress_ips` —— 2-5 个候选 IP 对比排名
2. **本地脚本**（无 MCP 时）：`python skills/node-audit/scripts/node_audit.py check|rank|compare`
   - 标准库，24h 缓存，查询间隔 ≥1.2s（IPure 限流 30/min）
3. **路由器状态**（可选）：ocspeed-router MCP（只读）读当前节点/出口 IP。

## 工作流

### A. 检查当前节点
1. 若装了 ocspeed-router MCP，先 `get_status` 拿当前节点名；
   需要出口 IP 时再决定用哪种方式获取（见下）。
2. 拿到出口 IP 后：优先 `inspect_ip`（MCP），或 `python node_audit.py check <IP>`。
3. 按下面「怎么回答」输出。

### B. 排名候选节点
1. 收集候选出口 IP。
2. `python node_audit.py rank --scenario <ai|social|streaming|gaming|ecommerce|email> --top 5 IP...`
   （或 MCP `compare_egress_ips`，传入 use_case）。
3. **按场景分排序，不是按纯净度总分、也不是按延迟** —— 机房 IP 打邮件没问题，登 AI 是大忌。

### C. 解释 ocspeed 切换
1. 用 ocspeed-router MCP `get_failover_events` 读最近事件。
2. 结合 node-profile 里的 purity/scenario 说明「为什么切 / 为什么不切」。

## 获取出口 IP 的原则

- 查**指定 IP**：`ipure.dev/api/lookup?ip=<IP>`。
- 查**调用方自己的出口**：不带 `ip` 参数（永远不需要人机验证）。
- 代理节点的出口 IP 必须**从该节点发出请求**才能得到 —— 本机直连查到的是本机出口，不是节点出口。
  可用 ocspeed 的探针（切节点后 curl）或 egress-check（PC 侧）获取。
- 只发送出口 IP；**绝不发送订阅内容、账号、密钥**。

## 怎么回答用户

1. 先给纯净度分数、档位、一句话结论（如 `29/100 高风险`）。
2. 给场景合适度：`ai/social/streaming/gaming/ecommerce/email`，各自分数+档位+主要问题。
3. 用 points 最大的 2-3 条判据解释原因（机房 IP / VPN / 黑名单 / 广播 IP 等）。
4. 有 `vpnOperator`、黑名单命中、数据源失败、未知项时要提到。
5. **每次都要说明边界**（见下），并附 `reportUrl`。
6. 不要说「安全」「保证不被封」「一定过风控」；要说「已检测维度未发现风险信号」。

## 边界声明（每次必带）

> 本报告仅反映查询时刻公开/合作数据源可见的 IP 层风险，
> 看不到平台内部风控、账号历史、设备指纹、IP 是否独享、关联过哪些账号。
> 纯净度高不等于账号安全，低也不等于一定不能用。

## API 限制

- 30 次/分钟；库里没有的新 IP 每个来源 IP 每天 5 次实时查询。
- `429` → 按 Retry-After 等待；`403 verification_required` →
  让用户打开 reportUrl 做一次人机验证，之后该 IP 入库可直连。
- 不要用 `refresh=1`（一定要求验证）。

完整接口文档：https://ipure.dev/docs/api · OpenAPI：https://ipure.dev/openapi.json
## 深度检测（可选，Step 6）

IPure 只回答 IP 层风险。若需要**退出真实性 / DNS 泄露 / AI 服务实测可达 / 订阅全节点排名**，
用 egress-check（Python 标准库，PC 侧按需下载，不进路由器）：

```sh
python scripts/fetch_egress_check.py            # 下载到 ~/.cache/ocspeed-node-audit/tools/
EC=$(python scripts/fetch_egress_check.py --path)
python "$EC" --subscription <clash.yaml> --verdicts --json \
  --history <history.jsonl> --compare <history.jsonl>
```

它输出：exit IP/Geo/ASN、匿名等级（elite/anonymous/transparent）、DNS 远程/本地解析、
6 大服务 verdict（Gemini/Claude/ChatGPT/YouTube/GitHub/Google）、全节点评分排名、
history 变化对比。凭证不会打印（只显示 scheme://host:port）。

何时用：a) 用户要「实测能不能登 Claude/ChatGPT」而非只看 IP 画像；
b) 怀疑 DNS/WebRTC 泄露；c) 要在整个订阅里挑最合适的节点。
更重的 17 项 AI/流媒体解锁检测用 `xiecang/node-quality`（Go），独立运行，不集成进 ocspeed。