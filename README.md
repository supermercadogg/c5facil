# C5Facil

Ferramenta web para cadastrar no Consinco o que hoje está no Varejo Fácil, com uma tela mais simples
que a do Consinco e aprovação do operador item a item. Regras e convenções em [CLAUDE.md](CLAUDE.md);
dúvidas em aberto em [docs/pendencias.md](docs/pendencias.md).

## Subir

```bash
cp .env.example .env   # preencha os endereços e credenciais
docker compose up -d --build
```

Abra http://localhost:8000 e entre com seu usuário do Consinco. Antes da primeira importação, confira em
**Configurações** a divisão, o comprador e a forma de abastecimento das famílias novas. Os valores iniciais
(divisão 1, comprador 1, forma L, marca 1) são os que funcionaram no teste do Postman.

## Testes

```bash
docker compose run --rm --no-deps app python -m pytest
```

## Módulos

- **Importação › Varejo Fácil** — cole os códigos do VF (um por linha, pode vir da planilha do relatório), ou marque os
  produtos na Lista de importação e gere um lote com eles.
  O C5Facil separa o que já está no Consinco e monta uma proposta para cada item restante. Você revisa, ajusta,
  aprova ou rejeita; só a versão aprovada é gravada. Se o fornecedor ainda não está no Consinco, a mesma tela
  propõe o cadastro dele, que você aprova antes do produto.
- **Importação › Preços** — a Sincronização de preços compara todos os produtos que já estão no Consinco; a
  Sincronização manual, só os códigos colados. As duas listam os preços diferentes, para você marcar quais atualizar.
  A gravação usa a API de Precificação do Consinco, item a item (parâmetro `precos_gravacao`; ver pendências).
- **Configurações** — parâmetros de negócio e equivalências (de-para).
- **Histórico de gravações** — tudo o que foi enviado ao Consinco, por quem, e o que ele respondeu.
