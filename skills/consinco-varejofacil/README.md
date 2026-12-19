# Pacote de conhecimento: APIs do Consinco e do Varejo Fácil

O que aprendemos no C5Facil sobre as duas APIs, em Markdown, para usar em outras IAs e em outros projetos.
Não tem senha, token, chave, host real, CNPJ nem nome de pessoa: os endereços aparecem como `{host_consinco}` e
`{host_vf}`.

| Arquivo | Conteúdo |
|---|---|
| `SKILL.md` | Entrada: visão geral, regras para automação e índice |
| `references/consinco-geral.md` | Autenticação, paginação, erros, limites e escrita segura no Consinco |
| `references/consinco-cadastros.md` | Família, produto, códigos, fornecedor, NCM e marca |
| `references/consinco-precos-tributacao.md` | Preços, CST, natureza da receita, IPI e TributacaoAPI |
| `references/varejofacil.md` | API do Varejo Fácil |
| `references/nfe-xml.md` | XML da NF-e de entrada |

## Como usar

- **Claude Code em outro projeto:** copie ou ligue a pasta em `~/.claude/skills/consinco-varejofacil` (vale para
  todos os projetos) ou em `.claude/skills/consinco-varejofacil` dentro do projeto. O Claude carrega sozinho quando o
  assunto aparece.
- **Claude no navegador ou no aplicativo (claude.ai):** compacte a pasta num `.zip`, com a pasta
  `consinco-varejofacil` dentro, e envie na parte de Skills das configurações.
- **Outras IAs (ChatGPT, Gemini e outras):** envie os arquivos `.md` como conhecimento do projeto, do GPT ou do Gem.
  Comece pelo `SKILL.md`. Outras ferramentas que seguem o formato Agent Skills aceitam a pasta como está.

## Como manter

A fonte continua sendo o C5Facil: `docs/pendencias.md`, `docs/testes-postman/` e o código dos conectores.
Quando um comportamento novo for confirmado, atualize também o arquivo de referência do assunto, com a marca de
certeza e a data do teste. Ao copiar a pasta para outro lugar, a cópia não se atualiza sozinha.
