# Análise cadastral

Desenho do módulo que critica o cadastro de produtos e famílias e recomenda correções, combinado com a equipe em
07 e 08/12/2026. **Implementado em parte:** as críticas por regra, desde 14/12/2026 (ver
[Primeira entrega](#primeira-entrega-14122026)). O Claude e as fases seguintes ainda não.

## Primeira entrega (14/12/2026)

Só as [críticas por regra](#por-regra-funcionam-sem-ia), sobre o catálogo (a cópia da Listagem) e o índice das notas.
Sem IA, sem custo e sem nenhuma rota de escrita no Consinco.

- **Tela** em Análise cadastral (`/analise`): as críticas com filtro por situação, regra e gravidade, e busca. Para cada
  uma, "Aceitar" (a equipe corrige na tela do Consinco), "Rejeitar" (com o motivo, obrigatório) e "Reabrir".
- **Quando roda:** depois de cada "Sincronizar com o Consinco" da Listagem e no botão "Analisar o catálogo".
- **Na Listagem**, a coluna "Críticas abertas" conta as da família e do produto de cada linha.
- **Regras desta entrega** (`app/analise/regras.py`):
  - limites de tamanho (família 35, complemento 15, completa 50, reduzida 24);
  - acento ou cedilha e espaço sobrando, com a sugestão já corrigida;
  - família sem marca (vazia ou a do parâmetro `marca_padrao`) e marca fora do nome (aceita a marca inteira, as
    palavras juntas, as iniciais e o começo de uma palavra dela: HAVA, 3CORACOES, 3C; ignora títulos como DR);
  - tipo fora do jeito da casa e família sem gramatura, pelo vocabulário aprendido (abaixo);
  - gramatura no complemento (o complemento é a descrição completa sem o nome da família);
  - descrição completa repetida, preço diferente na família;
  - famílias com o mesmo nome e os mesmos dados fiscais (candidatas a uma só);
  - NCM da família diferente do mais comum nas notas de entrada dos produtos dela (pelo EAN);
  - produto sem NCM (desde 14/12/2026): a família sem NCM, com os produtos dela, porque no Consinco o NCM é da
    família. A sugestão é o NCM mais comum nas notas de entrada dos produtos, quando há;
  - fornecedor (desde 14/12/2026; o Consinco acha o produto na nota do fornecedor pelo código F, que vale para a raiz
    do CNPJ de um fornecedor da família, numa embalagem dela):
    - **código do fornecedor inválido**: o código F é de uma raiz de CNPJ que não é de nenhum fornecedor da família,
      ou de uma embalagem que a família não tem. Caso do produto 282: foi movido para a família 544, o código F dele é
      do fornecedor 09738472, que não é da 544, e a tela do Consinco mostra "fornecedor não encontrado";
    - **código do fornecedor ausente**: o produto não tem código F do fornecedor da nota de entrada mais recente dele
      (pelo EAN), com o `cProd` da nota como sugestão; sem nota, não tem código F nenhum e a família tem fornecedor
      principal;
    - **fornecedor principal não é o das notas mais recentes**: a nota de entrada mais recente dos produtos da família
      é de outra empresa (outra filial da mesma raiz de CNPJ conta como a mesma).

    Para isso, a sincronização da Listagem passou a guardar a raiz do CNPJ de cada código F (`fornecedor` em
    `catalogo_produto.codigos`). A cópia de antes não tem esse dado: o código F dela não é criticado até a próxima
    sincronização. O CNPJ do fornecedor da família vem do Consinco sem os zeros da frente; com 12 dígitos ou mais, é
    CNPJ e os zeros voltam.
- **Vocabulário aprendido:** formas do tipo em que uma começa a outra (REFRI, REFRIG, REFRIGERANTE) são a mesma
  palavra se há famílias delas no mesmo capítulo do NCM. A forma de mais famílias vira a da casa, a partir de 3
  famílias (com menos não há maioria: BANANA em 2 famílias não faz de BANANADA um erro). Um tipo "tem gramatura" quando
  pelo menos 3 famílias dele têm e são a maioria (SAND não tem; CERVEJA tem).
- **Memória:** `analise_rodada` (cada rodada) e `analise_achado` (cada crítica). A chave junta o alvo, a regra e o valor
  criticado. Crítica que continua igual mantém a decisão; a que sumiu fica corrigida; a que volta com o mesmo valor
  reabre; se o dado mudar, é outra crítica (a decisão vale para o dado que foi criticado).
- **Primeira rodada no catálogo de 14/12/2026:** 301 críticas em 422 famílias e 689 produtos. A maior parte é família
  sem marca (202); depois, NCM diferente das notas (42) e tipo fora do jeito da casa (18).
- **Ainda não:** o Claude (separar a descrição, sugerir a reduzida e a família), os apelidos de marca confirmados
  pela equipe (DR.OETKER × OETKER), as críticas que dependem da descrição separada (linha antes da marca, reduzida
  fora da ordem), as críticas na proposta de importação e as fases seguintes.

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
- **Quanto mais completo o nome do produto, melhor** (ver [Padrão de descrição](#padrão-de-descrição)).
- **A IA é um complemento liga/desliga, nunca uma dependência.**
  - Sem IA contratada, sem internet ou com o parâmetro desligado, as críticas por regra continuam funcionando.
  - Uma falha da IA nunca trava a importação: a proposta abre sem as sugestões dela e com um aviso.
- **Só Claude por enquanto.** O ChatGPT vem depois; nenhuma outra IA agora. A integração fica atrás de uma interface
  pequena (tarefa + dados → resposta validada), para a segunda IA entrar sem mexer no resto.
- **Custo e preço podem ir para o Claude.**
- **A memória fica no banco do C5Facil**, nunca na IA (ver [Memória](#memória-tabelas)).
- **As regras da casa são aprendidas do que já existe**, sem tabela de mapeamento de palavras digitada à mão
  ("CERVEJA" → "CERV").
- **O que já foi analisado não é analisado de novo** enquanto os dados não mudarem (ver
  [Não reprocessar](#não-reprocessar)).
- **O EAN é conferido na Consulta GTIN da SEFAZ**, com o certificado A1 da empresa (ver [Fases seguintes](#fases-seguintes)).

## Padrão de descrição

**Tipo + Marca + Linha + Gramatura + Complemento**, que é o padrão do Consinco. A linha, quando existe, vem logo
depois da marca.

- **família** = Tipo + Marca + Linha + Gramatura: o que todos os produtos dela têm em comum;
- **complemento** (até 15 caracteres) = o que varia: sabor, versão, tamanho.

O Consinco monta a descrição completa como família + complemento. Exemplo:

| Família | Complemento | Descrição completa |
|---|---|---|
| REFRESCO MARATA 25G | CAJU | REFRESCO MARATA 25G CAJU |
| SUCO DEL VALLE KAPO 200ML | UVA | SUCO DEL VALLE KAPO 200ML UVA |
| SAND HAVA TOP LOGO POP PRETO | 35/36 | SAND HAVA TOP LOGO POP PRETO 35/36 |

**Quanto mais completo o nome, melhor**: mais informação no nome, e não palavras mais longas.
- **A marca vai sempre no nome**, mesmo quando a linha já lembra a marca: "SUCO MARATA MARATINHO 200ML", e não "SUCO
  MARATINHO 200ML". Assim, quem busca por "%MARATA%" acha todos os produtos da marca, inclusive os da linha
  MARATINHO, mesmo que a família ainda não esteja associada à marca no campo `Marca`.
- **O tipo diz o que o produto é**: "BARRA CEREAL BANANA SUPINO 24G", e não "BARRA BANANA SUPINO 24G".

O que foge do padrão é criticado. Exemplos do catálogo:
- **Linha antes da marca**: a família 149 "BARRA PROTEÍNA CAPPUCCINO 3C 50G" ficaria "BARRA PROT 3CORACOES CAPPUCCINO
  50G".
- **Linha sem a marca**: a família 151 "SUCO MARATINHO 200ML" ficaria "SUCO MARATA MARATINHO 200ML".

Também foge do padrão:
- gramatura no complemento;
- família sem gramatura, exceto produtos sem medida (abaixo);
- o que não segue [Como escrever cada parte](#como-escrever-cada-parte).

### Como escrever cada parte

- **Tipo**: na abreviação padrão da casa, mesmo quando a palavra inteira caberia. Exemplo: "REFRI INDAIA 250ML", e não
  "REFRIGERANTE INDAIA 250ML". O catálogo tem 15 famílias REFRI, 2 REFRIGERANTE e 1 REFRIG.
- **Marca**: o nome que identifica a marca, sem título. "OETKER" basta, sem o "DR.".
- **Quando o nome não cabe nos 35 caracteres da família**, nesta ordem:
  1. abrevia o tipo (PROTEINA → PROT);
  2. junta as palavras da marca (3 CORACOES → 3CORACOES);
  3. só então abrevia a marca, do jeito que a casa já usa (HAVA).

  Exemplo: "BARRA PROT 3CORACOES CAPPUCCINO 50G" (35 caracteres, no limite), e não "BARRA PROTEINA CAPPUCCINO 3C 50G".
- **Sem acento nem cedilha**: PROTEINA, LINHACA.
- **Um espaço só** entre as palavras.

**Exemplos dados pela equipe (08/12/2026).** São as primeiras decisões: entram como exemplos nas chamadas ao Claude e
nos testes das regras.

| Família | Hoje | Fica |
|---|---|---|
| 240 | GELATINA PO DR.OETKER 24G | GELATINA PO OETKER 24G |
| 149 | BARRA PROTEÍNA CAPPUCCINO 3C 50G | BARRA PROT 3CORACOES CAPPUCCINO 50G |
| 270 | BARRA BANANA SUPINO 24G | BARRA CEREAL BANANA SUPINO 24G |
| 319 | REFRIGERANTE INDAIA&nbsp;&nbsp;250ML (dois espaços) | REFRI INDAIA 250ML |
| 151 | SUCO MARATINHO 200ML | SUCO MARATA MARATINHO 200ML |

### Produtos sem gramatura (sandálias)

- **A família leva Tipo + Marca + Linha + cor/estampa, e o tamanho vai no complemento.** Os tamanhos da mesma cor e
  estampa são da mesma família e têm o mesmo custo e o mesmo preço.
- **Um produto por EAN.** O fabricante decide quantos EANs há:
  - **Um EAN por tamanho** (um para 35/36, outro para 37/38): um produto por tamanho, com o tamanho no complemento.
  - **O mesmo EAN para todos os tamanhos**: um produto só, com a grade no complemento (36/42).
- **Fora do padrão no catálogo:**
  - **Cor no complemento**: a família 352 "SAND RIDER CORE AD DEDO" tem BRANCO e PRETO no complemento; a 147 tem
    VIO/LILAS.
  - **Preço diferente na família**: 147.
  - **Descrição repetida**: a família 148 tem dois produtos "SAND RIDER STREET AD 38/46".
  - **Produto sem tamanho**: a família 142 "SAND IPANEMA CLASSICA" tem um produto sem complemento.

### Descrição reduzida

- Até 24 caracteres. É a que sai no cupom impresso.
- **Segue a mesma ordem da completa, abreviada** com o vocabulário da casa.
- **Se abreviar compromete a leitura no cupom, uma característica é sacrificada** para ganhar caracteres.
  - O Claude sugere a reduzida e diz o que tirou.
  - As escolhas da equipe ensinam o que a casa costuma tirar primeiro.
- **Exemplo fora da ordem**: na família 215, a reduzida de "SUCO DEL VALLE KAPO 200ML UVA" é "SUCO KAPO UVA 200ML".
  Ficaria "SUCO KAPO 200ML UVA": a marca é sacrificada, e a ordem continua a mesma.

## Marca

O Varejo Fácil não tem marca, então ela vem na descrição. A equipe cria as marcas na tela do Consinco e associa à família.

- **Família sem marca**: família com a marca 1 SEM MARCA ou vazia.
- **Marca incorreta**: a marca da família não aparece na descrição, nem por um apelido conhecido.
- **Apelidos e abreviações** são aprendidos, porque o limite de caracteres obriga a abreviar.
  - Exemplos: SAO BRAZ como "S.BRAS" ou "S.B."; HAVA = HAVAIANAS; 3C = 3 CORACOES.
  - A prova vem das famílias que já têm marca: a família 126 "SAND HAVA KIDS..." tem a marca HAVAIANAS.
  - Cada apelido fica no banco com o número de vezes em que apareceu e a situação: sugerido, confirmado ou rejeitado.
  - A equipe confirma ou rejeita numa tela.
  - O apelido serve para reconhecer a marca no que já existe. A sugestão escreve a marca como em
    [Como escrever cada parte](#como-escrever-cada-parte).
- **A linha não substitui a marca: vem logo depois dela**, mesmo quando o nome da linha lembra a marca. Exemplos:
  MARATINHO é da MARATA (família 151); KAPO é da DEL VALLE (215); LOLLO é da NESTLE (53).
  - Linha sem a marca no nome é crítica.
  - A linha ajuda a reconhecer a marca, mas não dispensa a marca no nome.

## Regras da casa aprendidas

O vocabulário da casa é contado a partir das descrições já separadas em partes (ver [Críticas](#críticas)). Ele inclui:
- os tipos (REFRESCO, SUCO, SAND);
- as abreviações (SAND = SANDALIA);
- o jeito de escrever a gramatura e o tamanho (25G, 900ML, 1L, 35/36);
- os apelidos de marca;
- o que costuma ser sacrificado na descrição reduzida.

A contagem é feita no C5Facil, sem chamar o Claude, e é refeita depois de cada sincronização da listagem.

- **A maioria vira regra; a minoria vira crítica.** Aprender com o que existe também aprende os erros. Se CERV aparece
  40 vezes e CERVEJA 3, as 3 são criticadas, e não o contrário. Exemplos do catálogo:
  - "FLESH TANGERINA" ao lado de "FRESH" na família 50;
  - "PROTEÍNA" com acento na família 149, quando a casa escreve sem acento;
  - HAVA e HAVAIANA (304);
  - REFRIGERANTE (319, 336) e REFRIG (208), quando a casa usa REFRI (15 famílias).
- **A decisão da equipe vale mais que a maioria.** Exemplo: DR.OETKER aparece em 3 famílias (240, 391, 392) e OETKER
  em uma (140), mas a equipe decidiu OETKER.
  - Uma crítica rejeitada não volta.
  - Os casos decididos entram como exemplos nas próximas chamadas ao Claude. Os primeiros são os
    [exemplos dados pela equipe](#como-escrever-cada-parte).

## Críticas

### Por regra (funcionam sem IA)

- **Limites de tamanho**: família 35, complemento 15, descrição completa 50, reduzida 24.
- **Família sem marca** e **marca incorreta** (com os apelidos confirmados e as linhas conhecidas).
- **Fora do padrão**:
  - linha sem a marca, ou antes dela;
  - marca fora da forma que a casa decidiu (DR.OETKER em vez de OETKER);
  - marca abreviada quando o nome dela caberia, abreviando o tipo ou juntando as palavras da marca;
  - tipo fora da abreviação da casa (REFRIGERANTE em vez de REFRI);
  - gramatura no complemento;
  - família sem gramatura (exceto produtos sem medida);
  - nas sandálias, cor no complemento ou tamanho na família;
  - grafia fora do vocabulário da casa;
  - acento ou cedilha (famílias 149 e 362);
  - espaço duplo (famílias 319 e 423).
- **Reduzida fora da ordem** da completa.
- **Descrição repetida**: dois produtos com a mesma descrição completa.
- **Custo ou preço diferente dentro da família**, como aviso. Nas sandálias é regra que sejam iguais.
- **NCM** inexistente ou inativo (já existe na importação), ou diferente do NCM dos XMLs dos fornecedores.
- **CST × natureza da receita** (já existe na importação).
- **Candidatos à mesma família**: produtos em famílias diferentes com os mesmos dados fiscais (NCM, CEST, CSTs,
  natureza, tributação) e o mesmo Tipo + Marca + Linha + Gramatura. O mesmo preço reforça a sugestão. No Consinco os
  dados fiscais ficam na família, então produtos com dados fiscais diferentes nunca são sugeridos juntos.

### Pelo Claude

Recebe também o custo e o preço.

- **Separar a descrição** em tipo, marca, linha, gramatura (ou cor/estampa) e variação, e sugerir a descrição no padrão.
  O C5Facil confere os limites de caracteres, porque a IA conta mal. A descrição separada fica guardada e alimenta as
  críticas por regra.
- **Sugerir a descrição reduzida**, na mesma ordem e abreviada, dizendo o que foi sacrificado.
- **Tipo genérico demais**: "BARRA" sem dizer de quê (BARRA CEREAL, BARRA PROT).
- **Sugerir a família** na importação: uma existente ou uma nova, com o nome.
- **Sugerir famílias para unir** no que já está cadastrado. Isso sai como lista para a equipe mover na tela.
- **Erros de digitação** e diferenças entre produtos da mesma família.
- **Marca e apelidos**: achar a marca na descrição, inclusive abreviada.
- **NCM coerente** com a descrição, com o `xProd` dos fornecedores e com o cadastro do GTIN.

### Fases seguintes

- **EAN pela Consulta GTIN da SEFAZ, com o certificado A1 da empresa** (decidido em 08/12/2026):
  - **O serviço**: é o web service `ccgConsGTIN` da
    [NT 2022.001](https://inventti.com.br/wp-content/uploads/2022/05/NT2022.001_v1.00-WS-Consulta-GTIN.pdf), com
    autenticação mútua pelo certificado de um CNPJ emissor de NF-e ou NFC-e.
  - **O que devolve**: a descrição, o NCM e o CEST cadastrados pelo dono da marca.
  - **Críticas**: NCM ou CEST diferente do cadastro do GTIN; EAN que não está no cadastro.
  - **Só GTIN brasileiro** (prefixo 789 ou 790): o importado é recusado.
  - **Cada resposta fica guardada no banco** com a data, para não consultar de novo.
  - **Com o serviço parado** (códigos 108 e 109), a crítica fica para depois.
  - **O certificado**: o arquivo fica fora do repositório, montado só para leitura, como a pasta de XMLs. A senha vai no
    `.env`. O C5Facil usa o certificado só para esta consulta.
  - **Busca na web pelo Claude**: continua servindo só como pista, com a fonte citada. Nunca é base de decisão fiscal.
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
- **Custo e segmentos**: não estão na cópia da listagem (o preço de venda já está). Para usar, a sincronização teria que
  ler.

## Não reprocessar

Para não gastar tokens à toa, o C5Facil guarda uma **impressão digital** (hash) dos dados que cada análise leu. Na
rodada seguinte, calcula de novo e só chama o Claude se ela mudou.

- **Entram na impressão:**
  - as descrições completa e reduzida;
  - a família (número e nome) e a marca;
  - o NCM, o CEST, os CSTs e a natureza;
  - as embalagens;
  - na análise da família, também os produtos dela.
- **Não entram o preço e o custo.** Mudam com frequência e fariam tudo ser analisado de novo. As críticas de preço são
  por regra e rodam sempre.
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
- **Cada chamada leva só o necessário**: os dados do item (inclusive custo e preço) e os vizinhos (mesmo NCM ou
  descrição parecida), achados no Postgres sem IA. Não há conversa longa com a IA.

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
- **`analise_vocabulario`**: os termos da casa (tipos, abreviações, formatos de gramatura e tamanho), com as ocorrências
  e a situação.
- **`analise_marca_apelido`**: a marca do Consinco, o apelido ou a linha, as ocorrências e a situação.
- **`analise_gtin`**: a resposta da Consulta GTIN da SEFAZ para cada EAN (descrição, NCM, CEST, situação), com a data.
- **`analise_chamada`**: cada chamada ao Claude. Guarda o que foi enviado, o modelo, os tokens (entrada, saída e
  cache), o custo estimado, a resposta, quem pediu e quando.

## Números do catálogo (08/12/2026)

- 322 famílias e 540 produtos.
- 129 famílias com 1 SEM MARCA. Em 07/12 eram 192, mais 7 sem marca: a equipe está associando as marcas.
- 47 famílias com 3 ou mais produtos.
