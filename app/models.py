"""Tabelas locais. Guardam fluxo de trabalho e configuração; nunca são fonte de cadastro."""

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def agora() -> datetime:
    return datetime.now(timezone.utc)


class Auditoria(Base):
    """Uma linha por tentativa de escrita no Consinco, com o que foi enviado e o que voltou."""

    __tablename__ = "auditoria"

    id: Mapped[int] = mapped_column(primary_key=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)
    usuario: Mapped[str] = mapped_column(String(100))
    sistema: Mapped[str] = mapped_column(String(30))
    metodo: Mapped[str] = mapped_column(String(10))
    rota: Mapped[str] = mapped_column(String(300))
    referencia: Mapped[str | None] = mapped_column(String(100), index=True)
    payload: Mapped[dict | list | None] = mapped_column(JSON(none_as_null=True))
    status_http: Mapped[int | None] = mapped_column(Integer)
    resposta: Mapped[dict | list | str | None] = mapped_column(JSON(none_as_null=True))
    erro: Mapped[str | None] = mapped_column(Text)
    # Método de cadastro do produto que fez esta escrita (smprodutos | estruturais); vazio nas outras escritas.
    metodo_cadastro: Mapped[str | None] = mapped_column(String(30))


class Parametro(Base):
    __tablename__ = "parametro"

    chave: Mapped[str] = mapped_column(String(80), primary_key=True)
    valor: Mapped[str] = mapped_column(Text, default="")
    descricao: Mapped[str] = mapped_column(Text, default="")
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora, onupdate=agora)


class Equivalencia(Base):
    """De-para entre um valor da fonte e o valor correspondente no Consinco (ex.: unidade VF 'UN' -> embalagem 'UN')."""

    __tablename__ = "equivalencia"
    __table_args__ = (UniqueConstraint("tipo", "fonte", "valor_fonte"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(40))
    fonte: Mapped[str] = mapped_column(String(30))
    valor_fonte: Mapped[str] = mapped_column(String(100))
    valor_consinco: Mapped[str] = mapped_column(String(100))
    descricao: Mapped[str] = mapped_column(Text, default="")


class Lote(Base):
    """Um pedido do operador: uma lista de produtos a importar, ou uma comparação de preços."""

    __tablename__ = "lote"

    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(30))  # importacao | precos
    fonte: Mapped[str] = mapped_column(String(30))
    criado_por: Mapped[str] = mapped_column(String(100))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)
    situacao: Mapped[str] = mapped_column(String(20), default="preparando")  # preparando | pronto | erro
    mensagem: Mapped[str] = mapped_column(Text, default="")
    total: Mapped[int] = mapped_column(Integer, default=0)
    processados: Mapped[int] = mapped_column(Integer, default=0)

    propostas: Mapped[list["Proposta"]] = relationship(back_populates="lote", order_by="Proposta.id")


class Proposta(Base):
    """Um item de um lote. O que vai ao Consinco é sempre `aprovada`, preenchida pelo operador."""

    __tablename__ = "proposta"
    __table_args__ = (UniqueConstraint("lote_id", "chave_fonte"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    lote_id: Mapped[int] = mapped_column(ForeignKey("lote.id"), index=True)
    chave_fonte: Mapped[str] = mapped_column(String(60))
    resumo: Mapped[str] = mapped_column(String(300), default="")
    situacao: Mapped[str] = mapped_column(String(20), default="pendente", index=True)
    dados_fonte: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    comparacao: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    aprovada: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    id_consinco: Mapped[int | None] = mapped_column(Integer)
    mensagem: Mapped[str] = mapped_column(Text, default="")
    atualizado_por: Mapped[str | None] = mapped_column(String(100))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora, onupdate=agora)

    lote: Mapped[Lote] = relationship(back_populates="propostas")


# Situações de uma proposta
PENDENTE = "pendente"  # aguardando o operador
JA_CADASTRADO = "ja_cadastrado"  # o Consinco já tem o item (achado pelo código de transição)
NAO_ENCONTRADO = "nao_encontrado"  # a fonte não tem o item
REPETIDO = "repetido"  # o código levou a um produto que já está na mesma lista
GRAVANDO = "gravando"  # escrita enviada, sem resposta ainda
GRAVADO = "gravado"
FALHA = "falha"  # o Consinco recusou; dá para corrigir e aprovar de novo
VERIFICAR = "verificar"  # não sabemos se gravou (queda, timeout); consulta obrigatória antes de nova tentativa
REJEITADO = "rejeitado"
SEM_DIVERGENCIA = "sem_divergencia"

# Métodos de cadastro do produto (parâmetro cadastro_produto_api e coluna auditoria.metodo_cadastro)
SMPRODUTOS = "smprodutos"
ESTRUTURAIS = "estruturais"
METODOS_CADASTRO = {SMPRODUTOS: "SMProdutosAPI", ESTRUTURAIS: "CadastrosEstruturaisAPI"}

ROTULOS = {
    PENDENTE: "Aguardando revisão",
    JA_CADASTRADO: "Já está no Consinco",
    NAO_ENCONTRADO: "Não encontrado na origem",
    REPETIDO: "Repetido na lista",
    GRAVANDO: "Gravando…",
    GRAVADO: "Gravado",
    FALHA: "Recusado pelo Consinco",
    VERIFICAR: "Conferir antes de tentar de novo",
    REJEITADO: "Rejeitado",
    SEM_DIVERGENCIA: "Preço igual",
}
