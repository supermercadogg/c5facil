from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracao(BaseSettings):
    """Endereços e credenciais (vêm do .env). Decisões de negócio ficam na tabela parametro."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://c5facil:c5facil@localhost:5432/c5facil"
    chave_sessao: str = "desenvolvimento"

    consinco_auth_url: str = ""
    consinco_cadastros_url: str = ""
    consinco_produtos_url: str = ""
    consinco_precificacao_url: str = ""
    consinco_empresa: str = ""

    vf_url: str = "https://SUA-LOJA.varejofacil.com/api"
    vf_api_key: str = ""
    vf_usuario: str = ""
    vf_senha: str = ""
    vf_consultas_simultaneas: int = 4

    # Pasta dos XMLs das NF-e de entrada, como o container a vê (docker-compose.yml monta NFE_XML_DIR aqui).
    nfe_xml_pasta: str = "/dados/nfe-xml"

    timeout_segundos: float = 30.0
    tentativas_leitura: int = 3


@lru_cache
def configuracao() -> Configuracao:
    return Configuracao()
