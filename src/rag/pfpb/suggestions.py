"""Sugestões determinísticas de curadoria; nunca constituem decisões humanas."""

from __future__ import annotations

import re
from typing import Any

from rag.pfpb.data import clean, digest, normalize, normalize_phone, validate

RULE_VERSION = "pfpb-review-suggestions-v1"


def suggest_review(row: dict[str, Any], aliases: dict[str, Any]) -> dict[str, Any]:
    corrections: dict[str, Any] = {}
    evidence: list[dict[str, Any]] = []
    issues = set(validate(row)) | set(row.get("inconsistencies", []))
    action = "approved"
    reasons = [
        "CNPJ, nome e endereço passaram nas validações cadastrais. Conferir com a linha da fonte."
    ]
    if "possible_test_establishment" in issues:
        action = "rejected"
        reasons = [
            "O nome indica cadastro de testes/homologação; conferir a origem antes de rejeitar."
        ]
        evidence.append({"field": "name", "value": row["name"], "rule": "test_name_marker"})
    elif "invalid_cnpj" in issues:
        action = "rejected"
        reasons = [
            "CNPJ inválido; conferir a identificação na fonte antes de rejeitar o candidato."
        ]
        evidence.append(
            {"field": "cnpj_digits", "value": row["cnpj_digits"], "rule": "cnpj_validation"}
        )
    elif row.get("change_type") == "missing_from_source":
        action = "suspended"
        reasons = [
            "Registro ausente na versão consultada; conferir antes de decidir sua publicação."
        ]
    elif issues - {"unmapped_ra", "possible_test_establishment"}:
        action = "suspended"
        reasons = ["Há inconsistências que exigem conferência: " + ", ".join(sorted(issues)) + "."]
    else:
        if not row.get("ra_canonica"):
            # Bairro exato primeiro; endereço somente com correspondência territorial única.
            vocabulary = aliases.get("aliases", {})
            bairro = normalize(row.get("bairro_original") or "")
            matches = [(bairro, vocabulary[bairro])] if bairro in vocabulary else []
            field = "bairro_original"
            if not matches:
                field = "address"
                address = normalize(row["address"])
                matches = [
                    (name, rule)
                    for name, rule in vocabulary.items()
                    if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", address)
                ]
                matches = [
                    (name, rule)
                    for name, rule in matches
                    if not any(name != other and name in other for other, _ in matches)
                ]
            if matches and len({rule["ra"] for _, rule in matches}) == 1:
                name, rule = max(matches, key=lambda match: len(match[0]))
                corrections.update(
                    ra_canonica=rule["ra"],
                    ra_resolution_method="human_correction",
                    ra_rule_reference="human_review_panel",
                )
                if rule.get("subarea"):
                    corrections["subarea"] = rule["subarea"]
                evidence.append(
                    {
                        "field": field,
                        "value": row.get(field),
                        "matched_alias": name,
                        "rule_reference": aliases.get("version"),
                    }
                )
                reasons.append(
                    "RA proposta a partir de alias territorial explícito e único; "
                    "conferir antes de aplicar."
                )
            else:
                reasons.append(
                    "RA sem evidência única: manter null, "
                    "sem inferência por bairro genérico ou CEP."
                )
        phone = normalize_phone(row.get("phone"))
        if phone != row.get("phone"):
            corrections["phone"] = phone
            evidence.append({"field": "phone", "value": row.get("phone"), "rule": "format_only"})
        for field in ("name", "address"):
            if clean(row[field]) != row[field]:
                corrections[field] = clean(row[field])
                evidence.append({"field": field, "value": row[field], "rule": "whitespace_only"})
        if corrections:
            action = "corrected"
            reasons.append(
                "As correções propostas não preenchem contatos ou coordenadas desconhecidos."
            )
        else:
            reasons.append(
                "CEP, telefone e coordenadas ausentes podem continuar null; "
                "aprovação não confirma estoque ou operação atual."
            )
        if row.get("possible_previous_ids"):
            reasons.append(
                "Mesmo CNPJ aparece com outro endereço anterior: conferir a comparação; "
                "não assumir continuidade automaticamente."
            )
    result = dict(
        action=action,
        rationale=" ".join(reasons),
        corrections=corrections,
        evidence=evidence,
        rule_version=RULE_VERSION,
        content_sha256=row["content_sha256"],
    )
    result["suggestion_id"] = digest(result)
    return result
