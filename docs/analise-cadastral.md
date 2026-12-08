# Análise cadastral

Desenho do módulo que critica o cadastro de produtos e famílias e recomenda correções, combinado com a equipe em
07 e 08/12/2026. **Ainda não implementado.** As decisões ainda em aberto estão no fim.

## O que o módulo faz

Aponta problemas no cadastro (descrição fora do padrão, família sem marca, NCM incoerente, produtos que deviam estar na
mesma família) e sugere a correção. Roda em dois lugares:

- **Na importação**, em tempo real: a proposta mostra as críticas e as sugestões ao lado de cada campo.
- **No que já está cadastrado**: sobre a cópia da listagem (`catalogo_*`), que é o cache do que está no Consinco. Os
  XMLs das notas de entrada (`nfe_*`) mostram como cada fornecedor descreve o produto.

## Decisões

- **Só críticas e recomendações.** Nem a IA nem as regras mudam nada sozinhas, e o módulo não ganha nenhuma rota de
  escrita no Consinco.
  - Na importação, a sugestão vem com um botão "usar sugestão". O operador aplica e aprova como hoje.
  - No que já está cadastrado, a equipe corrige na tela do Consinco.
- **Mover produto entre famílias só pela tela do Consinco.** A troca exige ajustes que a API não faz (embalagens,
  tributações). O módulo gera a lista do que mover, e a equipe faz na tela.
- **A família passa a ser sugerida pela análise**: uma família existente ou uma nova, com o nome proposto.
- **A IA é um complemento liga/desliga, nunca uma dependência.**
  - Sem IA contratada, sem internet ou com o parâmetro desligado, as críticas por regra continuam funcionando.
  - Uma falha da IA nunca trava a importação: a proposta abre sem as sugestões dela e com um aviso.
- **Só Claude por enquanto.** O ChatGPT vem depois; nenhuma outra IA agora. A integração fica atrás de uma interface
  pequena (tarefa + dados → resposta validada), para a segunda IA entrar sem mexer no resto.
- **A memória fica no banco do C5Facil**, nunca na IA (ver [Memória](#memória-tabelas)).
- **As regras da casa são aprendidas do que já existe**, sem tabela de mapeamento de palavras digitada à mão
  ("CERVEJA" → "CERV").
- **O que já foi analisado não é analisado de novo** enquanto os dados não mudarem (ver
  [Não reprocessar](#não-reprocessar)).

## Padrão de descrição

**Tipo + Marca + Gramatura + Complemento**, que é o padrão do Consinco:

- **família** = Tipo + Marca + Gramatura;
- **complemento** (até 15 caracteres) = a variação: sabor, cor, versão.

O Consinco monta a descrição completa como família + complemento. Exemplo:

| Família | Complemento | Descrição completa |
|---|---|---|
| REFRESCO MARATA 25G | CAJU | REFRESCO MARATA 25G CAJU |
| SUCO NATURAL ONE 900ML | FRESH UVA | SUCO NATURAL ONE 900ML FRESH UVA |

O que foge do padrão é criticado. Isso inclui:
- gramatura no complemento;
- família sem gramatura;
- marca fora do lugar;
- tipo que a casa não usa.

## Marca

O Varejo Fácil não tem marca, então ela vem na descrição. A equipe cria as marcas na tela do Consinco e associa à família.

- **Família sem marca**: família com a marca 1 SEM MARCA ou vazia.
- **Marca incorreta**: a marca da família não aparece na descrição, nem por um apelido conhecido.
- **Apelidos e abreviações** são aprendidos, porque o limite de caracteres obriga a abreviar.
  - Exemplos: SAO BRAZ como "S.BRAS" ou "S.B."; HAVA = HAVAIANAS; 3C = 3 CORACOES.
  - A prova vem das famílias que já têm marca: a família 126 "SAND HAVA KIDS..." tem a marca HAVAIANAS.
  - Cada apelido fica no banco com o número de vezes em que apareceu e a situação: sugerido, confirmado ou rejeitado.
  - A equipe confirma ou rejeita numa tela.
- **Linha ou sub-marca** indica a marca. Exemplos: MARATINHO é da MARATA (família 151); KAPO é da DEL VALLE (215);
  LOLLO é da NESTLE (53). Onde a linha entra no padrão ainda está em aberto.

## Regras da casa aprendidas

O vocabulário da casa é contado a partir das descrições já separadas em partes (ver [Críticas](#críticas)). Ele inclui:
- os tipos (REFRESCO, SUCO, SAND);
- as abreviações (SAND = SANDALIA);
- o jeito de escrever a gramatura (25G, 900ML, 1L);
- os apelidos de marca.

A contagem é feita no C5Facil, sem chamar o Claude, e é refeita depois de cada sincronização da listagem.

- **A maioria vira regra; a minoria vira crítica.** Aprender com o que existe também aprende os erros. Se CERV aparece
  40 vezes e CERVEJA 3, as 3 são criticadas, e não o contrário. Exemplos do catálogo:
  - "FLESH TANGERINA" ao lado de "FRESH" na família 50;
  - "PROTEÍNA" com acento na família 149, quando a casa escreve sem acento;
  - OETKER (família 140) e DR.OETKER (240, 391, 392);
  - HAVA e HAVAIANA (304).
- **Decisões da equipe ensinam.** Uma crítica rejeitada não volta, e os casos decididos entram como exemplos nas
  próximas chamadas ao Claude.

## Críticas

### Por regra (funcionam sem IA)

- **Limites de tamanho**: família 35, complemento 15, descrição completa 50, reduzida 24.
- **Família sem marca** e **marca incorreta** (com os apelidos confirmados).
- **Fora do padrão**: gramatura no complemento, família sem gramatura, tipo ou grafia fora do vocabulário da casa.
- **NCM** inexistente ou inativo (já existe na importação), ou diferente do NCM dos XMLs dos fornecedores.
- **CST × natureza da receita** (já existe na importação).
- **Candidatos à mesma família**: produtos em famílias diferentes com os mesmos dados fiscais (NCM, CEST, CSTs,
  natureza, tributação) e o mesmo Tipo + Marca + Gramatura. No Consinco os dados fiscais ficam na família, então
  produtos com dados fiscais diferentes nunca são sugeridos juntos.

### Pelo Claude

- **Separar a descrição** em tipo, marca, linha, gramatura e variação, e sugerir a descrição no padrão. O C5Facil confere
  os limites de caracteres, porque a IA conta mal. A descrição separada fica guardada e alimenta as críticas por regra.
- **Sugerir a família** na importação: uma existente ou uma nova, com o nome.
- **Sugerir famílias para unir** no que já está cadastrado. Isso sai como lista para a equipe mover na tela.
- **Erros de digitação** e diferenças entre produtos da mesma família.
- **Marca e apelidos**: achar a marca na descrição, inclusive abreviada.
- **NCM coerente** com a descrição e com o `xProd` dos fornecedores.

### Fases seguintes

- **Fiscal**:
  - **CEST × NCM**: pela tabela oficial.
  - **Tributação por UF**: a sincronização teria que ler `Tributacao/uf` e `RegimeTributacao/uf`.
  - **IBS/CBS e cClassTrib**: a tabela é o Informe Técnico 2025.002, v1.71 de 10/2026. A API do Consinco 26.01.37
    não tem esses campos, e o C5Facil ainda não lê o grupo de IBS/CBS dos XMLs.
- **Fornecedor**:
  - **Razão social, situação, CEP e CNAE**: pelos dados abertos da Receita (base mensal, consultável sem internet) ou
    pela BrasilAPI.
  - **Indústria ou revenda**: pelo CFOP das notas (5101/6101 é produção própria; 5102/6102 é revenda). O C5Facil
    ainda não lê o CFOP dos XMLs.
- **EAN**: não há fonte gratuita e completa.
  - A Consulta GTIN da SEFAZ é oficial, mas exige o certificado A1 da empresa.
  - O GS1 Brasil Verified exige contrato, e o Cosmos é pago.
  - A busca na web pelo Claude serve só como pista, com a fonte citada, e nunca como base de decisão fiscal.
- **Custo e segmentos**: não estão na cópia da listagem. Para usar no agrupamento, a sincronização teria que ler.

## Não reprocessar

Para não gastar tokens à toa, o C5Facil guarda uma **impressão digital** (hash) dos dados que cada análise leu. Na
rodada seguinte, calcula de novo e só chama o Claude se ela mudou.

- **Entram na impressão:**
  - as descrições completa e reduzida;
  - a família (número e nome) e a marca;
  - o NCM, o CEST, os CSTs e a natureza;
  - as embalagens;
  - na análise da família, também os produtos dela.
- **Não entram o preço e o custo.** Mudam com frequência e fariam tudo ser analisado de novo.
- **As marcas ficam em tabela própria**, ligadas ao número do produto ou da família. A cópia da listagem é trocada
  inteira a cada sincronização, e as marcas sobrevivem a isso.

| O que aconteceu | Chama o Claude? |
|---|---|
| Nada mudou desde a última análise | Não |
| A equipe mudou a descrição, a família ou o NCM na tela do Consinco | Sim, só para aquele produto e a família dele |
| Produto novo no catálogo | Sim, só para ele |
| Produto importado pelo C5Facil | Não: foi analisado na proposta. Ao chegar ao catálogo com os dados aprovados, herda a análise (ligação pelo código `I`) |
| Proposta de importação aberta de novo | Não |
| Preço ou custo mudou | Não |
| Novo apelido de marca ou palavra aprendida | Não: as regras rodam de novo sobre as descrições já separadas |
| Crítica nova de IA, instrução melhorada ou troca de modelo | Só se a equipe mandar, com o custo estimado antes |

Há duas marcas diferentes:

1. **Analisado** (automático): o Claude já leu esta versão do dado.
2. **Revisado** (pela equipe): as críticas foram decididas.
   - **Crítica rejeitada**: não volta enquanto o dado criticado for o mesmo. Se a descrição mudar, ela vale de novo.
   - **Crítica corrigida na tela do Consinco**: fecha sozinha na próxima sincronização, quando o dado novo chega e a
     crítica não aparece mais.

A listagem passa a filtrar por "não analisado", "com críticas abertas" e "sem críticas".

O botão "Reanalisar" conta os tokens antes de enviar (a contagem da API é gratuita) e mostra o custo estimado. A
equipe escolhe o alcance: tudo, uma família, só o que tem críticas abertas ou só o que foi analisado por uma versão
anterior.

## Integração com o Claude

- **Biblioteca**: SDK oficial `anthropic` para Python.
- **Chave**: `ANTHROPIC_API_KEY` no `.env`, nunca no banco nem na tela de configurações. Sem chave, só as regras.
- **Parâmetros**: liga/desliga e modelo (padrão `claude-opus-5-5`). Trocar por um modelo mais barato é decisão da
  equipe.
- **Saída estruturada**: a resposta sempre vem no formato pedido. O C5Facil valida mesmo assim, inclusive os limites.
- **Cache de prompt**: a parte fixa é igual em toda chamada e sai mais barata. Ela inclui as instruções, o resumo do
  vocabulário da casa e os exemplos de decisões.
- **Lote**: a revisão do catálogo vai no modo lote, que custa metade. O resultado sai em até 24 horas.
- **Busca na web**: opcional, só em críticas que pedirem, com a fonte citada no achado.
- **Cada chamada leva só o necessário**: os dados do item e os vizinhos (mesmo NCM ou descrição parecida), achados no
  Postgres sem IA. Não há conversa longa com a IA.

**Custo de referência (12/2026)**, por milhão de tokens de entrada / saída:

| Modelo | Entrada | Saída |
|---|---|---|
| Opus 5.5 | US$ 4 | US$ 20 |
| Sonnet 5.5 | US$ 2 | US$ 10 |
| Haiku 5.5 | US$ 0,10 | US$ 0,50 |

O catálogo inteiro tem uns 20 mil tokens. A primeira revisão completa custa poucos dólares. Depois disso, cada
sincronização manda só o que mudou, o que custa centavos.

## Memória (tabelas)

Os nomes são provisórios.

- **`analise_achado`**: uma crítica. Guarda:
  - o alvo (produto, família ou proposta) e o tipo de crítica;
  - a gravidade, o texto e a sugestão;
  - as evidências e o valor criticado;
  - a origem: regra, ou IA com o modelo;
  - a situação: aberta, aceita (a corrigir na tela), rejeitada ou corrigida;
  - quem decidiu, quando e o motivo.
- **`analise_resultado`**: o que o Claude devolveu para um alvo (a descrição separada em partes, as sugestões), com a
  impressão digital, a versão da análise e o modelo.
- **`analise_vocabulario`**: os termos da casa (tipos, abreviações, formatos de gramatura), com as ocorrências e a
  situação.
- **`analise_marca_apelido`**: a marca do Consinco, o apelido, as ocorrências e a situação.
- **`analise_chamada`**: cada chamada ao Claude. Guarda o que foi enviado, o modelo, os tokens (entrada, saída e
  cache), o custo estimado, a resposta, quem pediu e quando.

## Em aberto

- **Linha ou sub-marca**: onde entra no padrão? Exemplos: MARATINHO, KAPO, LOLLO e "CAPPUCCINO 3C" na família 149.
  Sugestão: Tipo + Marca + Linha + Gramatura, com a linha opcional.
- **Descrição reduzida (24)**: segue a mesma ordem, abreviada?
- **Custo e preço**: podem ir para o Claude, que roda na nuvem?
- **Produtos sem gramatura**: sandálias, utensílios. Exemplo: cada família SAND HAVA... é uma cor, sem medida. A
  numeração (39/40) conta como gramatura? A cor vai no complemento?
- **EAN**: vale usar o certificado A1 na Consulta GTIN da SEFAZ?

## Números do catálogo (08/12/2026)

- 322 famílias e 540 produtos.
- 129 famílias com 1 SEM MARCA. Em 07/12 eram 192, mais 7 sem marca: a equipe está associando as marcas.
- 47 famílias com 3 ou mais produtos.
