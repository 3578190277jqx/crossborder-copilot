"""Integration self-check: prove which publish channels are actually usable.

Two modes:
  --offline   configuration only, no network, exit code 0/1 (CI-friendly)
  (default)   sends one read-only GET per configured channel and reports the real verdict

Usage:
    ./.venv/Scripts/python.exe scripts/check_integrations.py --offline
    ./.venv/Scripts/python.exe scripts/check_integrations.py
    ./.venv/Scripts/python.exe scripts/check_integrations.py --json
    ./.venv/Scripts/python.exe scripts/check_integrations.py --channel shopify --timeout 8

Exit codes: 0 = all configured channels ok (or nothing configured in --offline mode),
            1 = at least one configured channel failed its probe / config is invalid.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.integration_probe import offline_check, probe_all, probe_channel  # noqa: E402

_ICON = {
    "ok": "[ OK ]",
    "not_configured": "[ -- ]",
    "unauthorized": "[FAIL]",
    "forbidden": "[FAIL]",
    "not_found": "[FAIL]",
    "http_error": "[FAIL]",
    "unreachable": "[FAIL]",
    "unsupported": "[ ?? ]",
}


def _print_rows(results: list[dict], verbose: bool) -> None:
    for r in results:
        icon = _ICON.get(r["verdict"], "[ ?? ]")
        missing = f" missing={','.join(r['missing'])}" if r.get("missing") else ""
        sent = "sent" if r.get("sent") else "not-sent"
        print(f"{icon} {r['channel']:<16} verdict={r['verdict']:<16} {sent}{missing}")
        if verbose or r["verdict"] not in ("ok", "not_configured"):
            print(f"         {r['detail']}")
            if r.get("probe_url"):
                print(f"         probe: {r['probe_url']}")
            if r.get("response_excerpt"):
                print(f"         body : {r['response_excerpt'][:200]}")


def main() -> int:
    ap = argparse.ArgumentParser(description="CrossBorder Copilot integration self-check")
    ap.add_argument("--offline", action="store_true", help="配置体检，不发任何网络请求")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--channel", default="", help="只检查某个渠道")
    ap.add_argument("--timeout", type=float, default=0.0, help="单次探测超时秒数（默认取配置）")
    ap.add_argument("--verbose", action="store_true", help="连通过的渠道也打印细节")
    args = ap.parse_args()

    timeout = args.timeout or None

    if args.offline:
        payload = offline_check()
        if args.channel:
            payload["results"] = [r for r in payload["results"] if r["channel"] == args.channel]
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("=" * 78)
            print("集成配置体检（--offline，未发送任何网络请求）")
            print("=" * 78)
            _print_rows(payload["results"], args.verbose)
            s = payload["summary"]
            print()
            print(f"已配置 {s['configured']} / {s['total']} 个渠道；未配置 {s['not_configured']} 个。")
            print("未配置不代表故障：系统会诚实地记录 not_configured，不会假装上架成功。")
        return 0

    if args.channel:
        result = probe_channel(args.channel, timeout=timeout)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            _print_rows([result], True)
        return 0 if result["verdict"] in ("ok", "not_configured", "unsupported") else 1

    payload = probe_all(timeout=timeout)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("=" * 78)
        print("集成连通性自检（真实只读请求；未配置渠道不会发请求）")
        print("=" * 78)
        _print_rows(payload["results"], args.verbose)
        s = payload["summary"]
        print()
        print(
            f"可用 {s['ok']} 个 · 未配置 {s['not_configured']} 个 · "
            f"失败 {s['failed']} 个 · 无法探测 {s['unsupported']} 个"
        )
    failed = [r for r in payload["results"] if r["verdict"] not in ("ok", "not_configured", "unsupported")]
    if not failed:
        return 0
    print()
    print("以下渠道已配置但探测失败，需要人工处理：")
    for r in failed:
        print(f"  - {r['channel']}: {r['detail']}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
