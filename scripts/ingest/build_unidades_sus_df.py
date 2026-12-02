"""Gera e valida o release Gold das unidades públicas SUS-DF (UBS, CEAF, Atenção Secundária)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from rag.locations.units import (
    build_public_units_records,
    publish_public_units_release,
    sha256_bytes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = REPO_ROOT.parent


def _load_cnes_index(cnes_dir: Path | None) -> dict[str, dict[str, Any]]:
    if cnes_dir is None or not cnes_dir.exists():
        return {}
    index: dict[str, dict[str, Any]] = {}
    for path in sorted(cnes_dir.glob("cnes_*.json")):
        if path.name.endswith(".http.json"):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and "codigo_cnes" in payload:
            code = str(payload["codigo_cnes"]).zfill(7)
            index[code] = payload
            continue
        items = payload.get("estabelecimentos", []) if isinstance(payload, dict) else payload
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and "codigo_cnes" in item:
                    code = str(item["codigo_cnes"]).zfill(7)
                    index[code] = item
    return index


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-json",
        type=Path,
        default=(
            WORKSPACE_ROOT / "development" / "data" / "processed" / "df_pharmacies_geolocated.json"
        ),
    )
    parser.add_argument(
        "--cnes-dir",
        type=Path,
        default=WORKSPACE_ROOT / "pfpb_scraping_local" / "raw",
    )
    parser.add_argument(
        "--release-version",
        default="unidades-sus-df-v1-aprovado-2026-12-01",
    )
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()

    raw_bytes = args.input_json.read_bytes()
    raw_data = json.loads(raw_bytes.decode("utf-8"))
    raw_pharmacies = list(raw_data.get("pharmacies", []))
    cnes_index = _load_cnes_index(args.cnes_dir)

    records, stats = build_public_units_records(raw_pharmacies, cnes_by_code=cnes_index)
    unresolved = [r["name"] for r in records if not r.get("ra_canonica")]
    if unresolved:
        raise RuntimeError(f"Unidades sem ra_canonica: {unresolved}")

    output_dir = args.output_dir or (REPO_ROOT / "data" / "releases" / args.release_version)
    release = publish_public_units_release(
        release_dir=output_dir,
        release_version=args.release_version,
        records=records,
        stats=stats,
        update_schedule=raw_data.get("update_schedule"),
        source_metadata={
            "source_url": raw_data.get("source_url"),
            "input_sha256": sha256_bytes(raw_bytes),
            "cnes_records_indexed": len(cnes_index),
        },
    )
    print(
        json.dumps(
            {
                "release_version": release.manifest["release_version"],
                "release_fingerprint": release.manifest["release_fingerprint"],
                "counts": release.manifest["counts"],
                "artifacts": release.manifest["artifacts"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
