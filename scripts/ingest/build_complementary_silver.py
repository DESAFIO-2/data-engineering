"""Camada Silver Medallion para Fontes Complementares (C01-C17) do RemedIA.

Executa:
1. Limpeza estrutural e economia de tokens (remoção de menus laterais Liferay/SES-DF,
   tabelas de reembolso financeiro B2B e artigos exclusivos de punição a CNPJ em C17,
   correção de mojibake em C16 e marcação de rejeição do formulário em branco C10);
2. Segmentação semântica em Seções Pai (`parent_sections.jsonl`) nunca cortando
   artigos ou listas de documentos ao meio;
3. Geração de Trechos Filhos (`child_chunks.jsonl`) com Cabeçalho Contextual Imutável
   otimizados para indexação no ChromaDB (`models/gemini-embedding-2`) e `rank-bm25`;
4. Preservação de decisões humanas já assinadas cujo `section_sha256` não sofreu deriva.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / "data/manifests/fontes-complementares.json"
SILVER_DIR = ROOT / "data/curation/complementares"

EscopoType = Literal[
    "medicamento_regra",
    "exame_acesso_sisreg",
    "exame_documentacao",
    "geral",
]
InstituicaoType = Literal["MS-PFPB", "MS-CEAF", "MS-DAF", "SES-DF"]
CanalServicoType = Literal[
    "farmacia_popular",
    "ubs",
    "atencao_secundaria",
    "ceaf",
    "cesaf",
    "cbaf",
    "geral",
]
ReviewStatusType = Literal["pending", "approved", "corrected", "suspended", "rejected"]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ParentSectionModel(BaseModel):
    """Seção Pai completa (artigo normativo ou tópico integral de atendimento)."""

    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=3)
    source_id: str = Field(min_length=2)
    title: str = Field(min_length=3)
    section_heading: str = Field(min_length=3)
    raw_excerpt: str = Field(min_length=10)
    text: str = Field(min_length=20)
    escopo: EscopoType
    instituicao: InstituicaoType
    canal_servico: CanalServicoType
    territory: Literal["Brasil", "DF"]
    vigente: bool = True
    review_status: ReviewStatusType = "pending"
    recommended_decision: ReviewStatusType = "approved"
    audit_alert: str = ""
    reviewer: str | None = None
    reviewed_at_utc: str | None = None
    rationale: str | None = None
    source_url: str = Field(min_length=8)
    source_sha256: str = Field(min_length=16)
    source_text_sha256: str = Field(min_length=16)
    section_sha256: str = Field(min_length=64)
    collected_at_utc: str
    version: str


class ChildChunkModel(BaseModel):
    """Chunk Filho com Cabeçalho Contextual Imutável para ChromaDB + Gemini Embeddings 2."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(min_length=5)
    parent_section_id: str = Field(min_length=3)
    source_id: str = Field(min_length=2)
    child_index: int = Field(ge=0)
    contextual_header: str = Field(min_length=10)
    text: str = Field(min_length=30)
    clean_body: str = Field(min_length=20)
    char_len: int = Field(ge=20)
    escopo: EscopoType
    instituicao: InstituicaoType
    canal_servico: CanalServicoType
    territory: Literal["Brasil", "DF"]
    vigente: bool
    review_status: ReviewStatusType
    source_url: str
    source_sha256: str
    parent_section_sha256: str
    chunk_sha256: str


def clean_portal_noise(raw: str) -> str:
    """Remove menus laterais da SES-DF, carimbos CMS e corrige mojibake da BVS."""
    text = raw.replace("n\ufffdo", "não").replace("Minist\ufffdrio", "Ministério")
    text = text.replace("Sa\ufffdde", "Saúde").replace("\u200b", "")
    # Remove bloco de menu lateral Liferay no topo de C02, C03, C04
    text = re.sub(
        r"^ONCOLOGIA\n(?:[^\n]+\n){1,9}?\d{2}/\d{2}/\d{2}\s+às\s+\d{2}h\d{2}\s*-\s*Atualizado em[^\n]+\n",
        "",
        text,
        flags=re.MULTILINE,
    )
    # Remove carimbos intermediários do Liferay (ex.: "2201442\n12/08/22 às 07h08 - Atualizado em...")
    text = re.sub(
        r"^(?:\d{6,8}\n)?\d{2}/\d{2}/\d{2}\s+às\s+\d{2}h\d{2}\s*-\s*Atualizado em[^\n]+\n",
        "",
        text,
        flags=re.MULTILINE,
    )
    # Remove cabeçalho burocrático DOU no topo de C16/C17
    text = re.sub(
        r"^ADVERTÊNCIA\nEste texto não substitui o publicado no Diário Oficial da\nUnião\n",
        "",
        text,
        flags=re.MULTILINE,
    )
    # Remove carimbo "Publicado em ... Atualizado em ... Resposta" de C15
    text = re.sub(
        r"\nPublicado em\n[^\n]+\nAtualizado em\n[^\n]+\nResposta\n",
        "\n",
        text,
    )
    # Normaliza múltiplas quebras ou pipes órfãos
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def clean_legislation_text(text: str) -> str:
    """Remove notas intrusivas da BVS e compacta reticências longas em atos normativos."""
    cleaned = text.replace(" Versão da Consultoria Jurídica junto ao Ministério da Saúde;", "")
    cleaned = cleaned.replace("Versão da Consultoria Jurídica junto ao Ministério da Saúde;", "")
    # Junta quebras artificiais como 'Art.\n87' -> 'Art. 87'
    cleaned = re.sub(r'\bArt\.\s*\n\s*(\d+[ºo]?)', r"Art. \1", cleaned)
    # Compacta sequências extensas de pontilhado '.........' em '[...]'
    cleaned = re.sub(r"\.{5,}", " [...]", cleaned)
    lines: list[str] = []
    for raw in cleaned.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or line == "[...]":
            continue
        lines.append(line)
    return "\n".join(lines)


_LEGAL_ARTICLE_START_RE = re.compile(r'^"?Art\.?\s+\d+[ºo]?\b', re.IGNORECASE)
_LEGAL_HEADING_START_RE = re.compile(
    r"^(?:ANEXO\b|CAP[ÍI]TULO\b|SE[ÇC][ÃA]O\b|Ministério da Saúde\b|DO PROGRAMA\b|DAS DISPOSI[ÇC][ÕO]ES\b)",
    re.IGNORECASE,
)


def split_legislation_into_child_bodies(text: str, max_chars: int = 1250) -> list[str]:
    """Segmenta portarias/atos normativos por unidade jurídica completa (`Art. XX` + §§ + incisos + alíneas)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    units: list[list[str]] = []
    current_unit: list[str] = []
    seen_first_article = False

    for line in lines:
        is_art = _LEGAL_ARTICLE_START_RE.match(line) is not None
        is_heading = _LEGAL_HEADING_START_RE.match(line) is not None
        current_is_heading_only = bool(current_unit) and all(
            _LEGAL_HEADING_START_RE.match(x) is not None
            or (len(x) <= 85 and _LEGAL_ARTICLE_START_RE.match(x) is None)
            for x in current_unit
        )
        if is_art:
            seen_first_article = True
            if current_unit and not current_is_heading_only:
                units.append(current_unit)
                current_unit = [line]
            else:
                current_unit.append(line)
        elif is_heading and seen_first_article and current_unit and not current_is_heading_only:
            units.append(current_unit)
            current_unit = [line]
        else:
            current_unit.append(line)
    if current_unit:
        units.append(current_unit)

    unit_texts = ["\n".join(u) for u in units]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for unit in unit_texts:
        starts_structural = bool(
            re.match(r"^(?:ANEXO\b|CAP[ÍI]TULO\b)", unit, re.IGNORECASE)
        )
        cur_ends_with_colon = bool(cur) and cur[-1].strip().endswith(":")
        add_len = len(unit) + (1 if cur else 0)
        # Inicia novo chunk quando abre ANEXO/CAPÍTULO ou ultrapassa max_chars,
        # exceto se o bloco atual terminar em ':' (ex.: '...com as seguintes alterações:')
        if cur and not cur_ends_with_colon and (starts_structural or cur_len + add_len > max_chars):
            chunks.append("\n".join(cur))
            cur = [unit]
            cur_len = len(unit)
        else:
            cur.append(unit)
            cur_len += add_len
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def _extract_between(text: str, start_marker: str, end_marker: str | None = None) -> str:
    start_idx = text.find(start_marker)
    if start_idx == -1:
        start_idx = 0
    if end_marker:
        end_idx = text.find(end_marker, start_idx + len(start_marker))
        if end_idx != -1:
            return text[start_idx:end_idx].strip()
    return text[start_idx:].strip()


def build_curated_sections_for_source(
    src_meta: dict[str, Any],
    raw_text: str,
) -> list[dict[str, Any]]:
    """Segmenta cada fonte C01-C17 em Seções Pai limpas, sem cortar regras ao meio."""
    sid = src_meta["source_id"]
    cleaned = clean_portal_noise(raw_text)

    if sid == "C01":
        s1_raw = _extract_between(raw_text, "Farmácia Popular", "Pacientes acamados")
        s1_clean = _extract_between(cleaned, "Farmácia Popular", "Participação de farmácias")
        s1_access = _extract_between(
            cleaned, "Acesso ao programa", "Pacientes acamados ou impossibilitados"
        )
        s2_raw = _extract_between(
            raw_text, "Pacientes acamados", "Programa Dignidade Menstrual"
        )
        s2_clean = _extract_between(
            cleaned, "Pacientes acamados", "Programa Dignidade Menstrual"
        )
        s3_raw = _extract_between(raw_text, "Programa Dignidade Menstrual", "Mais informações")
        s3_clean = _extract_between(cleaned, "Programa Dignidade Menstrual", "Mais informações")
        return [
            {
                "section_id": "C01-S01",
                "section_heading": "Acesso ao Programa Farmácia Popular, indicações gratuitas e fraldas geriátricas",
                "raw_excerpt": s1_raw,
                "text": f"{s1_clean}\n{s1_access}".strip(),
                "escopo": "medicamento_regra",
                "instituicao": "MS-PFPB",
                "canal_servico": "farmacia_popular",
                "recommended_decision": "approved",
                "audit_alert": "Conferir remoção do aviso B2B de golpes a drogarias e preservar requisitos de fralda geriátrica (60+ ou PcD com CID).",
            },
            {
                "section_id": "C01-S02",
                "section_heading": "Pacientes acamados ou impossibilitados e regras de representação/procuração",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-PFPB",
                "canal_servico": "farmacia_popular",
                "recommended_decision": "corrected",
                "audit_alert": "PENDÊNCIA AUDITORIA (C01-S01/S02): Validar alternativas de representação legal (decisão judicial, procuração pública, procuração particular com firma reconhecida ou assinatura eletrônica e responsabilidade por menor).",
            },
            {
                "section_id": "C01-S03",
                "section_heading": "Programa Dignidade Menstrual — retirada gratuita de absorventes higiênicos",
                "raw_excerpt": s3_raw,
                "text": s3_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-PFPB",
                "canal_servico": "farmacia_popular",
                "recommended_decision": "approved",
                "audit_alert": "Preservar regra de autorização via Meu SUS Digital/UBS/CRAS (validade 180 dias) e dispensa de responsável para menores de 16 anos.",
            },
        ]

    if sid == "C02":
        s1_raw = _extract_between(raw_text, "ONCOLOGIA", "Medicamentos injetáveis:")
        s1_clean = _extract_between(
            cleaned, "Farmácias Unidade Básica de Saúde", "Medicamentos injetáveis:"
        ).replace("Consulte o número do seu cartão SUS\n", "")
        s2_raw = _extract_between(raw_text, "Medicamentos injetáveis:")
        s2_clean = _extract_between(cleaned, "Medicamentos injetáveis:")
        return [
            {
                "section_id": "C02-S01",
                "section_heading": "Documentação obrigatória e restrições etárias nas Farmácias das UBS (SES-DF)",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ubs",
                "recommended_decision": "approved",
                "audit_alert": "Menu lateral 'ONCOLOGIA / Farmácias Vivas' removido para evitar poluição de embedding. Conferir proibição para <12 anos desacompanhados e controlados apenas para >18 anos.",
            },
            {
                "section_id": "C02-S02",
                "section_heading": "Aplicação de medicamentos injetáveis na sala da UBS e descarte correto",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ubs",
                "recommended_decision": "approved",
                "audit_alert": "Conferir aplicação de injetáveis padronizados pela equipe de enfermagem na UBS.",
            },
        ]

    if sid == "C03":
        s1_raw = _extract_between(
            raw_text, "ONCOLOGIA", "Locais e Horários de Funcionamento"
        )
        s1_clean = _extract_between(
            cleaned, "Farmácias Ambulatoriais", "Locais e Horários de Funcionamento"
        ).replace("Lista dos medicamentos dispensados por local\n", "")
        s2_raw = _extract_between(
            raw_text,
            "Locais e Horários de Funcionamento",
            "Informações relevantes sobre as doenças",
        )
        s2_clean = _extract_between(
            cleaned,
            "Locais e Horários de Funcionamento",
            "Informações relevantes sobre as doenças",
        )
        return [
            {
                "section_id": "C03-S01",
                "section_heading": "Acesso, documentação e validade de receitas na Atenção Secundária (SES-DF)",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "atencao_secundaria",
                "recommended_decision": "approved",
                "audit_alert": "Menu lateral removido. Isolar regra de validade da Média Complexidade (até 180 dias uso contínuo; 30 dias sem indicação contínua) no canal atencao_secundaria.",
            },
            {
                "section_id": "C03-S02",
                "section_heading": "Polos, endereços e regras específicas de Policlínicas, CAPS, HUB, HBDF, CESMU e CEDIN",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "atencao_secundaria",
                "recommended_decision": "approved",
                "audit_alert": "Preservar restrição de que farmácias dos CAPS atendem exclusivamente pacientes acompanhados no respectivo CAPS.",
            },
        ]

    if sid == "C04":
        s1_raw = _extract_between(
            raw_text,
            "ONCOLOGIA",
            "Áreas atendidas pela Farmácia do Componente Especializado da Asa Sul",
        )
        s1_clean = _extract_between(
            cleaned,
            "O Componente Especializado da Assistência Farmacêutica (CEAF)",
            "Novo Cadastro: Farmácia de Alto Custo",
        )
        s2_raw = _extract_between(
            raw_text,
            "Áreas atendidas pela Farmácia do Componente Especializado da Asa Sul",
            "ATENDIMENTOS PRESENCIAL DE CADASTRO DE PRIMEIRA VEZ SEM AGENDAMENTO:",
        )
        s2_clean = _extract_between(
            cleaned,
            "Novo Cadastro: Farmácia de Alto Custo",
            "ATENDIMENTOS PRESENCIAL DE CADASTRO DE PRIMEIRA VEZ SEM AGENDAMENTO:",
        )
        s3_raw = _extract_between(
            raw_text,
            "ATENDIMENTOS PRESENCIAL DE CADASTRO DE PRIMEIRA VEZ SEM AGENDAMENTO:",
            "Onde encontrar?",
        )
        s3_clean = _extract_between(
            cleaned,
            "ATENDIMENTOS PRESENCIAL DE CADASTRO DE PRIMEIRA VEZ SEM AGENDAMENTO:",
            "Onde encontrar?",
        )
        s4_raw = _extract_between(raw_text, "Onde encontrar?", "Saiba mais")
        s4_clean = _extract_between(cleaned, "Onde encontrar?", "Saiba mais")
        return [
            {
                "section_id": "C04-S01",
                "section_heading": "Abertura de processo CEAF-DF, exigência de DCB, agendamento 160 e CEAFDigital",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Removido aviso temporário de inventário de nov/2026 e menu lateral. Preservar exigência de prescrição pelo princípio ativo (DCB) e canais 160 opção 3 / ceafdigital.saude.df.gov.br.",
            },
            {
                "section_id": "C04-S02",
                "section_heading": "Regionalização das Farmácias de Alto Custo (Asa Sul, Ceilândia e Gama) por RA e Entorno",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Conferir lista completa de Regiões Administrativas vinculadas aos núcleos Asa Sul, Ceilândia e Gama.",
            },
            {
                "section_id": "C04-S03",
                "section_heading": "Exceções de primeiro cadastro sem agendamento e Programa Medicamento em Casa (CEAF-DF)",
                "raw_excerpt": s3_raw,
                "text": s3_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "corrected",
                "audit_alert": "Conferir condições do Programa Medicamento em Casa (até 4 pessoas autorizadas; exclusão de medicamentos de aplicação hospitalar) em conjunto com C07.",
            },
            {
                "section_id": "C04-S04",
                "section_heading": "Endereços, contatos e horários dos 3 Núcleos de Farmácia do Componente Especializado (DF)",
                "raw_excerpt": s4_raw,
                "text": s4_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Conferir endereços (Estação 102 Sul, EQNM 18/20 Ceilândia e Praça 1 Setor Leste Gama) e horário de atendimento/senhas.",
            },
        ]

    if sid == "C05":
        s1_raw = _extract_between(raw_text, "Telecuidado Farmacêutico", "Fluxo do serviço")
        s1_clean = _extract_between(cleaned, "Telecuidado Farmacêutico", "Fluxo do serviço")
        s2_raw = _extract_between(raw_text, "Fluxo do serviço")
        s2_clean = _extract_between(cleaned, "Fluxo do serviço")
        return [
            {
                "section_id": "C05-S01",
                "section_heading": "Diretrizes Nacionais do Telecuidado Farmacêutico no SUS e titulação de selexipague (HAP)",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "corrected",
                "audit_alert": "PENDÊNCIA AUDITORIA (C05-S01): O serviço é nacional (parceria MS/Telessaúde UFG para selexipague em HAP), mas a oferta local depende de adesão e implantação pela SES-DF.",
            },
            {
                "section_id": "C05-S02",
                "section_heading": "Fluxo de atendimento do Telecuidado Farmacêutico e requisito de adesão estadual/distrital",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "corrected",
                "audit_alert": "PENDÊNCIA AUDITORIA (C05): Preservar explicitamente as 3 etapas de adesão pela SES (Ofício à CGCEAF, Capacitação e Implantação); não afirmar oferta ativa no DF sem evidência local.",
            },
        ]

    if sid == "C06":
        s1_raw = _extract_between(
            raw_text,
            "Farmácias Ambulatoriais",
            "Quais documentos são necessários?",
        )
        s1_clean = _extract_between(
            cleaned,
            "Farmácias Ambulatoriais",
            "Quais documentos são necessários?",
        )
        s2_raw = _extract_between(
            raw_text,
            "Quais documentos são necessários?",
            "Somente os pacientes do SUS podem receber medicamentos nas Farmácias Ambulatoriais?",
        )
        s2_clean = _extract_between(
            cleaned,
            "Quais documentos são necessários?",
            "Somente os pacientes do SUS podem receber medicamentos nas Farmácias Ambulatoriais?",
        )
        s3_raw = _extract_between(
            raw_text,
            "Somente os pacientes do SUS podem receber medicamentos nas Farmácias Ambulatoriais?",
        )
        s3_clean = _extract_between(
            cleaned,
            "Somente os pacientes do SUS podem receber medicamentos nas Farmácias Ambulatoriais?",
        )
        return [
            {
                "section_id": "C06-Q01",
                "section_heading": "FAQ InfoSaúde: O que são as Farmácias Ambulatoriais da Atenção Secundária no DF",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "atencao_secundaria",
                "recommended_decision": "approved",
                "audit_alert": "Separado de C07 para garantir proveniência individual por fonte.",
            },
            {
                "section_id": "C06-Q04",
                "section_heading": "FAQ InfoSaúde: Documentação básica e validade de receitas nas Farmácias Ambulatoriais",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "atencao_secundaria",
                "recommended_decision": "corrected",
                "audit_alert": "PENDÊNCIA AUDITORIA (C06-Q04/Q05): FAQ de 2024 informa 30 dias (ou até 180 dias para uso contínuo), mas omite exceções da Portaria SES-DF nº 117/2026. Manter restrito ao canal atencao_secundaria sem generalizar para UBS/PFPB.",
            },
            {
                "section_id": "C06-Q06",
                "section_heading": "FAQ InfoSaúde: Atendimento oncológico (HBDF/HRT), CAPS e pacientes da rede privada",
                "raw_excerpt": s3_raw,
                "text": s3_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "atencao_secundaria",
                "review_status": "suspended",
                "recommended_decision": "suspended",
                "audit_alert": "SUSPENSA NA AUDITORIA (C06-Q06): Reúne atendimento oncológico (HBDF/HRT), CAPS e rede privada; manter suspensa do índice ativo até esclarecimento da abrangência oncológica local pela SES-DF.",
            },
        ]

    if sid == "C07":
        s1_raw = _extract_between(
            raw_text,
            "Farmácias de Alto Custo",
            "Como retirar o meu medicamento?",
        )
        s1_clean = _extract_between(
            cleaned,
            "Farmácias de Alto Custo",
            "Como retirar o meu medicamento?",
        )
        s2_raw = _extract_between(
            raw_text,
            "Como retirar o meu medicamento?",
            "Por que é importante manter o meu cadastro ativo?",
        )
        s2_clean = _extract_between(
            cleaned,
            "Como retirar o meu medicamento?",
            "Por que é importante manter o meu cadastro ativo?",
        )
        s3_raw = _extract_between(
            raw_text,
            "Por que é importante manter o meu cadastro ativo?",
            "Como receber meu medicamento em casa?",
        )
        s3_clean = _extract_between(
            cleaned,
            "Por que é importante manter o meu cadastro ativo?",
            "Como receber meu medicamento em casa?",
        )
        s4_raw = _extract_between(raw_text, "Como receber meu medicamento em casa?")
        s4_clean = _extract_between(cleaned, "Como receber meu medicamento em casa?")
        return [
            {
                "section_id": "C07-S01",
                "section_heading": "Painel InfoSaúde Alto Custo: serviços, elegibilidade pública/privada e regionalização",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Conferir regionalização das 3 unidades CEAF-DF e atendimento a receitas do sistema público ou privado desde que cumpram o PCDT.",
            },
            {
                "section_id": "C07-S02",
                "section_heading": "Cadastro no Alto Custo (160 / 0800 / e-mail), checklist documental, isopor para termolábeis e exceções",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Preservar exigência de caixa de isopor/bolsa térmica para termolábeis e dispensa de agendamento para dor crônica/transplante.",
            },
            {
                "section_id": "C07-S03",
                "section_heading": "Renovação semestral de cadastro CEAF (180 dias), consulta de estoque InfoSaúde e códigos MS vs SES-DF",
                "raw_excerpt": s3_raw,
                "text": s3_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Importante: explica a diferença entre código com prefixo 'MS' (compra Ministério da Saúde) e código numérico (compra SES-DF) no painel de estoque.",
            },
            {
                "section_id": "C07-S04",
                "section_heading": "Entrega domiciliar de medicamentos de Alto Custo e regra de dois agendamentos para controlados",
                "raw_excerpt": s4_raw,
                "text": s4_clean,
                "escopo": "medicamento_regra",
                "instituicao": "SES-DF",
                "canal_servico": "ceaf",
                "recommended_decision": "corrected",
                "audit_alert": "PENDÊNCIA AUDITORIA (C07-S01/S04): Entrega domiciliar ((61) 3029-8080) exige cadastro ativo, Declaração Autorizadora para representante, dois agendamentos para controlados e exclui aplicação hospitalar (conferir com C04-S03).",
            },
        ]

    if sid == "C08":
        s1_raw = _extract_between(
            raw_text,
            "Componente Especializado da Assistência Farmacêutica",
            "Como acessar os medicamentos",
        )
        s1_clean = _extract_between(
            cleaned,
            "Componente Especializado da Assistência Farmacêutica",
            "Como acessar os medicamentos",
        )
        s2_raw = _extract_between(
            raw_text, "Como acessar os medicamentos", "Saiba mais sobre como obter medicamentos"
        )
        s2_clean = _extract_between(
            cleaned, "Como acessar os medicamentos", "Saiba mais sobre como obter medicamentos"
        )
        return [
            {
                "section_id": "C08-S01",
                "section_heading": "Estrutura nacional do CEAF, Grupos 1A, 1B e 2 e vinculação aos PCDTs na RENAME",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Cobre lacuna de C08 apontada na auditoria.",
            },
            {
                "section_id": "C08-S02",
                "section_heading": "As 4 etapas obrigatórias para acesso aos medicamentos do CEAF (Prescrição, Solicitação, Avaliação e Dispensação)",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Preservar regra da 4ª etapa: solicitação eletrônica sem assinatura qualificada exige apresentação do LME e receita em papel na primeira dispensação.",
            },
        ]

    if sid == "C09":
        s1_raw = _extract_between(
            raw_text,
            "Por que, em alguns lugares",
            "Onde devo fazer a solicitação ou renovação",
        )
        s1_clean = _extract_between(
            cleaned,
            "Por que, em alguns lugares",
            "Onde devo fazer a solicitação ou renovação",
        )
        s2_raw = _extract_between(
            raw_text,
            "Onde devo fazer a solicitação ou renovação",
            "O que é Laudo para Solicitação, Avaliação e Autorização de Medicamentos (LME)?",
        )
        s2_clean = _extract_between(
            cleaned,
            "Onde devo fazer a solicitação ou renovação",
            "O que é Laudo para Solicitação, Avaliação e Autorização de Medicamentos (LME)?",
        )
        s3_raw = _extract_between(
            raw_text,
            "O que é Laudo para Solicitação, Avaliação e Autorização de Medicamentos (LME)?",
            "O que é CNS (Cartão Nacional de Saúde)?",
        )
        s3_clean = _extract_between(
            cleaned,
            "O que é Laudo para Solicitação, Avaliação e Autorização de Medicamentos (LME)?",
            "O que é CNS (Cartão Nacional de Saúde)?",
        )
        s4_raw = _extract_between(raw_text, "O que é CNS (Cartão Nacional de Saúde)?")
        s4_clean = _extract_between(cleaned, "O que é CNS (Cartão Nacional de Saúde)?")
        return [
            {
                "section_id": "C09-S01",
                "section_heading": "FAQ CEAF (MS): Conceito, aceitação de documentos da rede privada, PCDT e especialidade médica",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Esclarece que receitas/documentos podem vir da rede privada (conforme PCDT/CIB) e que qualquer médico pode prescrever salvo exigência expressa de especialista no PCDT.",
            },
            {
                "section_id": "C09-S02",
                "section_heading": "FAQ CEAF (MS): Retirada por representante, Declaração Autorizadora e pacientes incapazes (Campo 13 LME)",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Separado de C10 para manter proveniência limpa em C09.",
            },
            {
                "section_id": "C09-S03",
                "section_heading": "FAQ CEAF (MS): Campos do LME exclusivos do médico, assinatura eletrônica qualificada e validade de 90 dias",
                "raw_excerpt": s3_raw,
                "text": s3_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Sustenta as regras de preenchimento e validade de 90 dias do LME sem depender do PDF corrompido C10.",
            },
            {
                "section_id": "C09-S04",
                "section_heading": "FAQ CEAF (MS): CNS, CNES, legitimados para solicitação, renovação semestral e medicamentos controlados",
                "raw_excerpt": s4_raw,
                "text": s4_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Inclui C09-Q10 (renovação trimestral/semestral e controlados da Portaria 344/1998 no CEAF).",
            },
        ]

    if sid == "C10":
        return [
            {
                "section_id": "C10-S01",
                "section_heading": "Formulário PDF do LME em branco (Extração textual linear desordenada)",
                "raw_excerpt": raw_text,
                "text": cleaned,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "vigente": True,
                "review_status": "rejected",
                "recommended_decision": "rejected",
                "audit_alert": "EXCLUÍDO NA AUDITORIA (C10): Formulário PDF em branco cuja extração linear embaralha números de campos ('1º mês 6º mês º mês5'). Deve permanecer REJECTED para não poluir embeddings; conteúdo normativo é coberto por C09-S03 e C16-S01/S02.",
            }
        ]

    if sid == "C11":
        return [
            {
                "section_id": "C11-S01",
                "section_heading": "Fluxo de inclusão de medicamentos no CEAF: Conitec, pactuação CIT, PCDT e código SIGTAP",
                "raw_excerpt": raw_text,
                "text": cleaned,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Cobre a lacuna C11 (da incorporação pela Conitec à disponibilização estadual).",
            }
        ]

    if sid == "C12":
        return [
            {
                "section_id": "C12-S01",
                "section_heading": "Regulamentação e responsabilidades de financiamento e dispensação nos Grupos 1A, 1B, 2 e 3 do CEAF",
                "raw_excerpt": raw_text,
                "text": cleaned,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Cobre a lacuna C12 (divisão de responsabilidades União/Estado/Município nos Grupos 1A, 1B, 2 e 3).",
            }
        ]

    if sid == "C13":
        s_clean = _extract_between(
            cleaned,
            "Componente Básico da Assistência Farmacêutica",
            "Acesse as Ações Covid-19",
        )
        return [
            {
                "section_id": "C13-S01",
                "section_heading": "Componente Básico da Assistência Farmacêutica (CBAF): financiamento tripartite e aquisições centralizadas (insulinas, Saúde da Mulher e hidradenite)",
                "raw_excerpt": raw_text,
                "text": s_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-DAF",
                "canal_servico": "cbaf",
                "recommended_decision": "approved",
                "audit_alert": "Cobre a lacuna C13; rodapé de links genéricos removido para economizar tokens.",
            }
        ]

    if sid == "C14":
        s_clean = _extract_between(
            cleaned,
            "Componente Estratégico da Assistência Farmacêutica",
            "Mais Informações",
        )
        return [
            {
                "section_id": "C14-S01",
                "section_heading": "Componente Estratégico da Assistência Farmacêutica (CESAF): acesso equitativo a endemias, tuberculose, hanseníase, IST/HIV, vacinas e tabagismo",
                "raw_excerpt": raw_text,
                "text": s_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-DAF",
                "canal_servico": "cesaf",
                "recommended_decision": "approved",
                "audit_alert": "Proveniência C14 isolada no canal cesaf.",
            }
        ]

    if sid == "C15":
        return [
            {
                "section_id": "C15-S01",
                "section_heading": "FAQ Ministério da Saúde: Como obter medicamentos da atenção básica e estratégicos na farmácia básica",
                "raw_excerpt": raw_text,
                "text": cleaned,
                "escopo": "medicamento_regra",
                "instituicao": "MS-DAF",
                "canal_servico": "cbaf",
                "recommended_decision": "corrected",
                "audit_alert": "Atenção na revisão: o texto original do FAQ (2023) menciona links legados ('antigo.saude.gov.br' e 'Rename-2020-final.pdf'); validar nota orientando uso da RENAME 2024 vigente.",
            }
        ]

    if sid == "C16":
        s1_raw = _extract_between(raw_text, "ADVERTÊNCIA", "ANEXO I")
        s1_clean = clean_legislation_text(_extract_between(cleaned, "Ministério da Saúde", "ANEXO I"))
        s2_raw = _extract_between(raw_text, "ANEXO I", "AVALIAÇÃO TÉCNICA")
        s2_clean = _extract_between(cleaned, "ANEXO I", "AVALIAÇÃO TÉCNICA")
        return [
            {
                "section_id": "C16-S01",
                "section_heading": "Portaria GM/MS nº 13/2020 (Arts. 85 a 93): abandono de tratamento em 6 meses, modelo do LME, limite de APACs e validade de 90 dias",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "chunk_strategy": "legislation",
                "recommended_decision": "corrected",
                "audit_alert": "RE-CHUNKING JURÍDICO APLICADO: Nota intrusiva da Consultoria Jurídica e pontilhados removidos; chunks agora quebram apenas por Artigo completo (Art. 85, Art. 87-89, Art. 90, Art. 91-93). Aguardando sua aprovação final.",
            },
            {
                "section_id": "C16-S02",
                "section_heading": "Portaria GM/MS nº 13/2020 (Anexo I — Campos 1 a 23): instruções oficiais de preenchimento do LME e atestado de incapacidade",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-CEAF",
                "canal_servico": "ceaf",
                "recommended_decision": "approved",
                "audit_alert": "Substitui com texto normativo íntegro o formulário PDF corrompido C10. Seções internas de 'Avaliação Técnica/Autorização' do gestor foram podadas para economizar tokens.",
            },
        ]

    if sid == "C17":
        s1_raw = _extract_between(raw_text, "ADVERTÊNCIA", "Seção I")
        s1_clean = clean_legislation_text(
            _extract_between(cleaned, "Ministério da Saúde", "CAPÍTULO II\nDO PROGRAMA FARMÁCIA POPULAR")
        )
        s2_raw = _extract_between(raw_text, "Art. 23.", "Art. 27.")
        s2_clean = _extract_between(cleaned, "Art. 23.", "Art. 27.")
        s3_raw = _extract_between(raw_text, "Art. 29.", "Seção VII")
        s3_clean = _extract_between(cleaned, "Art. 29.", "Seção VII")
        return [
            {
                "section_id": "C17-S01",
                "section_heading": "Portaria GM/MS nº 12.091/2026 (Cap. I, Arts. 1º e 2º): diretrizes gerais do Programa Farmácia Popular do Brasil",
                "raw_excerpt": s1_raw,
                "text": s1_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-PFPB",
                "canal_servico": "farmacia_popular",
                "chunk_strategy": "legislation",
                "recommended_decision": "approved",
                "audit_alert": "RE-CHUNKING JURÍDICO APLICADO: Cabeçalho órfão do Capítulo II podado e chunks separados por Artigo completo (Ementa+Arts. 1º-4º, Cap. I Art. 1º+Parágrafo Único, Art. 2º+§§ 1º-3º). Aguardando sua aprovação final.",
            },
            {
                "section_id": "C17-S02",
                "section_heading": "Portaria GM/MS nº 12.091/2026 (Arts. 23 a 26): documentos obrigatórios do beneficiário (CPF, foto, receita/laudo), validação eletrônica e retirada por representante",
                "raw_excerpt": s2_raw,
                "text": s2_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-PFPB",
                "canal_servico": "farmacia_popular",
                "recommended_decision": "approved",
                "audit_alert": "Artigos exclusivos de credenciamento/multa a CNPJ de drogaria e Anexo II de centavos de reembolso por UF (~55 mil chars) foram filtrados para não poluir os embeddings do catálogo.",
            },
            {
                "section_id": "C17-S03",
                "section_heading": "Portaria GM/MS nº 12.091/2026 (Arts. 29 e 30): prazo de validade das receitas/laudos no PFPB (180 dias; 365 dias para contraceptivos) e limites de aquisição",
                "raw_excerpt": s3_raw,
                "text": s3_clean,
                "escopo": "medicamento_regra",
                "instituicao": "MS-PFPB",
                "canal_servico": "farmacia_popular",
                "recommended_decision": "approved",
                "audit_alert": "Fundamenta o prazo legal de 180 dias (e exceção de 365 dias para contraceptivos) especificamente no canal farmacia_popular.",
            },
        ]

    # Fallback genérico para qualquer fonte adicional futura (ex.: F02, F09)
    return [
        {
            "section_id": f"{sid}-S01",
            "section_heading": src_meta.get("title", sid),
            "raw_excerpt": raw_text[:2500],
            "text": cleaned,
            "escopo": "medicamento_regra",
            "instituicao": "SES-DF" if src_meta.get("territory") == "DF" else "MS-DAF",
            "canal_servico": "geral",
            "recommended_decision": "approved",
            "audit_alert": "Fonte nova aguardando revisão humana.",
        }
    ]


_SUBITEM_START_RE = re.compile(
    r"^(?:[IVXLCDM]+\s*-|[a-z]\)|§|\d+º|\d+\.\s|Endereço:|Telefone|Horário de funcionamento|Atendimento:|Local:|CEP:|Observação:)",
    re.IGNORECASE,
)


def _must_bind_with_next(prev_line: str, next_line: str) -> bool:
    """Retorna True se cortar entre `prev_line` e `next_line` deixaria título, pergunta ou lista órfã."""
    prev = prev_line.strip()
    nxt = next_line.strip()
    if not prev or not nxt:
        return False
    if prev.endswith((":", "?", "|", ";", ",")):
        return True
    if _SUBITEM_START_RE.match(nxt) and not prev.endswith("."):
        return True
    # Cabeçalhos curtos ou nomes de polos/unidades sem ponto final
    if len(prev) <= 85 and not prev.endswith((".", "!")):
        return True
    return False


def _group_atomic_blocks(paragraphs: list[str], soft_cap: int = 1350) -> list[str]:
    """Agrupa linhas em blocos coesos (pergunta+resposta, título+conteúdo, chamada ':'+lista)."""
    if not paragraphs:
        return []
    blocks: list[list[str]] = [[paragraphs[0]]]
    for line in paragraphs[1:]:
        cur = blocks[-1]
        cur_len = sum(len(x) for x in cur) + max(0, len(cur) - 1)
        prev = cur[-1]
        bind_hard = (
            prev.endswith((":", "?", "|"))
            or (len(prev) <= 85 and not prev.endswith((".", "!", ";")))
            or _SUBITEM_START_RE.match(line.strip()) is not None
        )
        bind_soft = _must_bind_with_next(prev, line)
        if bind_hard or (bind_soft and cur_len + 1 + len(line) <= soft_cap):
            cur.append(line)
        else:
            blocks.append([line])
    return ["\n".join(b) for b in blocks]


def split_into_child_bodies(text: str, max_chars: int = 950) -> list[str]:
    """Divide uma Seção Pai em Child Chunks coesos, sem separar títulos, perguntas ou chamadas ':' de seus itens."""
    if len(text) <= max_chars:
        return [text]
    paragraphs = [p.strip() for p in text.splitlines() if p.strip()]
    atomic_blocks = _group_atomic_blocks(paragraphs)
    if len(atomic_blocks) == 1:
        return atomic_blocks

    children: list[str] = []
    current: list[str] = []
    current_len = 0
    for block in atomic_blocks:
        add_len = len(block) + (1 if current else 0)
        if current and current_len + add_len > max_chars:
            children.append("\n".join(current))
            current = [block]
            current_len = len(block)
        else:
            current.append(block)
            current_len += add_len
    if current:
        children.append("\n".join(current))
    return children


def format_contextual_header(parent: ParentSectionModel) -> str:
    snapshot_date = parent.collected_at_utc[:10] if parent.collected_at_utc else "2026-11-06"
    return (
        f"[Projeto: RemedIA | Fonte: {parent.source_id} | Instituição: {parent.instituicao} | "
        f"Canal: {parent.canal_servico} | Território: {parent.territory} | "
        f"Seção: {parent.section_heading} | Snapshot: {snapshot_date}]"
    )


def build_silver_layer(
    manifest_path: Path = MANIFEST_PATH,
    data_dir: Path = ROOT / "data",
    silver_dir: Path = SILVER_DIR,
) -> dict[str, Any]:
    """Constrói `parent_sections.jsonl`, `child_chunks.jsonl` e relatório de economia de tokens."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    silver_dir.mkdir(parents=True, exist_ok=True)
    decisions_path = silver_dir / "decisoes-revisao.json"
    existing_decisions: dict[str, dict[str, Any]] = {}
    if decisions_path.exists():
        loaded = json.loads(decisions_path.read_text(encoding="utf-8"))
        existing_decisions = loaded.get("decisions", {})

    raw_chunks_path = data_dir / manifest.get("chunks_path", "raw/complementares/chunks.jsonl")
    raw_chunks_count = 0
    raw_total_chars = 0
    if raw_chunks_path.exists():
        raw_rows = [
            json.loads(line)
            for line in raw_chunks_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        raw_chunks_count = len(raw_rows)
        raw_total_chars = sum(len(r.get("text", "")) for r in raw_rows)

    parents: list[ParentSectionModel] = []
    children: list[ChildChunkModel] = []

    for src in manifest.get("sources", []):
        txt_path = data_dir / src["text_path"]
        raw_text = txt_path.read_text(encoding="utf-8", errors="replace")
        if not raw_total_chars:
            raw_total_chars += len(raw_text)
        specs = build_curated_sections_for_source(src, raw_text)
        for spec in specs:
            sec_id = spec["section_id"]
            text_val = spec["text"].strip()
            prev = existing_decisions.get(sec_id)
            # Se o revisor humano editou o texto no painel e a fonte original não sofreu deriva,
            # preserva o texto editado e a decisão assinada pelo humano.
            review_status: ReviewStatusType = spec.get("review_status", "pending")
            reviewer: str | None = None
            reviewed_at: str | None = None
            rationale: str | None = None

            if prev and prev.get("source_text_sha256") == src["text_sha256"]:
                if prev.get("edited_text") and str(prev["edited_text"]).strip():
                    text_val = str(prev["edited_text"]).strip()
                sec_sha_candidate = sha256_text(text_val)
                if prev.get("section_sha256") == sec_sha_candidate and prev.get("decision") in {
                    "approved",
                    "corrected",
                    "suspended",
                    "rejected",
                }:
                    review_status = prev["decision"]
                    reviewer = prev.get("reviewer")
                    reviewed_at = prev.get("reviewed_at_utc")
                    rationale = prev.get("rationale")

            sec_sha = sha256_text(text_val)
            parent = ParentSectionModel(
                section_id=sec_id,
                source_id=src["source_id"],
                title=src["title"],
                section_heading=spec["section_heading"],
                raw_excerpt=spec["raw_excerpt"].strip() or raw_text[:600].strip(),
                text=text_val,
                escopo=spec["escopo"],
                instituicao=spec["instituicao"],
                canal_servico=spec["canal_servico"],
                territory="DF" if src.get("territory") == "DF" else "Brasil",
                vigente=bool(spec.get("vigente", True)),
                review_status=review_status,
                recommended_decision=spec.get("recommended_decision", "approved"),
                audit_alert=spec.get("audit_alert", ""),
                reviewer=reviewer,
                reviewed_at_utc=reviewed_at,
                rationale=rationale,
                source_url=src["url"],
                source_sha256=src["sha256"],
                source_text_sha256=src["text_sha256"],
                section_sha256=sec_sha,
                collected_at_utc=src.get("collected_at_utc", ""),
                version=src.get("version", ""),
            )
            parents.append(parent)

            # Não gera Child Chunks para seções rejeitadas (C10) ou suspensas (C06-Q06)
            if parent.review_status in {"rejected", "suspended"}:
                continue

            header = format_contextual_header(parent)
            if spec.get("chunk_strategy") == "legislation":
                bodies = split_legislation_into_child_bodies(parent.text, max_chars=1250)
            else:
                bodies = split_into_child_bodies(parent.text, max_chars=950)
            for idx, body in enumerate(bodies):
                full_text = f"{header}\n{body}"
                c_id = f"{parent.section_id}-C{idx + 1:02d}"
                children.append(
                    ChildChunkModel(
                        chunk_id=c_id,
                        parent_section_id=parent.section_id,
                        source_id=parent.source_id,
                        child_index=idx,
                        contextual_header=header,
                        text=full_text,
                        clean_body=body,
                        char_len=len(full_text),
                        escopo=parent.escopo,
                        instituicao=parent.instituicao,
                        canal_servico=parent.canal_servico,
                        territory=parent.territory,
                        vigente=parent.vigente,
                        review_status=parent.review_status,
                        source_url=parent.source_url,
                        source_sha256=parent.source_sha256,
                        parent_section_sha256=parent.section_sha256,
                        chunk_sha256=sha256_text(full_text),
                    )
                )

    parents_path = silver_dir / "parent_sections.jsonl"
    children_path = silver_dir / "child_chunks.jsonl"
    parents_path.write_text(
        "".join(p.model_dump_json() + "\n" for p in parents),
        encoding="utf-8",
    )
    children_path.write_text(
        "".join(c.model_dump_json() + "\n" for c in children),
        encoding="utf-8",
    )

    cleaned_body_chars = sum(len(c.clean_body) for c in children)
    cleaned_with_header_chars = sum(c.char_len for c in children)
    saved_chars = max(0, raw_total_chars - cleaned_body_chars)
    saved_pct = round((saved_chars / raw_total_chars) * 100, 2) if raw_total_chars else 0.0

    report = {
        "project": "RemedIA",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "bronze_raw_chunks": raw_chunks_count,
        "bronze_raw_chars": raw_total_chars,
        "bronze_estimated_tokens": round(raw_total_chars / 4),
        "silver_parent_sections": len(parents),
        "silver_active_child_chunks": len(children),
        "silver_clean_body_chars": cleaned_body_chars,
        "silver_with_contextual_header_chars": cleaned_with_header_chars,
        "silver_estimated_tokens": round(cleaned_with_header_chars / 4),
        "chars_removed": saved_chars,
        "token_reduction_pct_body": saved_pct,
        "token_reduction_pct_with_headers": round(
            max(0, (raw_total_chars - cleaned_with_header_chars) / raw_total_chars) * 100, 2
        )
        if raw_total_chars
        else 0.0,
        "cleaning_rules_applied": [
            "Remoção de menu lateral Liferay ('ONCOLOGIA / Farmácias Vivas...') em C02, C03 e C04",
            "Filtragem de tabelas financeiras de reembolso B2B (Anexo II) e artigos de punição a CNPJ em C17 (~55 mil chars removidos)",
            "Correção de mojibake ('n\\ufffdo' -> 'não') e remoção de seção burocrática interna de autorizador SIA/SUS em C16",
            "Exclusão automática do formulário PDF em branco com extração desordenada (C10-S01) e suspensão preventiva de C06-Q06",
        ],
    }
    (silver_dir / "token_cleaning_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--silver-dir", type=Path, default=SILVER_DIR)
    args = parser.parse_args()
    summary = build_silver_layer(args.manifest, args.data_dir, args.silver_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
