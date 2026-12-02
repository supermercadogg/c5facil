"""Contrato das fontes. Toda fonte (VF, CSV, XLS, SysPDV, outro Consinco) entrega os mesmos objetos,
e o resto do pipeline não sabe de onde vieram. Fontes são somente leitura."""

from dataclasses import dataclass, field, fields
from typing import Protocol


@dataclass
class ItemFonte:
    chave: str  # código do produto na origem; vira o código de transição (tipo I) no Consinco
    descricao: str
    descricao_reduzida: str = ""
    eans: list[str] = field(default_factory=list)
    outros_codigos: list[str] = field(default_factory=list)
    unidade: str = ""
    unidade_compra: str = ""  # embalagem em que o produto é comprado (ex.: CX)
    qtd_compra: float = 1  # quantas unidades vêm na embalagem de compra
    pesavel: bool = False
    ncm: str = ""
    cest: str = ""
    origem: str = ""  # origem da mercadoria, código da Tabela A do CST ("0" a "8"); vazio se a origem não informa
    fornecedor_cnpj: str = ""
    fornecedor_nome: str = ""
    fornecedor_dados: dict = field(default_factory=dict)  # cadastro do fornecedor na origem (ver DadosFornecedor)
    codigo_fornecedor: str = ""  # código do produto no fornecedor principal (referência); vira o código tipo F
    preco: float | None = None  # preço de venda normal na origem (loja do parâmetro precos_loja_vf)
    # PIS e COFINS: {"PIS": {"id", "descricao", "tabelas": {"Geral": {"cstEntrada", "cstSaida", ...}, ...}}, "COFINS": ...}
    impostos_federais: dict = field(default_factory=dict)
    # Código da natureza da receita de PIS/COFINS (EFD-Contribuições, ex.: "918"); vazio se a origem não tem. A tabela
    # vem do CST de saída (app/importacao/natureza.py).
    natureza_receita: str = ""
    detalhes: dict = field(default_factory=dict)  # campos originais, só para exibir
    # Fornecedores e notas de entrada do produto na origem, para achar os XMLs (app/nfe). {} = não consultados; senão
    # {"fornecedores": [...], "notas": [...]}, mais "erro": "..." se a consulta das notas falhou.
    # fornecedores: a lista de fornecedores do produto, o principal primeiro: {"id", "documento", "nome", "principal",
    #   "referencias": [{"codigo" (código do produto no fornecedor), "unidade", "quantidade"}]}.
    # notas: as mais recentes de cada fornecedor com chave de NF-e, a mais recente primeiro (efetivadas antes):
    #   {"chave", "numero", "serie", "data_emissao", "data_entrada", "situacao", "fornecedor_id", "fornecedor",
    #    "documento", "item": {"sequencial", "descricao", "quantidade", "unidade", "por_unidade"}}.
    entradas: dict = field(default_factory=dict)


def item_de(dados: dict) -> ItemFonte:
    """Reconstrói o item salvo na proposta. Ignora campos que não existem mais (ex.: a família da origem, que as
    propostas antigas guardavam)."""
    nomes = {f.name for f in fields(ItemFonte)}
    return ItemFonte(**{k: v for k, v in dados.items() if k in nomes})


# Chaves de ItemFonte.fornecedor_dados: nome, fantasia, documento (só números), tipo_pessoa (J/F),
# inscricao_estadual, contribuinte_icms (bool), produtor_rural (bool), tipo_fornecedor (valor da origem),
# cidade, uf, bairro, logradouro, numero, complemento, cep, email.


class FonteProdutos(Protocol):
    nome: str
    rotulo: str

    async def ler_item(self, chave: str) -> ItemFonte | None:
        """O produto com o preço de venda (ItemFonte.preco). ItemFonte.chave é a chave como a origem guarda (ex.: sem
        os zeros que o operador digitou); é ela que vira o código de transição."""
        ...

    async def chaves_por_codigo(self, codigo: str) -> list[str]:
        """Chaves dos produtos que têm este código auxiliar (EAN, código de balança...). Vazio se nenhum."""
        ...


class FontePrecos(Protocol):
    nome: str
    rotulo: str

    async def preco(self, chave: str) -> float | None:
        """Preço de venda normal do produto na origem; None se não tem."""
        ...

    async def chave_do_produto(self, codigo: str) -> str | None:
        """A chave do produto na origem, se o código é a chave (ex.: com zeros na frente); None se não é."""
        ...

    async def chaves_por_codigo(self, codigo: str) -> list[str]:
        """O mesmo de FonteProdutos: a sincronização aceita os mesmos códigos que a importação."""
        ...
