class ErroConector(Exception):
    """Erro com mensagem pronta para o operador: o que aconteceu e o que fazer."""

    def __init__(self, mensagem: str, *, status_http: int | None = None, resposta=None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status_http = status_http
        self.resposta = resposta


class EscritaBloqueada(ErroConector):
    """Tentativa de escrever numa fonte que é somente leitura."""


class SessaoExpirada(ErroConector):
    pass


class FalhaGeral(ErroConector):
    """Vale para todos os itens, não só para um: a tarefa inteira para (e pode continuar depois)."""


class AcessoNegado(FalhaGeral):
    """A fonte não está configurada ou recusou a chave."""


class LimiteDeConsultas(FalhaGeral):
    """O sistema continuou recusando por excesso de consultas (429) mesmo depois de esperar."""


class LimiteDeEscritas(FalhaGeral):
    """O Consinco recusou a gravação por excesso de requisições (429): ela não foi processada."""


class ResultadoIncerto(ErroConector):
    """A escrita foi enviada mas não houve resposta: pode ter gravado ou não."""
