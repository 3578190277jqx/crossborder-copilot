"""Integration health probes: prove whether a channel can actually be reached.

This exists because the honest state of this project is "no real merchant account yet".
Rather than guessing whether a credential works, the system exposes a probe that sends one
minimal real request per configured channel and reports exactly what came back. A merchant
who fills in their credentials can therefore verify the integration themselves, without
reading our source code.

Verdicts (never ambiguous):
  ok              platform returned 2xx
  not_configured  credentials missing - nothing was sent
  unauthorized    401: token invalid or expired
  forbidden       403: token valid but missing scope/permission
  not_found       404: endpoint/domain wrong (typo in shop domain, wrong API version)
  http_error      other status, body excerpt attached
  unreachable     DNS/TCP/TLS/timeout - no HTTP answer
  unsupported     no lightweight probe endpoint exists for this platform

Nothing here writes business data: every probe is a read-only GET.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.listing_publish_service import CHANNEL_LABELS, _options_for, channel_status


@dataclass
class ProbeSpec:
    """How to prove a channel is reachable, expressed as a single read-only GET."""

    url_template: str
    header_key: str
    extra_headers: dict[str, str]


# Deliberately read-only. A probe that mutates a marketplace would be unacceptable to run
# against a real merchant account.
_PROBES: dict[str, ProbeSpec] = {
    "shopify": ProbeSpec(
        url_template="https://{shop_domain}/admin/api/{api_version}/shop.json",
        header_key="X-Shopify-Access-Token",
        extra_headers={},
    ),
    "amazon_sp_api": ProbeSpec(
        url_template="{endpoint}/sellers/v1/marketplaceParticipations",
        header_key="x-amz-access-token",
        extra_headers={},
    ),
    "ebay": ProbeSpec(
        url_template="{endpoint}/sell/inventory/v1/inventory_item?limit=1",
        header_key="Authorization",
        extra_headers={},
    ),
    # TikTok Shop requires a signed request (sign + timestamp query params). Without a
    # signature implementation there is no honest way to probe it, so we say so instead of
    # reporting a fake success or a meaningless 401.
    "tiktok_shop": ProbeSpec(
        url_template="",
        header_key="x-tts-access-token",
        extra_headers={},
    ),
}


def _verdict_for_status(status: int) -> tuple[str, str]:
    if 200 <= status < 300:
        return "ok", "平台返回 2xx，凭据可用"
    if status == 401:
        return "unauthorized", "401：access token 无效或已过期，请重新签发"
    if status == 403:
        return "forbidden", "403：token 有效但缺少所需 scope/权限，请检查授权范围"
    if status == 404:
        return "not_found", "404：端点或域名不对（检查 shop 域名 / API 版本 / region endpoint）"
    return "http_error", f"平台返回 HTTP {status}"


def probe_channel(channel: str, *, timeout: float | None = None) -> dict[str, Any]:
    """Check one channel. Sends at most one read-only GET, and only when configured."""
    if channel not in CHANNEL_LABELS:
        return {
            "channel": channel,
            "configured": False,
            "sent": False,
            "verdict": "unsupported",
            "detail": f"未知渠道 '{channel}'",
        }

    if channel == "csv_file":
        return {
            "channel": channel,
            "label": CHANNEL_LABELS[channel],
            "configured": True,
            "sent": False,
            "verdict": "ok",
            "detail": "本地文件渠道无需外部连通性，凭据与网络都不涉及",
        }

    s = get_settings()
    options, missing = _options_for(channel, None)  # type: ignore[arg-type]
    if missing:
        return {
            "channel": channel,
            "label": CHANNEL_LABELS[channel],
            "configured": False,
            "missing": missing,
            "sent": False,
            "verdict": "not_configured",
            "detail": f"缺凭据：{', '.join(missing)}。未发送任何请求。",
        }

    spec = _PROBES[channel]
    if not spec.url_template:
        return {
            "channel": channel,
            "label": CHANNEL_LABELS[channel],
            "configured": True,
            "missing": [],
            "sent": False,
            "verdict": "unsupported",
            "detail": (
                "该平台无轻量只读探测端点（TikTok Shop 要求 sign+timestamp 请求签名，当前 mapper 尚未实现签名）。"
                "请改用 POST /products/{id}/publish 的 dry_run 预览请求体，或配置完成后做一次真实推送验证。"
            ),
        }

    url = spec.url_template.format(
        shop_domain=str(options.get("shop_domain") or "").rstrip("/"),
        api_version=options.get("api_version") or "2024-10",
        endpoint=str(options.get("endpoint") or "").rstrip("/"),
    )
    token = str(options.get("access_token") or "")
    headers = {spec.header_key: token if spec.header_key != "Authorization" else f"Bearer {token}"}
    headers.update(spec.extra_headers)

    try:
        resp = httpx.get(url, headers=headers, timeout=timeout or s.publish_http_timeout_seconds, follow_redirects=False)
    except Exception as exc:  # noqa: BLE001 - network failure is a legitimate verdict
        return {
            "channel": channel,
            "label": CHANNEL_LABELS[channel],
            "configured": True,
            "missing": [],
            "sent": True,
            "probe_url": url,
            "verdict": "unreachable",
            "detail": f"网络失败：{type(exc).__name__}: {exc}",
        }

    verdict, detail = _verdict_for_status(resp.status_code)
    return {
        "channel": channel,
        "label": CHANNEL_LABELS[channel],
        "configured": True,
        "missing": [],
        "sent": True,
        "probe_url": url,
        "http_status": resp.status_code,
        "verdict": verdict,
        "detail": detail,
        "response_excerpt": resp.text[:400],
    }


def probe_all(*, timeout: float | None = None) -> dict[str, Any]:
    results = [probe_channel(c["channel"], timeout=timeout) for c in channel_status()]
    return {
        "results": results,
        "summary": {
            "ok": sum(1 for r in results if r["verdict"] == "ok"),
            "not_configured": sum(1 for r in results if r["verdict"] == "not_configured"),
            "failed": sum(1 for r in results if r["verdict"] not in ("ok", "not_configured", "unsupported")),
            "unsupported": sum(1 for r in results if r["verdict"] == "unsupported"),
        },
    }


def offline_check() -> dict[str, Any]:
    """Configuration-only inspection: no network, safe to run anywhere, CI-friendly."""
    results = []
    for entry in channel_status():
        channel = entry["channel"]
        results.append(
            {
                "channel": channel,
                "label": entry["label"],
                "configured": entry["configured"],
                "missing": entry["missing"],
                "verdict": "ok" if entry["configured"] else "not_configured",
                "detail": entry["note"],
            }
        )
    return {
        "results": results,
        "summary": {
            "configured": sum(1 for r in results if r["configured"]),
            "not_configured": sum(1 for r in results if not r["configured"]),
            "total": len(results),
        },
    }
