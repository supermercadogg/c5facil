---
name: varejofacil
description: Conhecimento prático da API REST do Varejo Fácil (sistema de PDV e retaguarda para supermercados), aprendido ao ler o cadastro de um supermercado para migrá-lo, com o C5Facil. Autenticação, linguagem de consulta (q=, FIQL), paginação, produtos, códigos auxiliares, fornecedores, notas fiscais de compra, impostos federais e preços, com formatos reais e armadilhas; inclui como achar um produto no XML da NF-e de entrada. Use ao escrever código ou montar requisições (Postman, curl, scripts) para a API do Varejo Fácil, ao extrair dados de produtos dele, ou ao cruzar um produto com os XMLs das notas de entrada.
---

# API do Varejo Fácil

Este pacote reúne o que foi aprendido, testado no Postman e usado em produção ao ler o cadastro de um supermercado
no **Varejo Fácil** (VF) para migrá-lo para outro ERP. A documentação oficial (Swagger) é incompleta e, em alguns
pontos, diferente do que a API devolve. Aqui está o comportamento real.

Conhecimento válido até 19/12/2026.

## Grau de certeza

Cada fato nos arquivos de referência vem marcado:

- **Confirmado**: testado de verdade, com a data do teste quando houver. Vale mais que a documentação.
- **Confirmado pelo uso**: funciona em produção, mas não há teste isolado guardado.
- **Só na documentação**: está no Swagger, mas ninguém testou.
- **Não testado**: hipótese ou dúvida aberta. Teste antes de depender disso.

Quando a documentação e o comportamento real divergem, o arquivo diz os dois. Confie no comportamento real.

## Onde está cada assunto

| Arquivo | Leia quando precisar de |
|---|---|
| [references/api.md](references/api.md) | Chave de API e login, consultas com `q=`, paginação, produtos, códigos auxiliares, fornecedores, notas de compra, impostos, preços, família e mercadológico |
| [references/nfe-xml.md](references/nfe-xml.md) | XML da NF-e de entrada (padrão SEFAZ): onde ficam os campos e como achar o item de um produto do VF |

Leia só o arquivo do assunto. Os exemplos usam `{host_vf}` no lugar do endereço real.

## Visão geral

- A família do VF só agrupa produtos parecidos. Não é uma família fiscal e não corresponde à família de outro ERP.
- **Ids e códigos com zeros:** o relatório do VF mostra o id do produto com 14 dígitos (`00000000029554`), mas a API
  usa `29554`. Os códigos auxiliares (EAN, LITERAL) vêm completados com zeros até 14 dígitos.
- O código de barras não é campo do produto: fica nos **códigos auxiliares**, uma rota à parte.
- O fornecedor do produto e o código dele no fornecedor (`referencia`) ficam numa rota do produto; as notas de compra,
  em outra.

## Regras para qualquer automação nessa API

1. **Trate o VF como somente leitura** quando ele for a fonte de uma migração: só GET, além do login. Barre no
   cliente HTTP qualquer outro método, em vez de confiar em disciplina.
2. **Trate os XMLs das notas como somente leitura**: nunca altere, mova ou apague um arquivo.
3. **Não escolha sozinho** quando um código aponta para mais de um produto: devolva a dúvida para uma pessoa.
4. **Confira o que a resposta traz de verdade.** Há campos do Swagger que não vêm e campos que vêm sem estar no
   Swagger.

## Quando a resposta não estiver aqui

- Diga que o comportamento não foi testado e proponha uma consulta mínima para confirmar.
- O destino da migração (Consinco) está na skill `consinco`, quando ela estiver instalada.
