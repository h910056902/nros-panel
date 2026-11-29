#!/usr/bin/env python3
"""ocspeed-router MCP server -- READ-ONLY access to the router for Claude.

Minimal stdio MCP implementation (newline-delimited JSON-RPC 2.0), standard
library only -- no pip install needed. Security model follows
Alethephobe/openwrt-mcp: a dedicated SSH key restricted with Dropbear's
``command=`` option runs a whitelist dispatcher on the router. This server
never sends arbitrary shell; it only maps tool names to fixed dispatcher
subcommands. There are deliberately NO write/switch tools -- changing
nodes stays a human action in the LuCI WebUI.

Config (environment variables):
    OCSPEED_ROUTER_HOST   default 192.168.66.1
    OCSPEED_ROUTER_USER   default root
    OCSPEED_ROUTER_PORT   default 22
    OCSPEED_ROUTER_KEY    default ~/.ssh/ocspeed_ro_ed25519

Tools:
    get_ocspeed_status     ocspeed status JSON (running/enabled/current/...)
    get_node_profiles      node purity profiles (node-profile.jsonl)
    get_failover_events    failover decision events (failover.jsonl)
    get_openclash_proxies  proxy group overview (read-only)
"""

import json
import os
import subprocess
import sys

HOST = os.environ.get("OCSPEED_ROUTER_HOST", "192.168.66.1")
USER = os.environ.get("OCSPEED_ROUTER_USER", "root")
PORT = os.environ.get("OCSPEED_ROUTER_PORT", "22")
KEY = os.environ.get("OCSPEED_ROUTER_KEY",
                     os.path.join(os.path.expanduser("~"), ".ssh",
                                  "ocspeed_ro_ed25519"))
PROTOCOL_VERSION = "2024-11-05"

# tool name -> fixed dispatcher subcommand (never user-controlled)
TOOL_COMMANDS = {
    "get_ocspeed_status": "ocspeed status",
    "get_node_profiles": "ocspeed profiles",
    "get_failover_events": "ocspeed events",
    "get_openclash_proxies": "ocspeed proxies",
}

TOOLS = [
    {
        "name": "get_ocspeed_status",
        "description": "Read ocspeed status JSON: running, enabled, failover, current node, interval, backup. Read-only.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_node_profiles",
        "description": "Read node purity/suitability profiles as JSONL (ts, node, ip, purity, usageType, scenarios, reason). Read-only.",
        "inputSchema": {"type": "object", "properties": {
            "tail": {"type": "integer", "description": "Only the last N entries (default 20)"}
        }, "additionalProperties": False},
    },
    {
        "name": "get_failover_events",
        "description": "Read structured failover decision events as JSONL (switch/rollback/skip-*). Read-only.",
        "inputSchema": {"type": "object", "properties": {
            "tail": {"type": "integer", "description": "Only the last N entries (default 20)"}
        }, "additionalProperties": False},
    },
    {
        "name": "get_openclash_proxies",
        "description": "Read OpenClash/Mihomo proxy groups overview via ocspeed controller. Read-only.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def eprint(*a):
    print(*a, file=sys.stderr, flush=True)


def run_dispatcher(subcommand, timeout=20):
    """Run one whitelisted subcommand on the router via restricted SSH key."""
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
           "-o", "StrictHostKeyChecking=accept-new",
           "-p", str(PORT), "-i", KEY,
           "%s@%s" % (USER, HOST), subcommand]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("SSH 超时（%ss）：%s" % (timeout, subcommand))
    except FileNotFoundError:
        raise RuntimeError("本机没有 ssh 命令；请安装 OpenSSH 客户端")
    out = proc.stdout.decode("utf-8", "replace")
    err = proc.stderr.decode("utf-8", "replace")
    if proc.returncode != 0:
        raise RuntimeError("SSH rc=%s: %s" % (proc.returncode, err.strip()[:300] or out.strip()[:300]))
    return out


def tail_lines(text, n):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if n:
        lines = lines[-n:]
    return "\n".join(lines)


def call_tool(name, arguments):
    if name not in TOOL_COMMANDS:
        raise RuntimeError("未知工具（只读白名单）：" + name)
    raw = run_dispatcher(TOOL_COMMANDS[name])
    if name in ("get_node_profiles", "get_failover_events"):
        raw = tail_lines(raw, (arguments or {}).get("tail", 20))
        if not raw.strip():
            raw = "(暂无数据)"
    return raw.strip() or "(空)"


def respond(req_id, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(req):
    method = req.get("method")
    params = req.get("params") or {}
    req_id = req.get("id")

    if method == "initialize":
        respond(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "ocspeed-router-readonly", "version": "1.0.0"},
        })
    elif method == "notifications/initialized":
        return  # notification, no response
    elif method == "ping":
        respond(req_id, {})
    elif method == "tools/list":
        respond(req_id, {"tools": TOOLS})
    elif method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            text = call_tool(name, arguments)
            respond(req_id, {"content": [{"type": "text", "text": text}],
                             "isError": False})
        except RuntimeError as exc:
            respond(req_id, {"content": [{"type": "text", "text": str(exc)}],
                             "isError": True})
    else:
        respond(req_id, error={"code": -32601, "message": "Method not found: %s" % method})


def main():
    eprint("[ocspeed-router MCP] read-only; host=%s user=%s port=%s key=%s" %
           (HOST, USER, PORT, KEY))
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            respond(None, error={"code": -32700, "message": "Parse error"})
            continue
        try:
            handle(req)
        except Exception as exc:
            respond(req.get("id"), error={"code": -32603,
                                          "message": "Internal error: %s" % exc})


if __name__ == "__main__":
    main()