from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


_engine = None
_fabrica: async_sessionmaker[AsyncSession] | None = None


def iniciar(url: str) -> async_sessionmaker[AsyncSession]:
    global _engine, _fabrica
    _engine = create_async_engine(url, pool_pre_ping=True)
    _fabrica = async_sessionmaker(_engine, expire_on_commit=False)
    return _fabrica


# Colunas criadas depois da tabela: o create_all não altera tabela que já existe.
COLUNAS_NOVAS = [("auditoria", "metodo_cadastro", "VARCHAR(30)"), ("catalogo_familia", "tributacoes", "JSON"),
                 ("catalogo_familia", "marca", "VARCHAR(120)"), ("proposta", "id_familia", "INTEGER"),
                 ("proposta", "rascunho", "JSON"), ("proposta", "lido_em", "TIMESTAMP WITH TIME ZONE"),
                 ("proposta", "adicionado_por", "VARCHAR(100)"),
                 ("proposta", "adicionado_em", "TIMESTAMP WITH TIME ZONE")]


def _colunas_que_faltam(conn) -> list[tuple[str, str, str]]:
    from sqlalchemy import inspect

    inspetor = inspect(conn)
    return [(tabela, coluna, tipo) for tabela, coluna, tipo in COLUNAS_NOVAS
            if coluna not in {c["name"] for c in inspetor.get_columns(tabela)}]


async def criar_tabelas() -> None:
    from sqlalchemy import text

    from app import models  # noqa: F401  (registra as tabelas)

    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for tabela, coluna, tipo in await conn.run_sync(_colunas_que_faltam):
            await conn.execute(text(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}"))


async def encerrar() -> None:
    if _engine is not None:
        await _engine.dispose()


def fabrica() -> async_sessionmaker[AsyncSession]:
    assert _fabrica is not None, "banco não iniciado"
    return _fabrica


async def sessao() -> AsyncIterator[AsyncSession]:
    async with fabrica()() as s:
        yield s
