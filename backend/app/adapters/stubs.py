"""Unconfigured external platform adapter stubs. Never fake API connectivity or publish success."""

from typing import Any

from app.adapters.base import AdapterStatus


class UnconfiguredPlatformAdapter:
    def __init__(self, provider_id: str, display_name: str, required_credentials: list[str], docs_note: str) -> None:
        self.provider_id = provider_id
        self.display_name = display_name
        self.required_credentials = required_credentials
        self.docs_note = docs_note

    def get_status(self) -> AdapterStatus:
        return AdapterStatus(
            provider_id=self.provider_id,
            display_name=self.display_name,
            mode="unconfigured",
            is_configured=False,
            is_live_api=False,
            capabilities=[],
            message=f"Not connected: {self.docs_note}. Live API calls blocked until enterprise credentials are verified.",
            required_credentials=self.required_credentials,
        )

    def _raise_unconfigured(self, action: str) -> Any:
        raise RuntimeError(
            f"Adapter '{self.provider_id}' cannot execute '{action}': live API credentials are NOT_CONFIGURED."
        )

    def fetch_products(self, tenant_id: str, shop_id: str) -> list[dict[str, Any]]:
        return self._raise_unconfigured("fetch_products")

    def fetch_orders(self, tenant_id: str, shop_id: str, days: int = 7) -> list[dict[str, Any]]:
        return self._raise_unconfigured("fetch_orders")

    def get_order_by_no(self, tenant_id: str, order_no: str) -> dict[str, Any] | None:
        return self._raise_unconfigured("get_order_by_no")

    def get_shipment_tracking(self, tenant_id: str, order_no: str) -> dict[str, Any] | None:
        return self._raise_unconfigured("get_shipment_tracking")

    def export_listing(self, tenant_id: str, product_payload: dict[str, Any], export_format: str = "csv") -> dict[str, Any]:
        return self._raise_unconfigured("export_listing")

    def send_customer_message(self, tenant_id: str, session_ref: str, text: str) -> dict[str, Any]:
        """Push an approved reply into a real marketplace inbox. Blocked until OAuth exists."""
        return self._raise_unconfigured("send_customer_message")


def get_reserved_adapters() -> list[UnconfiguredPlatformAdapter]:
    return [
        UnconfiguredPlatformAdapter(
            "shopify",
            "Shopify Admin REST/GraphQL",
            ["SHOPIFY_SHOP_DOMAIN", "SHOPIFY_ACCESS_TOKEN"],
            "Requires enterprise Shopify custom app OAuth token",
        ),
        UnconfiguredPlatformAdapter(
            "amazon_sp_api",
            "Amazon Selling Partner API (SP-API)",
            ["SP_API_CLIENT_ID", "SP_API_CLIENT_SECRET", "SP_API_REFRESH_TOKEN"],
            "Requires approved Amazon Developer App & LWA OAuth credentials",
        ),
        UnconfiguredPlatformAdapter(
            "tiktok_shop",
            "TikTok Shop Partner API",
            ["TIKTOK_APP_KEY", "TIKTOK_APP_SECRET", "TIKTOK_ACCESS_TOKEN"],
            "Requires TikTok Shop Partner Center authorization",
        ),
        UnconfiguredPlatformAdapter(
            "ebay",
            "eBay Fulfillment & Inventory API",
            ["EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "EBAY_OAUTH_TOKEN"],
            "Requires eBay Developer OAuth grant",
        ),
        UnconfiguredPlatformAdapter(
            "enterprise_erp",
            "Enterprise ERP Webhook / OpenAPI",
            ["ERP_BASE_URL", "ERP_API_KEY"],
            "Pending enterprise IT integration specification",
        ),
        UnconfiguredPlatformAdapter(
            "logistics_17track",
            "Global Carrier / 17TRACK Logistics API",
            ["TRACKING_API_KEY"],
            "Requires carrier/aggregator API subscription",
        ),
    ]
