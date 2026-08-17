"""Export frozen OpenAPI 3.1 contract for Frontend Wave 3 contract-first codegen."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import app


def export_openapi_contract() -> Path:
    repo_root = Path(__file__).resolve().parents[3]
    out_path = repo_root / "docs" / "contracts" / "openapi_v1.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    schema = app.openapi()
    out_path.write_bytes(
        (json.dumps(schema, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    return out_path


if __name__ == "__main__":
    written = export_openapi_contract()
    print(f"[OK] Exported OpenAPI schema to {written}")
