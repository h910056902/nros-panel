# ocspeed-router MCP（只读）

让 Claude Code 只读地访问路由器 ocspeed 状态 / 节点画像 / 故障事件。
**没有写工具** —— 切节点、改配置只能在 LuCI WebUI 人工完成。

## 文件

- `server.py` —— stdio MCP server（零依赖，标准库）
- `ocspeed-ro.sh` —— 路由器端 SSH dispatcher（白名单）

## 路由器侧安装（一次性）

1. 上传 dispatcher 并设权限：
   ```sh
   # 在 PC 上
   scp mcp/ocspeed-router/ocspeed-ro.sh root@192.168.66.1:/usr/bin/ocspeed-ro.sh
   # 在路由器上
   chmod 0755 /usr/bin/ocspeed-ro.sh
   ```
2. 生成专用只读密钥（PC 上）：
   ```sh
   ssh-keygen -t ed25519 -f ~/.ssh/ocspeed_ro_ed25519 -N "" -C "ocspeed-ro"
   ```
3. 把公钥加到路由器 `/etc/dropbear/authorized_keys`，**前面加 command= 限制**：
   ```sh
   command="/usr/bin/ocspeed-ro.sh" ssh-ed25519 AAAA... ocspeed-ro
   ```
   （Dropbear 的 `command=` 强制只运行 dispatcher；已实测可挡 shell 逃逸和子命令注入）

## 注册到 Claude Code

在本仓库根目录 `.mcp.json` 已包含 `ocspeed-router` 条目。若要手动加：

```sh
claude mcp add ocspeed-router -- \
  python <repo>/mcp/ocspeed-router/server.py
```

环境变量（可选）：
`OCSPEED_ROUTER_HOST` / `OCSPEED_ROUTER_USER` / `OCSPEED_ROUTER_PORT` / `OCSPEED_ROUTER_KEY`

## 安全边界

- 严格白名单：`ocspeed status|profiles|events|proxies` 四条，其余拒绝
- 无写工具：MCP 里没有任何 switch/save/enable 之类的工具
- secret 只用于读 controller，不回显、不写日志