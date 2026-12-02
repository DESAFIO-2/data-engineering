"""Curadoria, deduplicação e release Gold das unidades públicas SUS-DF."""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PFPB_ALIASES_PATH = _REPO_ROOT / "data" / "vocab" / "pfpb_ra_aliases.json"
DEFAULT_TERRITORIO_VOCAB_PATH = _REPO_ROOT / "data" / "vocab" / "df_ra_territorio.json"

_CEAF_ALIAS_TO_CNES: dict[str, str] = {
    "CEAF-ASA-SUL": "2816741",
    "CEAF-CEILANDIA": "6926967",
    "CEAF-GAMA": "9317368",
}


def normalize_token(text: str) -> str:
    """Remove acentos, converte para minúsculas e normaliza espaços."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_value(value: Any) -> str:
    return sha256_bytes(_canonical_json_bytes(value))


def _clean_text(value: Any) -> str:
    text = str(value or "").strip()
    return text.replace("\ufffd", "º")


def _optional_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _normalize_cep(raw: Any) -> tuple[str | None, str | None]:
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 8 and digits != "00000000":
        return digits, f"{digits[:5]}-{digits[5:]}"
    return None, None


def _normalize_phone(raw: Any) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    # Preserva ramal apenas para conferência se existir, normalizando dígitos principais.
    main_part = re.split(r"\bR[:.]?\s*", text, maxsplit=1, flags=re.I)[0]
    digits = re.sub(r"\D", "", main_part)
    if digits.startswith("55") and len(digits) in {12, 13}:
        digits = digits[2:]
    if len(digits) == 10:
        formatted = f"({digits[:2]}) {digits[2:6]}-{digits[6:]}"
    elif len(digits) == 11:
        formatted = f"({digits[:2]}) {digits[2:7]}-{digits[7:]}"
    else:
        return None
    if "R:" in text.upper():
        ramal = text.upper().split("R:", 1)[1].strip()
        if ramal:
            return f"{formatted} (ramal {ramal})"
    return formatted


@dataclass(frozen=True)
class TerritorialVocab:
    """Vocabulário territorial consolidado do DF."""

    aliases: dict[str, tuple[str, str | None]]
    cep_prefix_fallbacks: tuple[tuple[range, str, str | None], ...]
    ra_centroids: dict[str, tuple[float, float]]
    subarea_centroids: dict[tuple[str, str], tuple[float, float]]
    generic_centroid: tuple[float, float, float]
    df_bounds: tuple[float, float, float, float]


def load_territorial_vocab(
    *,
    pfpb_aliases_path: Path = DEFAULT_PFPB_ALIASES_PATH,
    territorio_path: Path = DEFAULT_TERRITORIO_VOCAB_PATH,
) -> TerritorialVocab:
    """Carrega os vocabulários revisionáveis `pfpb_ra_aliases.json` e `df_ra_territorio.json`."""
    aliases: dict[str, tuple[str, str | None]] = {}
    if pfpb_aliases_path.exists():
        pfpb_data = json.loads(pfpb_aliases_path.read_text(encoding="utf-8"))
        for key, item in pfpb_data.get("aliases", {}).items():
            aliases[normalize_token(key)] = (str(item["ra"]), item.get("subarea"))

    terr_data = json.loads(territorio_path.read_text(encoding="utf-8"))
    for key, item in terr_data.get("unit_aliases", {}).items():
        aliases[normalize_token(key)] = (str(item["ra"]), item.get("subarea"))

    prefixes = tuple(
        (
            range(int(row["prefix_start"]), int(row["prefix_end"]) + 1),
            str(row["ra"]),
            row.get("subarea"),
        )
        for row in terr_data.get("cep_prefix_fallbacks", [])
    )
    ra_centroids = {
        str(k): (float(v[0]), float(v[1]))
        for k, v in terr_data.get("ra_centroids", {}).items()
    }
    subarea_centroids: dict[tuple[str, str], tuple[float, float]] = {}
    for k, v in terr_data.get("subarea_centroids", {}).items():
        ra_part, sub_part = str(k).split("::", 1)
        subarea_centroids[(ra_part, sub_part)] = (float(v[0]), float(v[1]))

    gc = terr_data["generic_brasilia_centroid"]
    bounds = terr_data["df_bounds"]
    return TerritorialVocab(
        aliases=aliases,
        cep_prefix_fallbacks=prefixes,
        ra_centroids=ra_centroids,
        subarea_centroids=subarea_centroids,
        generic_centroid=(
            float(gc["latitude"]),
            float(gc["longitude"]),
            float(gc["tolerance_deg"]),
        ),
        df_bounds=(
            float(bounds["lat_min"]),
            float(bounds["lat_max"]),
            float(bounds["lng_min"]),
            float(bounds["lng_max"]),
        ),
    )


def _within_df_bounds(lat: float | None, lng: float | None, vocab: TerritorialVocab) -> bool:
    if lat is None or lng is None:
        return False
    lat_min, lat_max, lng_min, lng_max = vocab.df_bounds
    return lat_min <= lat <= lat_max and lng_min <= lng <= lng_max


def _resolve_unit_ra(
    *,
    name: str,
    neighborhood: str,
    address: str,
    cep_digits: str | None,
    vocab: TerritorialVocab,
) -> tuple[str | None, str | None, str]:
    norm_name = normalize_token(name)
    norm_bairro = normalize_token(neighborhood)
    norm_addr = normalize_token(address)

    # Desambiguação explícita quando o nome da unidade identifica a RA melhor que o bairro genérico.
    explicit_name_hints: tuple[tuple[str, str], ...] = (
        ("arapoanga", "Arapoanga"),
        ("hrbz", "Brazlândia"),
        ("brazlandia", "Brazlândia"),
        ("gama", "Gama"),
        ("ceilandia", "Ceilândia"),
        ("samambaia", "Samambaia"),
        ("sao sebastiao", "São Sebastião"),
        ("nucleo bandeirante", "Núcleo Bandeirante"),
        ("aguas claras", "Águas Claras"),
        ("vicente pires", "Vicente Pires"),
        ("planaltina", "Planaltina"),
        ("taguatinga", "Taguatinga"),
        ("sobradinho", "Sobradinho"),
        ("santa maria", "Santa Maria"),
        ("recanto das emas", "Recanto das Emas"),
        ("riacho fundo ii", "Riacho Fundo II"),
        ("riacho fundo", "Riacho Fundo"),
        ("lago sul", "Lago Sul"),
        ("lago norte", "Lago Norte"),
        ("asa sul", "Plano Piloto"),
        ("asa norte", "Plano Piloto"),
    )

    if norm_bairro in vocab.aliases:
        ra, subarea = vocab.aliases[norm_bairro]
        # Refina casos onde bairro genérico (ex.: "SETOR LESTE") aparece junto com nome da RA.
        for hint, hint_ra in explicit_name_hints:
            if hint in norm_name and hint_ra != ra:
                ambiguous_bairros = {
                    "setor leste",
                    "setor oeste",
                    "setor sul",
                    "setor norte",
                    "centro",
                    "sul",
                    "setor tradicional",
                    "setor central",
                }
                if norm_bairro in ambiguous_bairros:
                    return hint_ra, subarea, "unit_name_disambiguation"
                if hint_ra == "Arapoanga" and ra == "Planaltina":
                    return "Arapoanga", None, "unit_name_disambiguation"
        # "ARAPOANGA" no nome da UBS 6 ARAPOANGA PLANALTINA é RA própria alinhada a pfpb_ra_aliases.
        if "arapoanga" in norm_name and ra == "Planaltina":
            return "Arapoanga", None, "unit_name_disambiguation"
        return ra, subarea, "bairro_alias"

    for hint, hint_ra in explicit_name_hints:
        if hint in norm_name or hint in norm_addr:
            return hint_ra, None, "unit_name_fallback"

    if cep_digits and len(cep_digits) == 8:
        prefix = int(cep_digits[:3])
        for faixa, ra, subarea in vocab.cep_prefix_fallbacks:
            if prefix in faixa:
                return ra, subarea, "cep_prefix_fallback"

    return None, None, "unresolved"


def _build_maps_url(
    name: str,
    address: str,
    lat: float | None,
    lng: float | None,
    existing_url: str,
) -> str:
    if lat is not None and lng is not None:
        return f"https://www.google.com/maps/search/?api=1&query={lat},{lng}"
    if existing_url.strip():
        return existing_url.strip()
    query = quote(f"{name} {address} DF Brasil".strip())
    return f"https://www.google.com/maps/search/?api=1&query={query}"


def _classify_network_type(pharmacy_type: str) -> str:
    norm = normalize_token(pharmacy_type)
    if "ubs" in norm or "unidades basicas" in norm:
        return "UBS"
    if "ceaf" in norm or "alto custo" in norm or "especializado" in norm:
        return "CEAF"
    if "secundaria" in norm:
        return "ATENCAO_SECUNDARIA"
    return "OUTRO"


def build_public_units_records(
    raw_pharmacies: list[dict[str, Any]],
    *,
    cnes_by_code: dict[str, dict[str, Any]] | None = None,
    vocab: TerritorialVocab | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Normaliza, deduplica CEAF, enriquece via CNES e resolve `ra_canonica` de unidades SUS-DF."""
    resolved_vocab = vocab or load_territorial_vocab()
    cnes_lookup = cnes_by_code or {}

    # 1. Indexa pares duplicados de CEAF para mesclar coordenadas/covered_ras com CNES numérico.
    ceaf_numeric_rows: dict[str, dict[str, Any]] = {}
    for row in raw_pharmacies:
        cnes_str = str(row.get("cnes") or "").strip()
        if cnes_str in set(_CEAF_ALIAS_TO_CNES.values()):
            ceaf_numeric_rows[cnes_str] = row

    merged_rows: list[dict[str, Any]] = []
    skip_cnes = set(_CEAF_ALIAS_TO_CNES.values())
    for row in raw_pharmacies:
        cnes_str = str(row.get("cnes") or "").strip()
        if cnes_str in skip_cnes:
            continue
        if cnes_str in _CEAF_ALIAS_TO_CNES:
            real_cnes = _CEAF_ALIAS_TO_CNES[cnes_str]
            numeric_row = ceaf_numeric_rows.get(real_cnes, {})
            combined = dict(row)
            combined["cnes"] = real_cnes
            combined["legacy_alias_cnes"] = cnes_str
            if not combined.get("address") and numeric_row.get("address"):
                combined["address"] = numeric_row["address"]
            merged_rows.append(combined)
        else:
            merged_rows.append(dict(row))

    records: list[dict[str, Any]] = []
    stats = {
        "input_total": len(raw_pharmacies),
        "deduplicated_total": 0,
        "ceaf_merged": len(raw_pharmacies) - len(merged_rows),
        "with_ra_canonica": 0,
        "with_verified_coords": 0,
        "coords_enriched_from_cnes": 0,
        "with_cep_cnes": 0,
        "with_phone_cnes": 0,
    }

    for row in merged_rows:
        cnes_raw = str(row.get("cnes") or "").strip()
        cnes_code = cnes_raw.zfill(7) if cnes_raw.isdigit() else cnes_raw
        cnes_entry = cnes_lookup.get(cnes_code, {})

        name = _clean_text(row.get("name"))
        address = _clean_text(row.get("address"))
        neighborhood = _clean_text(row.get("neighborhood_or_ra"))
        pharmacy_type = _clean_text(row.get("pharmacy_type"))
        unit_category = _classify_network_type(pharmacy_type)

        lat = _optional_float(row.get("latitude"))
        lng = _optional_float(row.get("longitude"))
        coord_source: str | None = None
        coord_precision: str | None = None
        coord_verified = False

        if _within_df_bounds(lat, lng, resolved_vocab):
            coord_source = "infosaude_df"
            coord_precision = "infosaude_oficial"
            coord_verified = True
        else:
            lat = None
            lng = None
            cnes_lat = _optional_float(cnes_entry.get("latitude_estabelecimento_decimo_grau"))
            cnes_lng = _optional_float(cnes_entry.get("longitude_estabelecimento_decimo_grau"))
            if _within_df_bounds(cnes_lat, cnes_lng, resolved_vocab):
                lat = cnes_lat
                lng = cnes_lng
                coord_source = "cnes_datasus"
                coord_precision = "cnes_oficial"
                coord_verified = True
                stats["coords_enriched_from_cnes"] += 1

        cep_digits, cep = _normalize_cep(
            row.get("cep") or cnes_entry.get("codigo_cep_estabelecimento")
        )
        phone = _normalize_phone(
            row.get("phone") or cnes_entry.get("numero_telefone_estabelecimento")
        )
        cnes_updated = (
            str(cnes_entry.get("data_atualizacao") or "").strip() or None
        )
        cnes_source_url = (
            f"https://apidadosabertos.saude.gov.br/cnes/estabelecimentos/{cnes_code}"
            if cnes_entry
            else None
        )

        ra_canonica, subarea, ra_method = _resolve_unit_ra(
            name=name,
            neighborhood=neighborhood,
            address=address,
            cep_digits=cep_digits,
            vocab=resolved_vocab,
        )

        if ra_canonica:
            stats["with_ra_canonica"] += 1
        if coord_verified:
            stats["with_verified_coords"] += 1
        if cep_digits:
            stats["with_cep_cnes"] += 1
        if phone:
            stats["with_phone_cnes"] += 1

        covered_raw = row.get("covered_ras")
        covered_ras = (
            [str(x).strip() for x in covered_raw if str(x).strip()]
            if isinstance(covered_raw, list)
            else None
        )

        maps_url = _build_maps_url(
            name=name,
            address=address,
            lat=lat,
            lng=lng,
            existing_url=str(row.get("google_maps_url") or ""),
        )

        record = {
            "unit_id": f"susdf-{cnes_code}",
            "cnes": cnes_code,
            "legacy_alias_cnes": row.get("legacy_alias_cnes"),
            "name": name,
            "address": address,
            "neighborhood_or_ra": neighborhood,
            "ra_canonica": ra_canonica,
            "subarea": subarea,
            "ra_resolution_method": ra_method,
            "pharmacy_type": pharmacy_type,
            "unit_category": unit_category,
            "cep_digits": cep_digits,
            "cep": cep,
            "phone": phone,
            "latitude": lat,
            "longitude": lng,
            "coord_precision": coord_precision,
            "coord_source": coord_source,
            "coord_verified": coord_verified,
            "google_maps_url": maps_url,
            "google_maps_embed": str(row.get("google_maps_embed") or ""),
            "contact_email": str(row.get("contact_email") or ""),
            "covered_ras": covered_ras,
            "cnes_data_atualizacao": cnes_updated,
            "cnes_source_url": cnes_source_url,
        }
        records.append(record)

    records.sort(key=lambda r: (r["unit_category"], r["ra_canonica"] or "", r["name"], r["cnes"]))
    stats["deduplicated_total"] = len(records)
    return records, stats


@dataclass(frozen=True)
class PublicUnitsRelease:
    """Release Gold validado e imutável das unidades públicas SUS-DF."""

    release_dir: Path
    manifest: dict[str, Any]
    units: tuple[dict[str, Any], ...]

    @classmethod
    def load(cls, release_dir: Path) -> PublicUnitsRelease:
        manifest_path = release_dir / "release.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"Manifesto ausente em {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        artifacts = manifest.get("artifacts", {})
        for name, expected_sha in artifacts.items():
            file_path = release_dir / name
            if not file_path.exists():
                raise FileNotFoundError(f"Artefato ausente no release: {file_path}")
            actual_sha = sha256_bytes(file_path.read_bytes())
            if actual_sha != expected_sha:
                raise ValueError(
                    f"Integridade violada em {name}: esperado {expected_sha}, obtido {actual_sha}"
                )

        units_path = release_dir / "units.jsonl"
        units = tuple(
            json.loads(line)
            for line in units_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        dataset_sha = sha256_value(list(units))
        if dataset_sha != manifest.get("canonical_dataset_sha256"):
            raise ValueError("Hash canônico de units.jsonl diverge de release.json")
        return cls(release_dir=release_dir, manifest=manifest, units=units)


def publish_public_units_release(
    *,
    release_dir: Path,
    release_version: str,
    records: list[dict[str, Any]],
    stats: dict[str, int],
    source_metadata: dict[str, Any],
    update_schedule: str | None = None,
) -> PublicUnitsRelease:
    """Grava `units.jsonl`, `df_pharmacies_geolocated.json` compatível e `release.json`."""
    release_dir.mkdir(parents=True, exist_ok=True)
    units_path = release_dir / "units.jsonl"
    units_text = "\n".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) for row in records
    ) + "\n"
    units_path.write_text(units_text, encoding="utf-8")

    # Mantém projeção compatível com o contrato consumidor atual (`df_pharmacies_geolocated.json`),
    # enriquecida com `ra_canonica`, `subarea`, `cep`, `phone` e `coord_verified`.
    geolocated_payload = {
        "source_url": source_metadata.get(
            "source_url", "https://info.saude.df.gov.br/como-garantir-seu-medicamento/"
        ),
        "update_schedule": update_schedule or "Semanal (Segundas-feiras às 00:19 BRT)",
        "release_version": release_version,
        "total_establishments": len(records),
        "geolocated_with_lat_lng": sum(
            1 for r in records if r["latitude"] is not None and r["longitude"] is not None
        ),
        "pharmacies": [
            {
                "cnes": r["cnes"],
                "name": r["name"],
                "address": r["address"],
                "neighborhood_or_ra": r["neighborhood_or_ra"],
                "ra_canonica": r["ra_canonica"],
                "subarea": r["subarea"],
                "pharmacy_type": r["pharmacy_type"],
                "unit_category": r["unit_category"],
                "cep": r["cep"],
                "cep_digits": r["cep_digits"],
                "phone": r["phone"],
                "latitude": r["latitude"],
                "longitude": r["longitude"],
                "coord_precision": r["coord_precision"],
                "coord_source": r["coord_source"],
                "coord_verified": r["coord_verified"],
                "google_maps_url": r["google_maps_url"],
                "google_maps_embed": r["google_maps_embed"],
                "contact_email": r["contact_email"],
                "covered_ras": r["covered_ras"],
                "cnes_data_atualizacao": r["cnes_data_atualizacao"],
            }
            for r in records
        ],
    }
    geolocated_path = release_dir / "df_pharmacies_geolocated.json"
    geolocated_path.write_text(
        json.dumps(geolocated_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    artifacts = {
        "units.jsonl": sha256_bytes(units_path.read_bytes()),
        "df_pharmacies_geolocated.json": sha256_bytes(geolocated_path.read_bytes()),
    }
    canonical_sha = sha256_value(records)
    fingerprint = sha256_value({"release_version": release_version, "artifacts": artifacts})
    manifest = {
        "architecture": "unidades-sus-df-medallion-gold",
        "schema_version": 1,
        "release_version": release_version,
        "published_at_utc": datetime.now(UTC).isoformat(),
        "release_fingerprint": fingerprint,
        "canonical_dataset_sha256": canonical_sha,
        "counts": stats,
        "source": source_metadata,
        "artifacts": artifacts,
    }
    manifest_path = release_dir / "release.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return PublicUnitsRelease.load(release_dir)
