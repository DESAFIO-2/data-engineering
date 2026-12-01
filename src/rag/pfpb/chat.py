"""Roteamento aditivo PFPB; não substitui o catálogo de medicamentos."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from rag.core.config import ROOT, _env, get_settings
from rag.pfpb.data import Release, normalize, read
from rag.pfpb.search import VectorIndex, render_reply, search_pfpb


def location_intent(question: str) -> bool:
    q = normalize(question)
    return bool(
        re.search(r"\b(pfpb|farmacia popular|farmacias populares|drogaria)\b", q)
        and re.search(
            r"\b(onde|endereco|mapa|drogaria|quantas farmacias|quais farmacias|"
            r"liste|cnpj|cep|telefone|proxima|estoque|saldo)\b",
            q,
        )
    )


def reply(question: str, cache: dict[str, Any]) -> str | None:
    q = normalize(question)
    wants_rules = bool(
        re.search(r"\b(documentos|documentacao|receita|regras)\b", q)
        and re.search(r"\b(pfpb|farmacia popular|farmacias populares)\b", q)
    )
    if not location_intent(question) and not wants_rules:
        return None
    env = _env()
    rules_response = _rules_reply(question, env) if wants_rules else None
    if not location_intent(question):
        return rules_response
    configured = env.get("APP_PFPB_RELEASE_DIR")
    if not configured:
        message = (
            "Cadastro PFPB ainda não habilitado: falta release aprovado e APP_PFPB_RELEASE_DIR."
        )
        return (rules_response + "\n\nCadastros PFPB:\n" + message) if rules_response else message
    folder = Path(configured)
    folder = folder if folder.is_absolute() else ROOT / folder
    key = "pfpb:" + str(folder)
    if key not in cache:
        cache[key] = Release.load(folder)
    release = cache[key]
    q = normalize(question)
    filters = {}
    aliases = read(ROOT / "data/vocab/pfpb_ra_aliases.json")["aliases"]
    ras = {entry["ra"] for entry in aliases.values()}
    matches = [ra for ra in ras if re.search(r"(?<!\w)" + re.escape(normalize(ra)) + r"(?!\w)", q)]
    # Não converter duas RAs explícitas em uma única escolha arbitrária.
    if len(matches) > 1:
        longest = max(matches, key=len)
        if not all(normalize(ra) in normalize(longest) for ra in matches):
            return "Informe uma RA por consulta para aplicar o filtro sem ambiguidade."
        matches = [longest]
    if matches:
        filters["ra_canonica"] = matches[0]
    area_matches = [
        (key, entry)
        for key, entry in aliases.items()
        if entry.get("subarea") and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", q)
    ]
    if area_matches:
        _, area = max(area_matches, key=lambda pair: len(pair[0]))
        if filters.get("ra_canonica") and filters["ra_canonica"] != area["ra"]:
            return "Localização ambígua: informe uma RA/subárea por consulta."
        filters.update(ra_canonica=area["ra"], subarea=area["subarea"])
    cep = re.search(r"\b\d{5}-?\d{3}\b", question)
    cnpj = re.search(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b", question)
    if cep:
        filters["cep_digits"] = re.sub(r"\D", "", cep.group())
    if cnpj:
        filters["cnpj_digits"] = re.sub(r"\D", "", cnpj.group())
    mode = (
        "nearby"
        if "proxima" in q
        else "count"
        if "quantas" in q
        else "contact"
        if "telefone" in q
        else "exact_id"
        if cnpj
        else "listing"
        if filters or re.search(r"\b(liste|quais farmacias)\b", q)
        else "ranked"
    )
    strategy = env.get("APP_PFPB_STRATEGY", "lexical")
    index = None
    if strategy != "lexical" and mode == "ranked":
        from rag.core.providers import google_embeddings

        settings = get_settings()
        location = Path(env.get("APP_PFPB_INDEX_DIR", ""))
        if not location.is_absolute():
            location = ROOT / location
        index = VectorIndex(
            release,
            location,
            settings.rag_embedding_model,
            google_embeddings(settings.rag_embedding_model, settings.google_api_keys),
        )
    result = search_pfpb(
        question, release, strategy=strategy, index=index, filters=filters, mode=mode
    )
    response = render_reply(result)
    if rules_response:
        response = rules_response + "\n\nCadastros PFPB:\n" + response
    return response


def _rules_reply(question: str, env: dict[str, str]) -> str:
    from importlib import import_module

    path = Path(
        env.get(
            "APP_PFPB_COMPLEMENTARY_RELEASE_DIR",
            "data/releases/complementares-v1-aprovado-2026-11-29",
        )
    )
    path = path if path.is_absolute() else ROOT / path
    if not (path / "release.json").exists():
        return "Regras e documentos: release complementar aprovado não está disponível."
    try:
        comp_index = import_module("rag.consolidated.complementary_index")
        comp_search = import_module("rag.consolidated.complementary_search")
    except ModuleNotFoundError:
        return "Regras e documentos: módulo complementar não está disponível."
    rules = comp_search.search_complementary(
        question,
        comp_index.ComplementaryRelease.load(path),
        strategy="lexical",
        explicit_filters={"canal_servico": "farmacia_popular"},
    )
    text = (
        "\n".join(
            f"{r['text']}\nFonte: {r['source_url']} [{r['section_id']}]" for r in rules["results"]
        )
        or rules["message"]
    )
    return "Regras e documentos:\n" + text
