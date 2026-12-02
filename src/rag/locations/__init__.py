"""Curadoria de unidades públicas SUS-DF e resolução territorial CEP -> UBS."""

from __future__ import annotations

from rag.locations.cep_resolver import (
    CepProviderPort,
    CepRawAddress,
    CepResolutionResult,
    HttpCepProvider,
    ReferenceUbsInfo,
    buscar_ubs_por_cep,
    coordenada_valida_cep_df,
    extrair_ra_e_subarea,
    formatar_cep,
    normalizar_cep,
    resolve_cep_to_ubs,
)
from rag.locations.units import (
    PublicUnitsRelease,
    build_public_units_records,
    load_territorial_vocab,
    publish_public_units_release,
)

__all__ = [
    "CepProviderPort",
    "CepRawAddress",
    "CepResolutionResult",
    "HttpCepProvider",
    "PublicUnitsRelease",
    "ReferenceUbsInfo",
    "build_public_units_records",
    "buscar_ubs_por_cep",
    "coordenada_valida_cep_df",
    "extrair_ra_e_subarea",
    "formatar_cep",
    "load_territorial_vocab",
    "normalizar_cep",
    "publish_public_units_release",
    "resolve_cep_to_ubs",
]
