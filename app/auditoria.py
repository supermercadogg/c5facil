"""Auditoria de escritas. Usa uma sessão própria e grava na hora, para o registro existir mesmo que o resto falhe."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Auditoria


class AuditorBanco:
    def __init__(self, fabrica: async_sessionmaker[AsyncSession], sistema: str = "consinco"):
        self._fabrica = fabrica
        self._sistema = sistema

    async def iniciar(self, *, usuario, metodo, rota, payload, referencia, metodo_cadastro=None) -> int:
        async with self._fabrica() as s:
            registro = Auditoria(
                usuario=usuario, sistema=self._sistema, metodo=metodo, rota=rota, payload=payload, referencia=referencia,
                metodo_cadastro=metodo_cadastro,
            )
            s.add(registro)
            await s.commit()
            return registro.id

    async def concluir(self, registro_id, *, status_http, resposta, erro) -> None:
        async with self._fabrica() as s:
            registro = await s.get(Auditoria, registro_id)
            registro.status_http = status_http
            registro.resposta = resposta
            registro.erro = erro
            await s.commit()
