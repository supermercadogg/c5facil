"""Fornecedor das famílias novas. O Consinco só cria fornecedor junto com a pessoa (POST /api/v1/Fornecedor) e recusa
se a pessoa já existir; pela API não há como transformar uma pessoa existente em fornecedor. Nesse caso quem decide
é o operador (cadastrar pela tela do Consinco ou excluir a pessoa lá). O C5Facil nunca exclui nada."""

import asyncio
import re
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.conectores.consinco import SessaoConsinco
from app.conectores.erros import ErroConector
from app.importacao.servico import ErroValidacao, documento_valido
from app.parametros import equivalente

CAMPOS = ["documento", "razao_social", "fantasia", "inscricao_estadual", "contribuinte_icms", "produtor_rural",
          "tipo", "cidade", "uf", "bairro", "tipo_logradouro", "logradouro", "numero", "complemento", "cep", "email"]

# Tamanhos máximos do cadastro de pessoa do Consinco.
LIMITES = {"razao_social": 100, "fantasia": 30, "inscricao_estadual": 20, "cidade": 30, "bairro": 30,
           "tipo_logradouro": 25, "logradouro": 60, "numero": 10, "complemento": 60, "cep": 12, "email": 50}

_travas: dict[str, asyncio.Lock] = {}


@dataclass
class Situacao:
    estado: str  # "fornecedor", "pessoa" (existe, mas não é fornecedor), "nenhum" ou "sem_documento"
    documento: str = ""
    id_consinco: int | None = None
    nome: str = ""


async def situacao(consinco: SessaoConsinco, documento: str) -> Situacao:
    documento = documento_valido(documento)
    if not documento:
        return Situacao("sem_documento")
    fornecedor = await consinco.fornecedor_por_documento(documento)
    if fornecedor:
        return Situacao("fornecedor", documento, fornecedor.get("idFornecedor"),
                        fornecedor.get("fornecedor") or (fornecedor.get("pessoa") or {}).get("nomeRazaoSocial") or "")
    pessoa = await consinco.pessoa_por_documento(documento)
    if pessoa:
        return Situacao("pessoa", documento, pessoa.get("idPessoa"), pessoa.get("nomeRazaoSocial") or "")
    return Situacao("nenhum", documento)


async def montar_campos(s: AsyncSession, dados: dict, documento: str, fonte: str, params: dict) -> dict:
    """Proposta do cadastro a partir da origem. Se o documento informado não é o do fornecedor da origem, começa vazio."""
    if documento_valido(dados.get("documento")) != documento:
        dados = {}
    tipo = await equivalente(s, "tipo_fornecedor", fonte, dados.get("tipo_fornecedor"))

    # O Consinco exige que o logradouro exista no cadastro dele (cidade › bairro › logradouro), separado em tipo e nome.
    logradouro = dados.get("logradouro") or ""
    primeira, _, resto = logradouro.partition(" ")
    tipo_logradouro = await equivalente(s, "tipo_logradouro", fonte, primeira.upper()) if resto else None

    return {
        "documento": documento,
        "razao_social": dados.get("nome") or "",
        "fantasia": (dados.get("fantasia") or "")[:LIMITES["fantasia"]],
        "inscricao_estadual": dados.get("inscricao_estadual") or "",
        "contribuinte_icms": "S" if dados.get("contribuinte_icms", True) else "N",
        "produtor_rural": "S" if dados.get("produtor_rural") else "N",
        "tipo": tipo or params["fornecedor_tipo_padrao"],
        "cidade": dados.get("cidade") or "",
        "uf": dados.get("uf") or "",
        "bairro": dados.get("bairro") or "",
        "tipo_logradouro": tipo_logradouro or "",
        "logradouro": resto.strip() if tipo_logradouro else logradouro,
        "numero": dados.get("numero") or "",
        "complemento": dados.get("complemento") or "",
        "cep": dados.get("cep") or "",
        "email": dados.get("email") or "",
    }


def montar_payload(campos: dict, params: dict) -> dict:
    """Corpo do POST /api/v1/Fornecedor. Função pura: o que sai daqui é o que vai."""
    erros: dict[str, str] = {}
    texto = lambda k: (campos.get(k) or "").strip()  # noqa: E731

    documento = documento_valido(texto("documento"))
    if not documento:
        erros["documento"] = "Informe o CNPJ (14 números) ou CPF (11 números)."
    for chave, rotulo in (("razao_social", "a razão social"), ("cidade", "a cidade"), ("uf", "a UF"),
                          ("bairro", "o bairro"), ("logradouro", "o logradouro")):
        if not texto(chave):
            erros[chave] = f"Informe {rotulo}."
    if texto("uf") and len(texto("uf")) != 2:
        erros["uf"] = "A UF tem 2 letras."
    for chave, limite in LIMITES.items():
        if len(texto(chave)) > limite:
            erros.setdefault(chave, f"No Consinco este campo aceita até {limite} caracteres.")
    if not texto("tipo"):
        erros["tipo"] = "Informe o tipo de fornecedor."
    if erros:
        raise ErroValidacao(erros)

    sim_nao = lambda k: "S" if campos.get(k) == "S" else "N"  # noqa: E731
    pessoa = {
        "nomeRazaoSocial": texto("razao_social").upper(),
        "fantasia": texto("fantasia").upper(),
        "tipoPessoa": "J" if len(documento) == 14 else "F",
        "status": "A",
        "nomeCidade": texto("cidade").upper(),
        "ufCidade": texto("uf").upper(),
        "paisCidade": params.get("fornecedor_pais") or "BRASIL",
        "nomeBairro": texto("bairro").upper(),
        "tipoLogradouro": texto("tipo_logradouro").upper(),
        "nomeLogradouro": texto("logradouro").upper(),
        "numeroLogradouro": texto("numero").upper(),
        "complementoLogradouro": texto("complemento").upper(),
        "cep": re.sub(r"\D", "", texto("cep")),
        # O Consinco guarda o CPF/CNPJ sem os dois dígitos verificadores, e os dígitos à parte.
        "numeroCPFCNPJ": documento[:-2],
        "digitoCPFCNPJ": int(documento[-2:]),
        "inscricaoEstadualRG": texto("inscricao_estadual").upper(),
        "email": texto("email"),
        "contribuinteICMS": sim_nao("contribuinte_icms"),
        "produtorRural": sim_nao("produtor_rural"),
        "microEmpresa": params.get("fornecedor_micro_empresa") or "N",
    }
    return {
        "tipo": texto("tipo").upper(),
        "microEmpresa": params.get("fornecedor_micro_empresa") or "N",
        "condicaoFrete": params.get("fornecedor_condicao_frete") or "C",
        "status": "A",
        "pessoa": {k: v for k, v in pessoa.items() if v not in ("", None)},
    }


async def cadastrar(consinco: SessaoConsinco, campos: dict, params: dict) -> dict:
    """Grava o fornecedor aprovado. Ordem: validar → consultar o Consinco → uma única escrita.
    Sempre consulta antes, então um envio sem resposta nunca é repetido às cegas."""
    payload = montar_payload(campos, params)
    documento = documento_valido(campos["documento"])
    async with _travas.setdefault(documento, asyncio.Lock()):  # dois cliques não criam duas vezes
        atual = await situacao(consinco, documento)
        if atual.estado == "fornecedor":
            return {"idFornecedor": atual.id_consinco, "ja_existia": True}
        if atual.estado == "pessoa":
            raise ErroConector(mensagem_pessoa(atual))
        return await consinco.criar_fornecedor(payload, referencia=f"fornecedor:{documento}")


def mensagem_pessoa(atual: Situacao) -> str:
    return (
        f"Já existe no Consinco a pessoa {atual.nome} (código {atual.id_consinco}) com o CPF/CNPJ {atual.documento}, "
        "mas ela não é fornecedor. Pela API não dá para transformar uma pessoa em fornecedor. Escolha uma saída: "
        "cadastre o fornecedor pela tela do Consinco a partir dessa pessoa, ou exclua a pessoa no Consinco para o "
        "C5Facil criar o fornecedor com os dados da origem. Depois atualize esta página."
    )
