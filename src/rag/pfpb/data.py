"""Contrato canônico, comparação, decisões e publicação imutável PFPB (sem rede)."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

FIELDS = (
    "cnpj_digits",
    "name",
    "razao_social",
    "address",
    "bairro_original",
    "ra_canonica",
    "subarea",
    "ra_resolution_method",
    "ra_rule_reference",
    "cep_digits",
    "cep",
    "phone",
    "latitude",
    "longitude",
    "coord_precision",
    "coord_source",
    "coord_verified",
    "active",
    "google_maps_url",
    "google_maps_url_kind",
)
EDITABLE = (set(FIELDS) - {"cnpj_digits", "bairro_original", "active"}) | {"coord_collected_at_utc"}


def now() -> str:
    return datetime.now(UTC).isoformat()


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(value) + b"\n")


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))


def clean(value: Any) -> str:
    return " ".join(unicodedata.normalize("NFC", str(value or "")).split())


def normalize(value: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", clean(value)) if not unicodedata.combining(c)
    ).casefold()


def content(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: clean(row[key]) if isinstance(row.get(key), str) else row.get(key) for key in FIELDS
    }


def content_hash(row: dict[str, Any]) -> str:
    return digest(content(row))


def dataset_hash(rows: list[dict[str, Any]]) -> str:
    return digest(sorted((content(row) for row in rows), key=canonical))


def cnpj_valid(value: str) -> bool:
    if not re.fullmatch(r"\d{14}", value) or len(set(value)) == 1:
        return False
    for size, weights in (
        (12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]),
        (13, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]),
    ):
        rem = sum(int(c) * w for c, w in zip(value[:size], weights, strict=True)) % 11
        if int(value[size]) != (0 if rem < 2 else 11 - rem):
            return False
    return True


def normalize_phone(value: Any) -> str | None:
    raw = clean(value)
    if not raw:
        return None
    if not re.fullmatch(r"[+\d\s().-]+", raw):
        raise ValueError("Telefone inválido: informe DDD e número brasileiro")
    digits = re.sub(r"\D", "", raw)
    if len(digits) in (12, 13) and digits.startswith("55"):
        digits = digits[2:]
    ddds = {
        "11",
        "12",
        "13",
        "14",
        "15",
        "16",
        "17",
        "18",
        "19",
        "21",
        "22",
        "24",
        "27",
        "28",
        "31",
        "32",
        "33",
        "34",
        "35",
        "37",
        "38",
        "41",
        "42",
        "43",
        "44",
        "45",
        "46",
        "47",
        "48",
        "49",
        "51",
        "53",
        "54",
        "55",
        "61",
        "62",
        "63",
        "64",
        "65",
        "66",
        "67",
        "68",
        "69",
        "71",
        "73",
        "74",
        "75",
        "77",
        "79",
        "81",
        "82",
        "83",
        "84",
        "85",
        "86",
        "87",
        "88",
        "89",
        "91",
        "92",
        "93",
        "94",
        "95",
        "96",
        "97",
        "98",
        "99",
    }
    if (
        len(digits) not in (10, 11)
        or digits[:2] not in ddds
        or len(digits) == 11
        and digits[2] != "9"
        or len(digits) == 10
        and digits[2] not in "2345"
    ):
        raise ValueError("Telefone inválido: informe DDD e número brasileiro")
    return f"({digits[:2]}) {digits[2:-4]}-{digits[-4:]}"


def maps_url_valid(value: Any) -> bool:
    if not isinstance(value, str) or re.search(r"[\s\\\x00-\x1f]", value):
        return False
    try:
        url = urlsplit(value)
        if url.scheme != "https" or url.username or url.password or url.port not in (None, 443):
            return False
        return bool(
            (
                url.hostname
                in ("google.com", "www.google.com", "google.com.br", "www.google.com.br")
                and (url.path == "/maps" or url.path.startswith("/maps/"))
            )
            or url.hostname in ("maps.google.com", "maps.google.com.br", "maps.app.goo.gl")
            or url.hostname == "goo.gl"
            and url.path.startswith("/maps/")
        )
    except ValueError:
        return False


def extract_workbook(book: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Reconhece cabeçalhos por significado e datas dos layouts junho/outubro."""
    aliases = {
        "cnpj": "cnpj",
        "farmacia": "name",
        "nome fantasia": "name",
        "razao social": "razao_social",
        "endereco": "address",
        "bairro": "bairro",
        "municipio": "municipio",
        "uf": "uf",
    }
    rows: list[dict[str, Any]] = []
    dates: set[str] = set()
    seen = set()
    months = dict(
        zip(
            (
                "janeiro fevereiro marco abril maio junho julho agosto setembro "
                "outubro novembro dezembro"
            ).split(),
            range(1, 13),
            strict=True,
        )
    )
    for sheet in book:
        for row in sheet["rows"][:30]:
            for value in row["cells"].values():
                text = normalize(str(value))
                if not re.match(r"^data\s*(?:da atualizacao)?\s*:", text):
                    continue
                numeric = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
                written = re.search(r"(\d{1,2}) de (\w+) de (\d{4})", text)
                if numeric:
                    day, month, year = map(int, numeric.groups())
                elif written and written[2] in months:
                    day, month, year = int(written[1]), months[written[2]], int(written[3])
                else:
                    continue
                dates.add(datetime(year, month, day).date().isoformat())
        header = None
        for row in sheet["rows"][:40]:
            mapping = {
                aliases[normalize(value)]: col
                for col, value in row["cells"].items()
                if normalize(value) in aliases
            }
            # Layouts antigos chamam o único nome disponível de "Razão Social";
            # preservamos esse valor nos dois campos até haver nome comercial separado.
            if "name" not in mapping and "razao_social" in mapping:
                mapping["name"] = mapping["razao_social"]
            if {"cnpj", "name", "address", "bairro", "municipio", "uf"} <= mapping.keys():
                header = row
                break
        if header is None:
            continue
        for row in sheet["rows"]:
            if row["row"] <= header["row"]:
                continue
            values = {field: row["cells"].get(col, "") for field, col in mapping.items()}
            if normalize(values["uf"]) != "df":
                continue
            cnpj = re.sub(r"\D", "", str(values["cnpj"]))
            address = clean(values["address"])
            if not cnpj or not clean(values["name"]) or not address:
                raise ValueError("Colunas obrigatórias incompletas no DF")
            key = cnpj, normalize(address)
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                dict(
                    cnpj_digits=cnpj,
                    name=clean(values["name"]),
                    razao_social=clean(values.get("razao_social")),
                    address=address,
                    bairro_original=values["bairro"],
                    municipio=values["municipio"],
                    sheet_name=sheet["sheet"],
                    source_row=row["row"],
                    cells=row["cells"],
                    column_mapping=mapping,
                )
            )
    if len(dates) != 1 or not rows:
        raise ValueError("Data declarada, cabeçalho ou registros DF ausentes/ambíguos")
    return next(iter(dates)), rows


def validate(row: dict[str, Any]) -> list[str]:
    issues = []
    try:
        normalize_phone(row.get("phone"))
    except ValueError:
        issues.append("invalid_phone")
    if row.get("google_maps_url") and not maps_url_valid(row["google_maps_url"]):
        issues.append("invalid_google_maps_url")
    if not isinstance(row.get("coord_verified"), bool):
        issues.append("invalid_coord_verification")
    if not cnpj_valid(row["cnpj_digits"]):
        issues.append("invalid_cnpj")
    # A planilha oficial traz a Razão social; nome comercial pode ser desconhecido.
    if (not row.get("name") and not row.get("razao_social")) or not row["address"]:
        issues.append("incomplete_address_or_name")
    cep = row.get("cep_digits")
    if cep is not None and (
        not re.fullmatch(r"\d{8}", cep) or row.get("cep") != cep[:5] + "-" + cep[5:]
    ):
        issues.append("invalid_cep")
    lat, lng = row.get("latitude"), row.get("longitude")
    if (lat is None) != (lng is None):
        issues.append("invalid_coordinates")
    elif lat is not None:
        if (
            isinstance(lat, bool)
            or isinstance(lng, bool)
            or not isinstance(lat, (int, float))
            or not isinstance(lng, (int, float))
            or not math.isfinite(lat)
            or not math.isfinite(lng)
            or not (-16.1 <= lat <= -15.45 and -48.3 <= lng <= -47.3)
        ):
            issues.append("invalid_coordinates")
        if row.get("coord_precision") not in ("oficial", "geocoded_address", "geocoded_cep"):
            issues.append("invalid_coord_precision")
        if not row.get("coord_source"):
            issues.append("missing_coord_source")
    elif row.get("coord_verified"):
        issues.append("invalid_coord_verification")
    if lat is not None and not row.get("coord_collected_at_utc"):
        issues.append("missing_coord_collection_date")
    if not row.get("ra_canonica"):
        issues.append("unmapped_ra")
    else:
        vocabulary = read(Path(__file__).resolve().parents[3] / "data/vocab/pfpb_ra_aliases.json")
        if row["ra_canonica"] not in {a["ra"] for a in vocabulary["aliases"].values()}:
            issues.append("invalid_ra")
    if re.search(r"\b(homologacao|homologação|testes)\b", normalize(row["name"])):
        issues.append("possible_test_establishment")
    return issues


def map_url(row: dict[str, Any]) -> str:
    if row.get("coord_verified") and row.get("coord_precision") in ("oficial", "geocoded_address"):
        query = f"{row['latitude']},{row['longitude']}"
    else:
        query = (
            " ".join(
                clean(row.get(k)) for k in ("name", "address", "bairro_original", "cep_digits")
            )
            + " DF Brasil"
        )
    return "https://www.google.com/maps/search/?api=1&query=" + quote(query, safe="")


def normalize_record(
    item: dict[str, Any], evidence: dict[str, Any], aliases: dict[str, Any], source: dict[str, Any]
) -> dict[str, Any]:
    bairro = str(evidence.get("original_neighborhood") or "")
    alias = aliases["aliases"].get(normalize(bairro))
    cnpj = re.sub(r"\D", "", str(item["id"]).split("_")[0])
    address = clean(item["address"])
    row: dict[str, Any] = dict.fromkeys(FIELDS)
    row.update(
        cnpj_digits=cnpj,
        name=clean(item["name"]),
        razao_social=clean(item.get("razao_social")),
        address=address,
        bairro_original=bairro,
        ra_canonica=alias["ra"] if alias else None,
        subarea=alias.get("subarea") if alias else None,
        ra_resolution_method="reviewable_alias" if alias else None,
        ra_rule_reference=aliases["version"] if alias else None,
        coord_verified=False,
        coord_collected_at_utc=None,
        active=None,
    )
    row.update(
        establishment_id=f"pfpb-{cnpj}-{digest(normalize(address))[:16]}",
        official=dict(item=item, bairro_original=bairro),
        enrichments={},
        human_corrections={},
        source=source,
        sheet_name=evidence["sheet"],
        source_row=evidence["row"],
        review_status="pending",
    )
    # O candidato legado pode conter inferências; elas não viram dados oficiais aprovados.
    for field in ("cep", "cep_digits", "phone", "latitude", "longitude"):
        if item.get(field) is not None:
            row["enrichments"][field] = {"candidate": item[field], "verified": False}
    row["google_maps_url"] = map_url(row)
    row["google_maps_url_kind"] = "generated_search"
    row["inconsistencies"] = validate(row)
    row["content_sha256"] = content_hash(row)
    row["input_content_sha256"] = row["content_sha256"]
    return row


def chunk(row: dict[str, Any]) -> dict[str, Any]:
    text = " | ".join(
        dict.fromkeys(
            str(x)
            for x in (
                "Cadastro PFPB DF",
                row["name"],
                row["address"],
                row.get("ra_canonica"),
                row.get("subarea"),
                row["bairro_original"],
            )
            if x
        )
    )
    return dict(
        chunk_id=row["establishment_id"],
        establishment_id=row["establishment_id"],
        text=text,
        chunk_sha256=digest(text),
        token_stats={
            "tokens": math.ceil(len(text) / 4),
            "estimated": True,
            "measurement_method": "heuristic_chars_div_4",
        },
    )


def apply_decision(row: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
    if decision.get("content_sha256") != row["content_sha256"]:
        raise ValueError("Conteúdo mudou: revisão precisa ser refeita")
    if decision.get("status") not in ("approved", "corrected", "suspended", "rejected"):
        raise ValueError("Status inválido")
    if not clean(decision.get("reviewer")) or not clean(decision.get("rationale")):
        raise ValueError("Revisor e justificativa obrigatórios")
    corrections = decision.get("corrections", {})
    if not isinstance(corrections, dict) or set(corrections) - EDITABLE:
        raise ValueError("Correções incluem campos não editáveis")
    if corrections and decision["status"] != "corrected":
        raise ValueError("Alterações exigem status corrected")
    result = row | corrections
    for field in ("name", "address", "ra_canonica", "subarea", "phone"):
        if result.get(field) is not None:
            result[field] = clean(result[field])
    if row.get("change_type") == "missing_from_source" and not decision.get("missing_action"):
        raise ValueError("Ausência requer missing_action: keep_with_caveat ou exclude")
    if row.get("change_type") == "missing_from_source":
        action = decision["missing_action"]
        if action not in ("keep_with_caveat", "exclude"):
            raise ValueError("missing_action inválida")
        if action == "exclude" and decision["status"] in ("approved", "corrected"):
            raise ValueError("Exclusão exige rejected ou suspended")
        result["source_caveat"] = (
            "missing_from_latest_source" if action == "keep_with_caveat" else None
        )
    result["phone"] = normalize_phone(result.get("phone"))
    if "google_maps_url" in corrections and "google_maps_url_kind" not in corrections:
        result["google_maps_url_kind"] = "manual"
    kind = result.get("google_maps_url_kind") or "generated_search"
    if kind not in ("generated_search", "generated_coordinates", "manual"):
        raise ValueError("Tipo de link Maps inválido")
    if kind != "manual":
        result["google_maps_url"] = map_url(result)
        result["google_maps_url_kind"] = (
            "generated_coordinates"
            if result.get("coord_verified")
            and result.get("coord_precision") in ("oficial", "geocoded_address")
            else "generated_search"
        )
    elif not maps_url_valid(result.get("google_maps_url")):
        raise ValueError("Link Google Maps inválido: use HTTPS e domínio Google Maps reconhecido")
    errors = set(validate(result)) - {"unmapped_ra", "possible_test_establishment"}
    if errors and decision["status"] in ("approved", "corrected"):
        raise ValueError(f"Cadastro inválido: {sorted(errors)}")
    result.update(human_corrections=corrections, review_status=decision["status"])
    result["content_sha256"] = content_hash(result)
    return result


def prepare(
    local: Path, output: Path, aliases_path: Path, previous: Path | None = None
) -> dict[str, Any]:
    import importlib.util
    import shutil

    metadata_path = local / "raw/primary.xlsx.http.json"
    if not metadata_path.exists():
        metadata_path = local / "raw/primary.http.json"
    metadata = read(metadata_path)
    binary = hashlib.sha256((local / "raw/primary.xlsx").read_bytes()).hexdigest()
    if binary != metadata["sha256"]:
        raise ValueError("Hash XLSX divergente")
    spec = importlib.util.spec_from_file_location("pfpb_local_reader", local / "pipeline.py")
    if spec is None or spec.loader is None:
        raise ValueError("Parser local indisponível")
    parser = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parser)
    date, extracted = extract_workbook(parser.workbook(local / "raw/primary.xlsx"))
    source = dict(
        source_file_sha256=binary,
        source_url=metadata.get("url"),
        source_page_url=metadata.get("source_page_url"),
        source_collected_at_utc=metadata["retrieved_at"],
        source_declared_updated_at=date,
        source_kind=metadata.get("source_kind", "official_download"),
        source_filename=metadata.get("source_filename", "primary.xlsx"),
    )
    old_batch = read(output / "batch.json") if (output / "batch.json").exists() else None
    old = jsonl(output / "candidates.jsonl") if (output / "candidates.jsonl").exists() else []
    old_decisions = (
        read(output / "decisoes-revisao.json")
        if (output / "decisoes-revisao.json").exists()
        else {}
    )
    current_output_batch = old_batch
    newest_date = old_batch["source"]["source_declared_updated_at"] if old_batch else None
    if previous:
        if (previous / "release.json").exists():
            release = Release.load(previous)
            old, old_batch = release.records, release.manifest
            old_decisions = release.decisions | old_decisions
        else:
            old, old_batch = jsonl(previous / "candidates.jsonl"), read(previous / "batch.json")
            old_decisions = read(previous / "decisoes-revisao.json") | old_decisions
        newest_date = max(newest_date or "", old_batch["source"]["source_declared_updated_at"])
    if newest_date and date < newest_date:
        write(
            local / "cache/last_prepare_check.json",
            dict(
                event="source_date_regression",
                candidate_date=date,
                current_date=newest_date,
            ),
        )
        raise ValueError("Regressão da data da fonte: lote atual preservado")
    aliases = read(aliases_path)
    rows = []
    for original in extracted:
        item = dict(id=original["cnpj_digits"], name=original["name"], address=original["address"])
        evidence = dict(
            original_neighborhood=original["bairro_original"],
            sheet=original["sheet_name"],
            row=original["source_row"],
        )
        row = normalize_record(item, evidence, aliases, source)
        row["official"].update(
            cells=original["cells"],
            column_mapping=original["column_mapping"],
            municipio=original["municipio"],
            uf="DF",
        )
        rows.append(row)
    if len({r["establishment_id"] for r in rows}) != len(rows):
        raise ValueError("Identidade duplicada")
    old_by_id = {r["establishment_id"]: r for r in old}
    for row in rows:
        prior = old_by_id.get(row["establishment_id"])
        if prior is None:
            same_cnpj = [r for r in old if r["cnpj_digits"] == row["cnpj_digits"]]
            # Apenas referência comparativa: não transfere identidade nem aprovação.
            prior = same_cnpj[0] if len(same_cnpj) == 1 else None
        row["previous"] = {k: v for k, v in prior.items() if k != "previous"} if prior else None
        # Schema antigo não tinha o indicador de Maps; comparar valores efetivos equivalentes.
        prior_view = (
            prior | {"google_maps_url_kind": prior.get("google_maps_url_kind", "generated_search")}
            if prior
            else None
        )
        row["change_type"] = (
            ("unchanged" if content_hash(prior_view) == row["content_sha256"] else "modified")
            if prior_view
            else "added"
        )
        row["possible_previous_ids"] = [
            r["establishment_id"]
            for r in old
            if r["cnpj_digits"] == row["cnpj_digits"]
            and r["establishment_id"] != row["establishment_id"]
        ]
    current_ids = {r["establishment_id"] for r in rows}
    old_cnpj, new_cnpj = {r["cnpj_digits"] for r in old}, {r["cnpj_digits"] for r in rows}
    differences: dict[str, Any] = dict(
        baseline_source=old_batch["source"] if old_batch else None,
        added_cnpjs=sorted(new_cnpj - old_cnpj),
        missing_cnpjs=sorted(old_cnpj - new_cnpj),
        missing_records=[
            {k: v for k, v in r.items() if k != "previous"}
            for r in old
            if r["cnpj_digits"] not in new_cnpj
        ],
        previous_address_records=[
            {k: v for k, v in r.items() if k != "previous"}
            for r in old
            if r["cnpj_digits"] in new_cnpj and r["establishment_id"] not in current_ids
        ],
        changes={
            kind: sum(r["change_type"] == kind for r in rows)
            for kind in ("added", "modified", "unchanged")
        },
    )
    incoming_hash = dataset_hash(rows)
    decisions = {
        r["establishment_id"]: old_decisions[r["establishment_id"]]
        for r in rows
        if r["establishment_id"] in old_decisions
        and old_decisions[r["establishment_id"]]["content_sha256"] == r["content_sha256"]
    }
    report = dict(
        source=source,
        canonical_dataset_sha256=incoming_hash,
        total=len(rows),
        event="data_changed",
        differences=dict(
            added_cnpjs=len(differences["added_cnpjs"]),
            missing_cnpjs=len(differences["missing_cnpjs"]),
            **differences["changes"],
        ),
    )
    event_baseline = current_output_batch or old_batch
    if (
        event_baseline
        and event_baseline.get(
            "input_dataset_sha256", event_baseline.get("canonical_dataset_sha256")
        )
        == incoming_hash
    ):
        old_source = event_baseline["source"]
        if any(
            old_source.get(k) != source.get(k)
            for k in (
                "source_url",
                "source_page_url",
                "source_declared_updated_at",
                "source_kind",
                "source_filename",
            )
        ):
            report["event"] = "provenance_updated"
        elif old_source["source_file_sha256"] == binary:
            report["event"] = "unchanged"
        else:
            report["event"] = "xlsx_formatting_only"
    if current_output_batch and current_output_batch["source"]["source_file_sha256"] != binary:
        archive = (
            local / "curation_snapshots" / current_output_batch["source"]["source_file_sha256"]
        )
        archive.mkdir(parents=True, exist_ok=True)
        for path in output.iterdir():
            if path.is_file() and not (archive / path.name).exists():
                shutil.copy2(path, archive / path.name)
    write_jsonl(output / "candidates.jsonl", rows)
    write(output / "decisoes-revisao.json", decisions)
    write(output / "batch.json", report)
    write(output / "differences.json", differences)
    return report


def publish(curation: Path, target: Path) -> dict[str, Any]:
    rows = jsonl(curation / "candidates.jsonl")
    decisions = read(curation / "decisoes-revisao.json")
    if not rows or target.exists():
        raise ValueError("Lote vazio ou destino já existente")
    approved: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for row in rows:
        decision = decisions.get(row["establishment_id"])
        if not decision or not decision.get("reviewed_at_utc"):
            raise ValueError("Gate Gold: pendências de revisão humana")
        result = apply_decision(row, decision)
        result.pop("previous", None)
        (approved if result["review_status"] in ("approved", "corrected") else excluded).append(
            result
        )
    if not approved:
        raise ValueError("Gate Gold: nenhuma entidade aprovada")
    batch = read(curation / "batch.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staging = Path(tmp) / "release"
        staging.mkdir()
        write_jsonl(staging / "establishments.jsonl", approved)
        write_jsonl(staging / "chunks.jsonl", [chunk(r) for r in approved])
        write_jsonl(staging / "exclusions.jsonl", excluded)
        write(staging / "domain_review.json", decisions)
        token_counts = sorted(chunk(r)["token_stats"]["tokens"] for r in approved)
        manifest = dict(
            architecture="pfpb-medallion-gold",
            schema_version=1,
            release_version=target.name,
            published_at_utc=now(),
            source=batch["source"],
            canonical_dataset_sha256=dataset_hash(approved),
            input_dataset_sha256=batch["canonical_dataset_sha256"],
            counts={
                "input_total": len(rows),
                "approved": len(approved),
                "excluded": len(excluded),
                "pending": 0,
            },
            token_stats={
                "indexed_total_estimated": sum(token_counts),
                "indexed_mean_estimated": sum(token_counts) / len(token_counts),
                "indexed_p95_estimated": token_counts[math.ceil(len(token_counts) * 0.95) - 1],
                "indexed_max_estimated": max(token_counts),
                "estimated": True,
                "measurement_method": "heuristic_chars_div_4",
            },
            artifacts={
                p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in staging.iterdir()
            },
        )
        manifest["release_fingerprint"] = digest(manifest)
        write(staging / "release.json", manifest)
        for attempt in range(5):
            try:
                if target.exists():
                    raise FileExistsError("Destino já existe; release imutável")
                staging.rename(target)
                break
            except PermissionError:
                # Handles transitórios de indexadores/antivírus no Windows podem impedir rename.
                # A publicação continua sendo uma única troca de diretório, sem sobrescrita.
                if os.name != "nt" or attempt == 4 or target.exists():
                    raise
                time.sleep(0.05 * 2**attempt)
    return manifest


class Release:
    """Carrega somente Gold íntegro; candidatos nunca são índices de produção."""

    def __init__(
        self,
        folder: Path,
        manifest: dict[str, Any],
        records: list[dict[str, Any]],
        chunks: list[dict[str, Any]],
        decisions: dict[str, Any],
    ) -> None:
        self.folder, self.manifest = folder, manifest
        self.records, self.chunks, self.decisions = records, chunks, decisions

    @classmethod
    def load(cls, folder: Path) -> Release:
        manifest = read(folder / "release.json")
        if manifest.get("architecture") != "pfpb-medallion-gold":
            raise ValueError("Não é release Gold PFPB")
        unsigned = {k: v for k, v in manifest.items() if k != "release_fingerprint"}
        if digest(unsigned) != manifest["release_fingerprint"]:
            raise ValueError("Fingerprint divergente")
        required = {
            "establishments.jsonl",
            "chunks.jsonl",
            "exclusions.jsonl",
            "domain_review.json",
        }
        if set(manifest["artifacts"]) != required:
            raise ValueError("Manifesto incompleto")
        for name, expected in manifest["artifacts"].items():
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Hash divergente: {name}")
        rows, chunks = jsonl(folder / "establishments.jsonl"), jsonl(folder / "chunks.jsonl")
        ids = {r["establishment_id"] for r in rows}
        if (
            len(ids) != len(rows)
            or len(chunks) != len(rows)
            or ids != {c["establishment_id"] for c in chunks}
        ):
            raise ValueError("Cardinalidade inválida")
        if any(
            r["review_status"] not in ("approved", "corrected")
            or r["content_sha256"] != content_hash(r)
            for r in rows
        ):
            raise ValueError("Registro não aprovado ou alterado")
        if ids & {r["establishment_id"] for r in jsonl(folder / "exclusions.jsonl")}:
            raise ValueError("Exclusão vazou para Gold")
        if dataset_hash(rows) != manifest["canonical_dataset_sha256"]:
            raise ValueError("Hash cadastral divergente")
        if any(c != chunk(r) for c, r in zip(chunks, rows, strict=True)):
            raise ValueError("Chunk divergente do cadastro")
        decisions = read(folder / "domain_review.json")
        if any(
            not decisions.get(r["establishment_id"], {}).get("reviewer")
            or not decisions[r["establishment_id"]].get("rationale")
            or decisions[r["establishment_id"]].get("status") != r["review_status"]
            for r in rows
        ):
            raise ValueError("Decisões incompletas ou incompatíveis")
        return cls(folder, manifest, rows, chunks, decisions)
