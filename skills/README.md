# Pacotes de conhecimento: APIs do Consinco e do Varejo Fácil

O que aprendemos no C5Facil sobre as duas APIs, em Markdown, no formato Agent Skills, para usar em outras IAs e em
outros projetos. Cada sistema tem a sua pasta, e uma pode ser usada sem a outra. Não há senha, token, chave, host
real, CNPJ nem nome de pessoa: os endereços aparecem como `{host_consinco}` e `{host_vf}`.

| Pasta | Arquivo | Conteúdo |
|---|---|---|
| `consinco/` | `SKILL.md` | Entrada: visão geral, regras para automação e índice |
| | `references/geral.md` | Autenticação, paginação, erros, limites e escrita segura |
| | `references/cadastros.md` | Família, produto, códigos, fornecedor, NCM e marca |
| | `references/precos-tributacao.md` | Preços, CST, natureza da receita, IPI e TributacaoAPI |
| `varejofacil/` | `SKILL.md` | Entrada: visão geral, regras para automação e índice |
| | `references/api.md` | API do Varejo Fácil |
| | `references/nfe-xml.md` | XML da NF-e de entrada e como achar o produto nele |

## Como usar

- **Claude Code em outro projeto:** copie ou ligue cada pasta em `~/.claude/skills/<nome>` (vale para todos os
  projetos) ou em `.claude/skills/<nome>` dentro do projeto. O Claude carrega sozinho quando o assunto aparece.
- **Claude no navegador ou no aplicativo (claude.ai):** compacte cada pasta num `.zip`, com a pasta dentro, e envie
  na parte de Skills das configurações.
- **Outras IAs (ChatGPT, Gemini e outras):** envie os arquivos `.md` da pasta como conhecimento do projeto, do GPT
  ou do Gem. Comece pelo `SKILL.md`. Outras ferramentas que seguem o formato Agent Skills aceitam a pasta como está.

## Como manter

A fonte continua sendo o C5Facil: `docs/pendencias.md`, `docs/testes-postman/` e o código dos conectores.
Quando um comportamento novo for confirmado, atualize também o arquivo de referência do assunto, com a marca de
certeza e a data do teste. Ao copiar uma pasta para outro lugar, a cópia não se atualiza sozinha.
