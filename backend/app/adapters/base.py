"""Commerce Provider Interface and explicit adapter status contract."""

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class AdapterStatus:
    provider_id: str
    display_name: str
    mode: str  # simulated | file_adapter | unconfigured | live_connected
    is_configured: bool
    is_live_api: bool
    capabilities: list[str] = field(default_factory=list)
    message: str = ""
    required_credentials: list[str] = field(default_factory=list)


class CommerceProviderInterface(Protocol):
    """Unified interface for cross-border platforms, ERP, and logistics adapters."""

    provider_id: str

    def get_status(self) -> AdapterStatus: ...

    def fetch_products(self, tenant_id: str, shop_id: str) -> list[dict[str, Any]]: ...

    def fetch_orders(self, tenant_id: str, shop_id: str, days: int = 7) -> list[dict[str, Any]]: ...

    def get_order_by_no(self, tenant_id: str, order_no: str) -> dict[str, Any] | None: ...

    def get_shipment_tracking(self, tenant_id: str, order_no: str) -> dict[str, Any] | None: ...

    def export_listing(self, tenant_id: str, product_payload: dict[str, Any], export_format: str = "csv") -> dict[str, Any]: ...
