---
name: consinco-varejofacil
description: Conhecimento prático das APIs REST do ERP Consinco (TOTVS) e do Varejo Fácil, aprendido na migração de cadastros de um supermercado com o C5Facil. Rotas, formatos de requisição e resposta, comportamentos que não estão na documentação, limites e armadilhas. Use ao escrever código ou montar requisições (Postman, curl, scripts) para CadastrosEstruturaisAPI, SMProdutosAPI, PrecificacaoAPI ou TributacaoAPI do Consinco ou para a API do Varejo Fácil, ao cruzar produtos do Varejo Fácil com o Consinco, ao ler XMLs de NF-e de entrada para conferir cadastro, ou ao interpretar erros dessas APIs.
---

# APIs do Consinco e do Varejo Fácil

Este pacote reúne o que foi aprendido, testado no Postman e usado em produção ao migrar o cadastro de produtos de
um supermercado do **Varejo Fácil** (VF, sistema de origem) para o **Consinco** (ERP da TOTVS, sistema de destino).
A documentação oficial das duas APIs é incompleta e, em alguns pontos, errada. Aqui está o comportamento real.

Conhecimento válido até 19/12/2026, nas versões 26.01.37 e 26.07.020 das APIs do Consinco.

## Grau de certeza

Cada fato nos arquivos de referência vem marcado:

- **Confirmado**: testado de verdade, com a data do teste quando houver. Vale mais que a documentação.
- **Confirmado pelo uso**: funciona em produção, mas não há teste isolado guardado.
- **Só na documentação**: está na especificação oficial, mas ninguém testou.
- **Não testado**: hipótese ou dúvida aberta. Teste antes de depender disso.

Quando a documentação e o comportamento real divergem, o arquivo diz os dois. Confie no comportamento real.

## Onde está cada assunto

| Arquivo | Leia quando precisar de |
|---|---|
| [references/consinco-geral.md](references/consinco-geral.md) | Autenticação, hosts das APIs, paginação, `Expand`, formatos de erro, limites de requisição (429), escrita segura |
| [references/consinco-cadastros.md](references/consinco-cadastros.md) | Família, produto, embalagem, divisão, códigos (EAN, interno, fornecedor, transição), fornecedor, NCM, marca, categoria |
| [references/consinco-precos-tributacao.md](references/consinco-precos-tributacao.md) | Preço base x preço de venda, PrecificacaoAPI, CST de PIS/COFINS, natureza da receita, IPI, TributacaoAPI e agendamentos |
| [references/varejofacil.md](references/varejofacil.md) | API do Varejo Fácil: login, consultas com `q=`, produtos, códigos auxiliares, fornecedores, notas de compra, impostos |
| [references/nfe-xml.md](references/nfe-xml.md) | XML da NF-e de entrada: onde ficam os campos e como achar o item de um produto |

Leia só o arquivo do assunto. Os exemplos usam `{host_consinco}` e `{host_vf}` no lugar dos endereços reais.

## Visão geral

- **Consinco** tem várias APIs separadas no mesmo host, cada uma com o seu caminho (`/CadastrosEstruturaisAPI`,
  `/SMProdutosAPI`, `/PrecificacaoAPI`, `/TributacaoAPI`) e um token comum, obtido na API de autenticação.
- **Família x produto:** no Consinco, os dados fiscais (NCM, CST, IPI, natureza da receita) e a marca são da
  **família**. O produto pertence a uma família e herda o nome dela na descrição completa.
- **Código de transição:** o produto do Consinco guarda o id do produto no VF como código do tipo `I`. É a chave
  entre os dois sistemas. Procure por ele antes de criar qualquer produto.
- **Varejo Fácil** é fonte: lê-se tudo por GET. A família do VF só agrupa produtos parecidos e não corresponde à
  família do Consinco.
- **Preço:** gravar pela API cria o preço base. Ele só vira preço de venda depois da geração e validação de preço
  no Consinco (rotina diária ou tela).

## Regras para qualquer automação nessas APIs

1. **Nunca repita uma escrita às cegas.** Depois de erro, timeout ou resposta perdida, consulte o Consinco (pelo
   código `I`, pelo id de importação ou pelo GET da rota) para saber se a escrita aconteceu. Leituras podem ser
   repetidas; escritas, não.
2. **Respeite o limite de gravações.** A documentação fala em 500 escritas por minuto por usuário e rota, mas a
   PrecificacaoAPI recusou (429) a partir da 101ª em 18/12/2026. Mantenha uma margem (ex.: 90 por minuto).
3. **Não use DELETE** nem apague nada automaticamente. Correções de cadastro são decisão de uma pessoa.
4. **Trate o Varejo Fácil e os XMLs como somente leitura.**
5. **Registre cada escrita** (usuário, payload, resposta). Várias recusas do Consinco só são entendidas depois,
   comparando payload e resposta.
6. **Confira depois de gravar.** Alguns campos enviados são ignorados sem erro (ex.: a descrição completa do
   produto, que o Consinco monta sozinho). Um GET logo depois mostra o que ficou.
7. **Alguns ajustes só a tela do Consinco faz** (ex.: ativar produto num segmento, mudar o IPI conforme NCM depois de
   criada a família, trocar o status de uma lista de venda). Não insista pela API: avise a pessoa.

## Quando a resposta não estiver aqui

- Diga que o comportamento não foi testado e proponha um teste mínimo: um GET antes, a escrita numa única família
  ou produto de teste, e um GET depois.
- Nunca teste escrita num cadastro real em uso.
