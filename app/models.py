"""Tabelas locais. Guardam fluxo de trabalho e configuração; nunca são fonte de cadastro.

As tabelas catalogo_* são uma cópia do Consinco só para a tela de listagem, e as nfe_* um índice dos XMLs das notas de
entrada só para a proposta mostrar os dados do fornecedor: nenhuma decisão de gravação lê delas."""

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def agora() -> datetime:
    return datetime.now(timezone.utc)


def no_fuso_local(quando: datetime) -> datetime:
    """A data gravada (em UTC) no fuso do servidor, que é o do host (/etc/localtime no docker-compose.yml). O banco
    devolve as datas em UTC; o SQLite dos testes, sem fuso."""
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    return quando.astimezone()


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
    """Um pedido do operador: uma lista de produtos a importar, ou uma comparação de preços. A Lista de importação é
    um lote permanente (tipo "lista"), um por fonte, que guarda o que migrar e o que já foi (docs/lista-importacao.md)."""

    __tablename__ = "lote"

    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(30))  # importacao | precos | lista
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
    # Família do produto no Consinco, quando se sabe (gravado ou achado pelo código de transição). Só para mostrar:
    # a gravação lê a família no Consinco.
    id_familia: Mapped[int | None] = mapped_column(Integer)
    mensagem: Mapped[str] = mapped_column(Text, default="")
    atualizado_por: Mapped[str | None] = mapped_column(String(100))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora, onupdate=agora)
    # Campos propostos e ainda não aprovados, no formato de `aprovada["campos"]`; a tela mostra no lugar dos da origem.
    # Era da planilha de revisão (desativada em 15/12/2026); fica para as sugestões da Análise cadastral. Nunca vai ao
    # Consinco.
    rascunho: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    lido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # última leitura da origem
    adicionado_por: Mapped[str | None] = mapped_column(String(100))
    adicionado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    lote: Mapped[Lote] = relationship(back_populates="propostas")


class Sincronizacao(Base):
    """Uma leitura completa de famílias e produtos do Consinco para a listagem."""

    __tablename__ = "sincronizacao"

    id: Mapped[int] = mapped_column(primary_key=True)
    iniciado_por: Mapped[str] = mapped_column(String(100))
    iniciado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    situacao: Mapped[str] = mapped_column(String(20), default="andamento")  # andamento | pronto | erro
    etapa: Mapped[str] = mapped_column(String(200), default="")
    mensagem: Mapped[str] = mapped_column(Text, default="")
    familias: Mapped[int] = mapped_column(Integer, default=0)
    produtos: Mapped[int] = mapped_column(Integer, default=0)


class CatalogoFamilia(Base):
    """Cópia de uma família do Consinco, gravada na última sincronização que terminou. Só para a listagem."""

    __tablename__ = "catalogo_familia"

    id_familia: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    nome: Mapped[str] = mapped_column(String(200), default="")
    ncm: Mapped[str] = mapped_column(String(20), default="")
    cest: Mapped[str] = mapped_column(String(20), default="")
    cst_pis_entrada: Mapped[str] = mapped_column(String(5), default="")
    cst_cofins_entrada: Mapped[str] = mapped_column(String(5), default="")
    cst_pis_saida: Mapped[str] = mapped_column(String(5), default="")
    cst_cofins_saida: Mapped[str] = mapped_column(String(5), default="")
    natureza_receita: Mapped[str] = mapped_column(String(20), default="")
    tributacoes: Mapped[list | None] = mapped_column(JSON, default=list)
    marca: Mapped[str | None] = mapped_column(String(120), default="")
    embalagens: Mapped[list | None] = mapped_column(JSON(none_as_null=True))  # [{embalagem, qtd, ativa}]
    fornecedores: Mapped[list | None] = mapped_column(JSON(none_as_null=True))  # [{id, nome, documento, principal}]


class CatalogoProduto(Base):
    """Cópia de um produto do Consinco, gravada na última sincronização que terminou. Só para a listagem."""

    __tablename__ = "catalogo_produto"

    id_produto: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    id_familia: Mapped[int | None] = mapped_column(Integer, index=True)
    descricao_completa: Mapped[str] = mapped_column(String(200), default="")
    descricao_reduzida: Mapped[str] = mapped_column(String(100), default="")
    preco: Mapped[float | None] = mapped_column(Float)
    codigos: Mapped[list | None] = mapped_column(JSON(none_as_null=True))  # [{codigo, tipo, embalagem, venda}]


class LeituraNfe(Base):
    """Uma leitura da pasta de XMLs das NF-e de entrada (só os arquivos novos ou alterados)."""

    __tablename__ = "leitura_nfe"

    id: Mapped[int] = mapped_column(primary_key=True)
    iniciado_por: Mapped[str] = mapped_column(String(100))
    iniciado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    situacao: Mapped[str] = mapped_column(String(20), default="andamento")  # andamento | pronto | erro
    etapa: Mapped[str] = mapped_column(String(200), default="")
    mensagem: Mapped[str] = mapped_column(Text, default="")


class NfeArquivo(Base):
    """Um arquivo da pasta de XMLs. O XML fica na pasta, intacto; aqui ficam só o índice e o que se achou nele.
    Índice de uma fonte externa (somente leitura), só para mostrar na proposta: nenhuma gravação decide por ele."""

    __tablename__ = "nfe_arquivo"

    id: Mapped[int] = mapped_column(primary_key=True)
    caminho: Mapped[str] = mapped_column(String(500), unique=True)  # relativo à pasta
    tamanho: Mapped[int] = mapped_column(Integer)
    modificado: Mapped[float] = mapped_column(Float)  # data de modificação do arquivo (para ler só o que mudou)
    # nota | resumo (só o resumo da SEFAZ, sem itens) | repetida (outra cópia da mesma nota) | ignorado | invalido
    situacao: Mapped[str] = mapped_column(String(20))
    mensagem: Mapped[str] = mapped_column(Text, default="")
    chave: Mapped[str | None] = mapped_column(String(44), index=True)
    numero: Mapped[str] = mapped_column(String(20), default="")
    serie: Mapped[str] = mapped_column(String(10), default="")
    data_emissao: Mapped[str] = mapped_column(String(10), default="")  # AAAA-MM-DD
    emitente_documento: Mapped[str] = mapped_column(String(20), default="")
    emitente_nome: Mapped[str] = mapped_column(String(200), default="")
    lido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)


class NfeItem(Base):
    """Um item (det) de uma NF-e da pasta, com os campos que a proposta mostra."""

    __tablename__ = "nfe_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    arquivo_id: Mapped[int] = mapped_column(ForeignKey("nfe_arquivo.id"), index=True)
    chave: Mapped[str] = mapped_column(String(44), index=True)
    n_item: Mapped[int] = mapped_column(Integer)
    codigo: Mapped[str] = mapped_column(String(60), default="")  # cProd
    descricao: Mapped[str] = mapped_column(String(200), default="")  # xProd
    ean: Mapped[str] = mapped_column(String(14), default="")  # cEAN (embalagem comercial, a de compra)
    unidade: Mapped[str] = mapped_column(String(10), default="")  # uCom
    quantidade: Mapped[float | None] = mapped_column(Float)  # qCom
    ean_tributado: Mapped[str] = mapped_column(String(14), default="")  # cEANTrib (embalagem tributável)
    unidade_tributada: Mapped[str] = mapped_column(String(10), default="")  # uTrib
    quantidade_tributada: Mapped[float | None] = mapped_column(Float)  # qTrib
    ncm: Mapped[str] = mapped_column(String(10), default="")
    cest: Mapped[str] = mapped_column(String(10), default="")


# Situações de uma proposta
PENDENTE = "pendente"  # aguardando o operador
JA_CADASTRADO = "ja_cadastrado"  # o Consinco já tem o item (achado pelo código de transição)
NAO_ENCONTRADO = "nao_encontrado"  # a fonte não tem o item
REPETIDO = "repetido"  # antes de 10/12/2026: o código levou a um produto que já está na lista (hoje ele sai dela)
# Não está no Consinco pelo código de transição, mas um EAN dele já é de outro produto de lá (cadastrado sem o I).
# O operador resolve na tela do Consinco; o C5Facil confere de novo e o item volta a pendente ou fica migrado.
INCONSISTENTE = "inconsistente"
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
    INCONSISTENTE: "Inconsistente",
    GRAVANDO: "Gravando…",
    GRAVADO: "Gravado",
    FALHA: "Recusado pelo Consinco",
    VERIFICAR: "Conferir antes de tentar de novo",
    REJEITADO: "Rejeitado",
    SEM_DIVERGENCIA: "Preço igual",
}


# --- Análise cadastral (docs/analise-cadastral.md) ---
# Só críticas e recomendações: nada daqui é gravado no Consinco. A equipe corrige na tela de lá.

class AnaliseRodada(Base):
    """Uma rodada da análise do catálogo (a cópia da Listagem), pelo botão ou depois de cada sincronização."""

    __tablename__ = "analise_rodada"

    id: Mapped[int] = mapped_column(primary_key=True)
    iniciado_por: Mapped[str] = mapped_column(String(100))
    iniciado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    situacao: Mapped[str] = mapped_column(String(20), default="andamento")  # andamento | pronto | erro
    mensagem: Mapped[str] = mapped_column(Text, default="")
    novos: Mapped[int] = mapped_column(Integer, default=0)
    abertos: Mapped[int] = mapped_column(Integer, default=0)
    corrigidos: Mapped[int] = mapped_column(Integer, default=0)


class AnaliseAchado(Base):
    """Uma crítica a uma família ou a um produto. A chave junta o alvo, a regra e o valor criticado: enquanto o dado
    for o mesmo, a crítica é a mesma (rejeitada não volta); se o dado mudar, é outra."""

    __tablename__ = "analise_achado"

    id: Mapped[int] = mapped_column(primary_key=True)
    chave: Mapped[str] = mapped_column(String(64), unique=True)
    alvo: Mapped[str] = mapped_column(String(20))  # familia | produto
    alvo_id: Mapped[int] = mapped_column(Integer, index=True)
    regra: Mapped[str] = mapped_column(String(40), index=True)
    gravidade: Mapped[str] = mapped_column(String(10))  # critica | aviso
    texto: Mapped[str] = mapped_column(Text)
    sugestao: Mapped[str] = mapped_column(Text, default="")
    valor: Mapped[str] = mapped_column(Text, default="")  # o dado criticado
    evidencias: Mapped[dict | None] = mapped_column(JSON)
    origem: Mapped[str] = mapped_column(String(40), default="regra")  # regra | ia:<modelo> (fases seguintes)
    situacao: Mapped[str] = mapped_column(String(20), default="aberta", index=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)
    visto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)  # última rodada que achou
    decidido_por: Mapped[str | None] = mapped_column(String(100))
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo: Mapped[str] = mapped_column(Text, default="")


# Situações de um achado
ACHADO_ABERTO = "aberta"
ACHADO_ACEITO = "aceita"  # a corrigir na tela do Consinco
ACHADO_REJEITADO = "rejeitada"  # não volta enquanto o dado for o mesmo
ACHADO_CORRIGIDO = "corrigida"  # a crítica sumiu numa rodada (o dado mudou no Consinco)
ROTULOS_ACHADO = {ACHADO_ABERTO: "Aberta", ACHADO_ACEITO: "Aceita (corrigir no Consinco)",
                  ACHADO_REJEITADO: "Rejeitada", ACHADO_CORRIGIDO: "Corrigida"}
