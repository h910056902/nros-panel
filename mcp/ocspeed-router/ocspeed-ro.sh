#!/bin/sh
# ocspeed-router 只读 SSH dispatcher —— 放到路由器 /usr/bin/ocspeed-ro.sh
# 配合 authorized_keys 的 command="/usr/bin/ocspeed-ro.sh" 使用（Dropbear）。
# 严格白名单：只执行下面列出的只读命令，其余一律拒绝。
# 绝不包含写操作 / 切节点 / uci set —— 这些只能在 LuCI WebUI 人工做。

LOG=/var/log/ocspeed.log
DATA=/etc/openclash-helper
HELPER=/usr/libexec/openclash-helper
SPEED=$HELPER/speedswitch.sh

case "$SSH_ORIGINAL_COMMAND" in
  "ocspeed status")
    [ -x "$SPEED" ] && exec "$SPEED" status
    echo '{"error":"speedswitch.sh not found"}'; exit 1 ;;
  "ocspeed profiles")
    cat "$DATA/node-profile.jsonl" 2>/dev/null || echo '(暂无数据)' ;;
  "ocspeed events")
    cat "$DATA/failover.jsonl" 2>/dev/null || echo '(暂无数据)' ;;
  "ocspeed proxies")
    # 只读取代理组概览；secret 从 UCI 动态取，绝不回显
    _port=$(uci -q get openclash.config.cn_port 2>/dev/null); [ -z "$_port" ] && _port=9090
    _sec=$(uci -q get openclash.config.dashboard_password 2>/dev/null)
    curl -s -m 8 -H "Authorization: Bearer $_sec" "http://127.0.0.1:$_port/proxies" 2>/dev/null \
      | head -c 4000 || echo '(controller 不可达)' ;;
  "")
    echo "No command specified (read-only dispatcher)"; exit 1 ;;
  *)
    echo "Command not allowed: $SSH_ORIGINAL_COMMAND" >&2; exit 1 ;;
esac