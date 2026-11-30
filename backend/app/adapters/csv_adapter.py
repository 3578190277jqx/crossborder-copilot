"""Real CSV and Excel (.xlsx) import/export adapter for products and listings."""

import csv
import io
import json
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.adapters.base import AdapterStatus


class CSVExcelAdapter:
    provider_id = "csv_excel"

    def get_status(self) -> AdapterStatus:
        return AdapterStatus(
            provider_id=self.provider_id,
            display_name="CSV / Excel Import & Listing Export",
            mode="file_adapter",
            is_configured=True,
            is_live_api=False,
            capabilities=["import_products_csv", "import_products_xlsx", "export_listings_csv", "export_listings_json"],
            message="Production-ready local file adapter for enterprises not yet connected to live store APIs.",
            required_credentials=[],
        )

    @staticmethod
    def parse_products_bytes(file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        lower = filename.lower()
        if lower.endswith(".json"):
            data = json.loads(file_bytes.decode("utf-8-sig"))
            return data if isinstance(data, list) else [data]
        if lower.endswith(".xlsx"):
            wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
            ws = wb.active
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                return []
            headers = [str(h).strip() if h is not None else "" for h in rows[0]]
            records = []
            for row in rows[1:]:
                if not any(row):
                    continue
                records.append({headers[i]: row[i] for i in range(min(len(headers), len(row))) if headers[i]})
            return records
        # Default CSV
        text = file_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        return [dict(row) for row in reader if any(v for v in row.values())]

    @staticmethod
    def write_listing_export(
        export_dir: Path,
        sku: str,
        target_platform: str,
        export_format: str,
        payload: dict[str, Any],
    ) -> Path:
        export_dir.mkdir(parents=True, exist_ok=True)
        safe_sku = "".join(c if c.isalnum() or c in "-_" else "_" for c in sku)
        if export_format == "json":
            out_path = export_dir / f"{safe_sku}_{target_platform}.json"
            out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return out_path

        out_path = export_dir / f"{safe_sku}_{target_platform}.csv"
        localizations = payload.get("localizations", [])
        with out_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "sku",
                    "target_platform",
                    "language",
                    "title",
                    "bullet_points",
                    "description",
                    "seo_keywords",
                    "base_price",
                    "currency",
                    "compliance_status",
                    "approval_status",
                    "data_origin",
                ],
            )
            writer.writeheader()
            for loc in localizations:
                writer.writerow(
                    {
                        "sku": payload.get("sku", ""),
                        "target_platform": target_platform,
                        "language": loc.get("language", ""),
                        "title": loc.get("generated_title", ""),
                        "bullet_points": " | ".join(loc.get("bullet_points", [])),
                        "description": loc.get("generated_description", ""),
                        "seo_keywords": ", ".join(loc.get("seo_keywords", [])),
                        "base_price": payload.get("base_price", 0.0),
                        "currency": payload.get("currency", "USD"),
                        "compliance_status": payload.get("compliance_status", ""),
                        "approval_status": payload.get("status", ""),
                        "data_origin": payload.get("data_origin", ""),
                    }
                )
        return out_path
