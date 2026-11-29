#!/usr/bin/env python3
"""node_audit.py -- explainable node purity / suitability audit via IPure.

Standard library only. Runs on the PC (not the router). Talks to
https://ipure.dev/api/lookup (free, no API key). Never sends subscription
contents, account data or credentials -- only an exit IP address.

Commands:
    check [IP]                     audit one IP (omit IP = caller's own egress)
    rank --scenario ai --top 5 IP...   rank IPs by scenario suitability
    compare IP1 IP2 [IP3...]       side-by-side comparison
    cache                          show cache stats
    clear-cache                    delete cached reports

Options:
    --json               emit machine-readable JSON
    --no-cache           bypass the 24h cache
    --gap SECONDS        delay between lookups (default 1.2, IPure limit 30/min)

Boundary: IPure reports public/cooperative data-source signals at query time.
It cannot see platform-internal reputation, account history, device
fingerprints, or whether an IP is truly dedicated. Never claim "safe" or
"guaranteed not banned"; say "no risk signal in the checked dimensions".
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import urllib.parse
from datetime import datetime, timezone

API = "https://ipure.dev/api/lookup"
UA = "ocspeed-node-audit/1.0 (+https://github.com/h910056902/nros-panel)"
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".cache", "ocspeed-node-audit")
CACHE_TTL = 24 * 3600
SCENARIOS = ("ai", "social", "streaming", "gaming", "ecommerce", "email")
GRADES = [(95, "极佳"), (85, "纯净"), (70, "一般"), (50, "可疑"), (25, "高风险")]


def eprint(*a):
    print(*a, file=sys.stderr)


def grade(purity):
    for threshold, label in GRADES:
        if purity >= threshold:
            return label
    return "极高风险"


def cache_path(ip):
    safe = "".join(c if c.isalnum() or c in ".:_-" else "_" for c in ip)
    return os.path.join(CACHE_DIR, safe + ".json")


def cache_read(ip):
    try:
        with open(cache_path(ip), "r", encoding="utf-8") as fh:
            entry = json.load(fh)
        if time.time() - entry.get("cached_at", 0) < CACHE_TTL:
            return entry["data"]
    except Exception:
        pass
    return None


def cache_write(ip, data):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = cache_path(ip) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"cached_at": time.time(), "data": data}, fh,
                      ensure_ascii=False)
        os.replace(tmp, cache_path(ip))
    except Exception as exc:
        eprint("[warn] cache write failed:", exc)


def lookup(ip=None, no_cache=False):
    """Return IPure JSON dict, from cache or live API."""
    if ip and not no_cache:
        hit = cache_read(ip)
        if hit is not None:
            hit = dict(hit)
            hit["_from_cache"] = True
            return hit
    url = API + ("?ip=" + urllib.parse.quote(ip) if ip else "")
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            err = json.loads(body)
        except Exception:
            err = {}
        if exc.code == 429:
            raise RuntimeError("IPure 限流 (429)：请稍后重试或增大 --gap") from exc
        if exc.code == 403 and err.get("code") == "verification_required":
            raise RuntimeError(
                "IPure 需要浏览器人机验证 (403 verification_required)。"
                "打开报告链接完成验证后接口即可直连：" + err.get("reportUrl", API)
            ) from exc
        raise RuntimeError("IPure HTTP %s: %s" % (exc.code, body[:200])) from exc
    except Exception as exc:
        raise RuntimeError("IPure 请求失败：%s" % exc) from exc
    data["_from_cache"] = False
    if ip:
        cache_write(ip, data)
    return data


def slim(data):
    """Extract the fields that matter for a decision."""
    risk = data.get("risk") or {}
    flags = [k for k, v in (data.get("flags") or {}).items() if v is True]
    factors = [{"label": f.get("label"), "points": f.get("points"),
                "detail": f.get("detail")}
               for f in risk.get("factors", []) if f.get("points")]
    scenarios = {s.get("id"): {"score": s.get("score"),
                               "level": s.get("level"),
                               "levelLabel": s.get("levelLabel"),
                               "reason": s.get("reason")}
                 for s in data.get("scenarios", [])}
    blocklists = [b.get("label") for b in data.get("blocklists", [])
                  if b.get("listed") and not b.get("benign")]
    unknowns = [u.get("label") for u in data.get("unknowns", [])]
    return {
        "ip": data.get("ip"),
        "purity": risk.get("purity"),
        "grade": grade(risk.get("purity") or 0),
        "confidence": risk.get("confidence"),
        "verdict": risk.get("verdict"),
        "usageType": data.get("usageType"),
        "nativeType": data.get("nativeType"),
        "flags": flags,
        "factors": factors,
        "scenarios": scenarios,
        "blocklists": blocklists,
        "vpnOperator": (data.get("vpnOperator") or {}).get("name"),
        "country": (data.get("geo") or {}).get("country"),
        "asn": (data.get("asn") or {}).get("asn"),
        "org": (data.get("asn") or {}).get("org"),
        "unknowns": unknowns,
        "reportUrl": data.get("reportUrl"),
        "stale": data.get("stale"),
        "cached": data.get("_from_cache", False),
    }


BOUNDARY = ("边界：本报告仅反映查询时刻公开/合作数据源可见的 IP 层风险；"
            "看不到平台内部风控、账号历史、设备指纹、IP 是否独享。"
            "不要说「安全/保证不被封」，应说「已检测维度未发现风险信号」。")


def render_check(s, scenario=None):
    lines = []
    lines.append("── 节点纯净度报告 · %s ──" % (s["ip"] or "自身出口"))
    lines.append("纯净度  %s/100（%s · 置信度 %s）%s" %
                 (s["purity"], s["grade"], s["confidence"],
                  " [缓存]" if s["cached"] else ""))
    lines.append("类型    %s / %s%s" % (
        s["usageType"], s["nativeType"],
        " · VPN:%s" % s["vpnOperator"] if s["vpnOperator"] else ""))
    lines.append("归属    %s · %s · %s" % (s["country"], s["asn"], s["org"]))
    lines.append("标记    %s" % (", ".join(s["flags"]) or "无"))
    if s["blocklists"]:
        lines.append("黑名单  %s" % ", ".join(s["blocklists"]))
    lines.append("结论    %s" % s["verdict"])
    if s["factors"]:
        top = sorted(s["factors"], key=lambda f: abs(f["points"] or 0),
                     reverse=True)[:4]
        lines.append("主要判据：")
        for f in top:
            lines.append("  %+4s  %s —— %s" %
                         (f["points"], f["label"], f["detail"]))
    keys = [scenario] if scenario else SCENARIOS
    lines.append("场景合适度：")
    for k in keys:
        v = s["scenarios"].get(k) or {}
        sc = v.get("score")
        score_txt = ("%s/100" % sc) if sc is not None else "不适用"
        lines.append("  %-10s %-8s %s · %s" %
                     (k, score_txt, v.get("levelLabel") or v.get("level"), v.get("reason")))
    if s["unknowns"]:
        lines.append("未知项  %s" % ", ".join(s["unknowns"]))
    if s["stale"]:
        lines.append("注意    报告较旧，建议网页重新检测")
    if s["reportUrl"]:
        lines.append("报告    %s" % s["reportUrl"])
    lines.append("⚠ " + BOUNDARY)
    return "\n".join(lines)


def cmd_check(args):
    data = lookup(args.ip, args.no_cache)
    s = slim(data)
    if args.json:
        print(json.dumps(s, ensure_ascii=False, indent=2))
    else:
        print(render_check(s, args.scenario))


def cmd_rank(args):
    scenario = args.scenario
    rows = []
    for idx, ip in enumerate(args.ips):
        if idx:
            time.sleep(args.gap)
        try:
            s = slim(lookup(ip, args.no_cache))
            sc = s["scenarios"].get(scenario) or {}
            score = sc.get("score")
            # null score (not_applicable/restricted) -> sort last, never -1/100
            rows.append(((score is not None, score if score is not None else 0), s))
        except RuntimeError as exc:
            eprint("[warn] %s: %s" % (ip, exc))
    rows.sort(key=lambda r: r[0], reverse=True)  # (applicable, score) -> applicable first, then high score
    if args.json:
        print(json.dumps([s for _, s in rows], ensure_ascii=False, indent=2))
        return
    print("── 按「%s」场景排名（不是按延迟）──" % scenario)
    print("%-4s %-18s %-7s %-8s %-10s %s" %
          ("#", "IP", "纯净度", "场景分", "档位", "主要问题"))
    for i, (sortkey, s) in enumerate(rows[:args.top], 1):
        sc = s["scenarios"].get(scenario) or {}
        problem = sc.get("reason") or s["verdict"] or "-"
        applicable, score = sortkey
        score_txt = ("%s/100" % score) if applicable else (sc.get("levelLabel") or "不适用")
        print("%-4d %-18s %-7s %-10s %-10s %s" %
              (i, s["ip"], "%s/100" % s["purity"],
               score_txt, s["grade"], problem[:48]))
    if not rows:
        eprint("(没有成功查询的 IP)")
    print("⚠ " + BOUNDARY)


def cmd_compare(args):
    rows = []
    for idx, ip in enumerate(args.ips):
        if idx:
            time.sleep(args.gap)
        try:
            rows.append(slim(lookup(ip, args.no_cache)))
        except RuntimeError as exc:
            eprint("[warn] %s: %s" % (ip, exc))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    print("── 并排对比 ──")
    headers = ["IP", "纯净度", "类型", "VPN", "AI", "社交", "流媒体", "游戏", "电商", "邮件"]
    print(" | ".join(headers))
    for s in rows:
        cells = [s["ip"], "%s/100" % s["purity"], s["usageType"],
                 s["vpnOperator"] or "-"]
        for k in SCENARIOS:
            v = s["scenarios"].get(k) or {}
            cells.append("%s/100" % v.get("score"))
        print(" | ".join(str(c) for c in cells))
    print("⚠ " + BOUNDARY)


def cmd_cache(args):
    if args.clear:
        import shutil
        shutil.rmtree(CACHE_DIR, ignore_errors=True)
        print("缓存已清空：" + CACHE_DIR)
        return
    files = []
    if os.path.isdir(CACHE_DIR):
        files = [f for f in os.listdir(CACHE_DIR) if f.endswith(".json")]
    print("缓存目录：%s" % CACHE_DIR)
    print("条目数：%d（TTL %d 小时）" % (len(files), CACHE_TTL // 3600))
    for f in files[:20]:
        print("  " + f)


def main():
    parser = argparse.ArgumentParser(
        description="Node purity / suitability audit via IPure (free, no key)")
    parser.add_argument("--json", action="store_true", help="machine-readable JSON")
    parser.add_argument("--no-cache", action="store_true", help="bypass cache")
    parser.add_argument("--gap", type=float, default=1.2,
                        help="seconds between lookups (default 1.2)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="audit one IP (omit = own egress)")
    p.add_argument("ip", nargs="?")
    p.add_argument("--scenario", choices=SCENARIOS)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("rank", help="rank IPs by scenario suitability")
    p.add_argument("ips", nargs="+")
    p.add_argument("--scenario", choices=SCENARIOS, default="ai")
    p.add_argument("--top", type=int, default=5)
    p.set_defaults(func=cmd_rank)

    p = sub.add_parser("compare", help="side-by-side comparison")
    p.add_argument("ips", nargs="+")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("cache", help="show/clear cache")
    p.add_argument("--clear", action="store_true")
    p.set_defaults(func=cmd_cache)

    args = parser.parse_args()
    try:
        args.func(args)
    except RuntimeError as exc:
        eprint("[error] " + str(exc))
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()