"""Críticas por regra do cadastro (docs/analise-cadastral.md, "Por regra"). Funcionam sem IA e sem chamar o Consinco:
leem a cópia da Listagem e o índice das notas de entrada. As regras da casa (o tipo escrito do jeito da maioria, os
tipos que têm gramatura) são aprendidas do próprio catálogo: a maioria vira regra, a minoria vira crítica.

Tudo aqui é puro (sem banco), para testar com os exemplos da equipe."""

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.importacao.servico import (COMPLEMENTO_MAX, DESCRICAO_COMPLETA_MAX, DESCRICAO_REDUZIDA_MAX,
                                    NOME_FAMILIA_MAX)

CRITICA, AVISO = "critica", "aviso"
MAIORIA_MINIMA = 3  # famílias da forma da maioria para ela virar regra da casa

# Nome de cada regra, para a tela (o filtro e a coluna "Regra").
REGRAS = {
    "tamanho": "Tamanho acima do limite",
    "acento": "Acento ou cedilha",
    "espaco": "Espaço sobrando",
    "sem_marca": "Família sem marca",
    "marca_fora_do_nome": "Marca fora do nome",
    "tipo_da_casa": "Tipo fora do jeito da casa",
    "sem_gramatura": "Família sem gramatura",
    "gramatura_no_complemento": "Gramatura no complemento",
    "descricao_repetida": "Descrição repetida",
    "preco_diferente": "Preço diferente na família",
    "mesma_familia": "Candidatas à mesma família",
    "ncm_notas": "NCM diferente das notas",
    "sem_ncm": "Produto sem NCM",
    "codigo_fornecedor_invalido": "Código do fornecedor inválido",
    "codigo_fornecedor_ausente": "Código do fornecedor ausente",
    "fornecedor_principal": "Fornecedor principal não é o das notas mais recentes",
}

# Gramatura ou medida: 25G, 1,5L, 900 ML, 10MT, 30X44CM e o granel (KG sozinho).
_GRAMATURA = re.compile(r"(?<![A-Z])\d+(?:[.,]\d+)?\s?(?:KG|MG|ML|GR|G|LTS?|L|MTS?|M|CM|MM|UN|UND|W)(?![A-Z0-9])"
                        r"|(?<![A-Z0-9])KG(?![A-Z0-9])")
_ESPACOS = re.compile(r"\s+")


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c))


def normal(texto: str) -> str:
    """Para comparar: sem acento, em maiúsculas e com um espaço só entre as palavras."""
    return _ESPACOS.sub(" ", sem_acento(texto).upper()).strip()


def tem_gramatura(texto: str) -> bool:
    return bool(_GRAMATURA.search(normal(texto)))


def _so_digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto or "")


def cnpj(documento: str) -> str:
    """O CNPJ com 14 dígitos, ou vazio se for CPF. O Consinco guarda o número da pessoa sem os zeros da frente
    ("7206816000115"): com 12 dígitos ou mais é CNPJ, e os zeros voltam."""
    digitos = _so_digitos(documento)
    return digitos.zfill(14) if len(digitos) >= 12 else ""


def raiz_cnpj(documento: str) -> str:
    """Os 8 primeiros dígitos do CNPJ ("09738472000110" -> "09738472"); vazio para CPF. O Consinco devolve a raiz do
    código F como número ("9738472"): use `raiz_do_codigo`."""
    return cnpj(documento)[:8]


def raiz_do_codigo(cgc: str) -> str:
    digitos = _so_digitos(cgc)
    return digitos.zfill(8) if digitos and digitos != "0" else ""


@dataclass
class Fornecedor:
    documento: str  # CNPJ ou CPF, só os dígitos
    nome: str = ""
    principal: bool = False


@dataclass
class CodigoFornecedor:
    """Código F do produto: o código dele na nota do fornecedor."""
    codigo: str
    raiz: str | None  # raiz do CNPJ com 8 dígitos; None quando a cópia é de antes de guardar o CNPJ (14/12/2026)
    embalagem: str = "1"


@dataclass
class Entrada:
    """Um item de nota de entrada (XML da pasta) em que o produto aparece, pelo EAN."""
    data: str  # AAAA-MM-DD
    documento: str  # CNPJ do emitente
    nome: str = ""
    codigo: str = ""  # cProd: o código do produto no fornecedor
    ncm: str = ""


@dataclass
class Familia:
    id: int
    nome: str
    marca: str = ""  # como na cópia da Listagem: "14 HAVAIANAS"
    ncm: str = ""
    cest: str = ""
    csts: tuple = ()  # PIS e COFINS de entrada e saída
    natureza: str = ""
    tributacoes: tuple = ()
    fornecedores: list[Fornecedor] = field(default_factory=list)
    embalagens: list[str] = field(default_factory=list)  # quantidades: "1", "12"

    @property
    def tipo(self) -> str:
        palavras = normal(self.nome).split()
        return palavras[0] if palavras else ""

    def fiscal(self) -> tuple:
        return (_so_digitos(self.ncm), _so_digitos(self.cest), self.csts, self.natureza, self.tributacoes)


@dataclass
class Produto:
    id: int
    id_familia: int | None
    completa: str
    reduzida: str = ""
    preco: float | None = None
    eans: list[str] = field(default_factory=list)
    codigos_fornecedor: list[CodigoFornecedor] = field(default_factory=list)


@dataclass
class Achado:
    alvo: str  # familia | produto
    alvo_id: int
    regra: str
    gravidade: str
    texto: str
    valor: str
    sugestao: str = ""
    evidencias: dict = field(default_factory=dict)


# --- regras da casa aprendidas do catálogo ---

@dataclass
class Vocabulario:
    tipos: Counter  # quantas famílias começam com cada tipo
    forma_da_casa: dict[str, str]  # variante minoritária -> forma da maioria (REFRIGERANTE -> REFRI)
    com_gramatura: set[str]  # tipos em que a maioria das famílias tem gramatura


def aprender(familias: list[Familia]) -> Vocabulario:
    """Conta o vocabulário da casa. Duas formas do tipo são a mesma palavra quando uma começa a outra (REFRI,
    REFRIG, REFRIGERANTE) e há famílias delas no mesmo capítulo do NCM (4 dígitos). Vence a forma de mais famílias;
    empate não vira regra."""
    tipos, capitulos = Counter(), defaultdict(set)
    com, sem = Counter(), Counter()
    for f in familias:
        if not f.tipo:
            continue
        tipos[f.tipo] += 1
        capitulos[f.tipo].add(_so_digitos(f.ncm)[:4])
        (com if tem_gramatura(f.nome) else sem)[f.tipo] += 1

    # Agrupa as formas parecidas (união simples).
    grupo = {t: t for t in tipos}

    def raiz(t):
        while grupo[t] != t:
            t = grupo[t]
        return t

    for a in tipos:
        for b in tipos:
            if a != b and len(a) >= 3 and b.startswith(a) and (capitulos[a] & capitulos[b]) - {""}:
                grupo[raiz(a)] = raiz(b)
    grupos = defaultdict(list)
    for t in tipos:
        grupos[raiz(t)].append(t)
    forma_da_casa = {}
    for formas in grupos.values():
        if len(formas) < 2:
            continue
        formas.sort(key=lambda t: -tipos[t])
        # Com menos de 3 famílias não há maioria que valha (BANANA em 2 não faz de BANANADA um erro).
        if tipos[formas[0]] > tipos[formas[1]] and tipos[formas[0]] >= MAIORIA_MINIMA:
            forma_da_casa.update({t: formas[0] for t in formas[1:]})
    com_gramatura = {t for t in tipos if com[t] >= MAIORIA_MINIMA and com[t] > sem[t]}
    return Vocabulario(tipos, forma_da_casa, com_gramatura)


# --- marca ---

_TITULOS = {"DR", "DRA", "SR", "SRA", "STO", "STA"}


def separar_marca(marca: str) -> tuple[str, str]:
    """"14 HAVAIANAS" -> ("14", "HAVAIANAS")."""
    partes = (marca or "").strip().split(" ", 1)
    if partes and partes[0].isdigit():
        return partes[0], partes[1] if len(partes) > 1 else ""
    return "", (marca or "").strip()


def sem_marca(marca: str, marca_padrao: str) -> bool:
    numero, nome = separar_marca(marca)
    return not (numero or nome) or (bool(marca_padrao) and numero == str(marca_padrao).strip())


def marca_no_nome(nome_marca: str, nome: str) -> bool:
    """A marca aparece no nome, inteira ou como a casa costuma abreviar: HAVA (HAVAIANAS), 3CORACOES ou 3C
    (3 CORACOES), OETKER (DR. OETKER)."""
    marca = [p for p in re.split(r"[\s.\-/&]+", normal(nome_marca)) if p and p not in _TITULOS]
    if not marca:
        return True
    juntas, iniciais = "".join(marca), "".join(p[0] for p in marca)
    for palavra in re.split(r"[\s.\-/&]+", normal(nome)):
        if not palavra:
            continue
        if palavra in marca or palavra == juntas or (len(marca) > 1 and palavra == iniciais):
            return True
        if len(palavra) >= 3 and (juntas.startswith(palavra) or any(p.startswith(palavra) for p in marca)):
            return True
    return False


# --- as críticas ---

def _tamanho(alvo, alvo_id, rotulo, texto, limite) -> Achado | None:
    if len(texto) <= limite:
        return None
    return Achado(alvo, alvo_id, "tamanho", CRITICA,
                  f"{rotulo} tem {len(texto)} caracteres; o limite do Consinco é {limite}. Encurte na tela do Consinco.",
                  valor=f"{rotulo}: {texto}", evidencias={"caracteres": len(texto), "limite": limite})


def _escrita(alvo, alvo_id, rotulo, texto) -> list[Achado]:
    achados = []
    if texto != sem_acento(texto):
        achados.append(Achado(alvo, alvo_id, "acento", CRITICA,
                              f"{rotulo} tem acento ou cedilha; a casa escreve sem.", valor=f"{rotulo}: {texto}",
                              sugestao=_ESPACOS.sub(" ", sem_acento(texto)).strip()))
    if texto != _ESPACOS.sub(" ", texto).strip():
        achados.append(Achado(alvo, alvo_id, "espaco", CRITICA,
                              f"{rotulo} tem espaço duplo ou sobrando no começo ou no fim.", valor=f"{rotulo}: {texto}",
                              sugestao=_ESPACOS.sub(" ", texto).strip()))
    return achados


def complemento(familia: Familia | None, produto: Produto) -> str | None:
    """O Consinco monta a descrição completa como família + complemento. None se ela não começa pelo nome da família."""
    if familia is None:
        return None
    nome, completa = normal(familia.nome), normal(produto.completa)
    if completa == nome:
        return ""
    if completa.startswith(nome + " "):
        return completa[len(nome) + 1:]
    return None


def _data_br(data: str) -> str:
    return "/".join(reversed(data.split("-"))) if data else ""


def _entradas(produto: Produto, entradas_por_ean: dict[str, list[Entrada]]) -> list[Entrada]:
    """As notas de entrada do produto (pelos EANs dele), da mais recente para a mais antiga."""
    vistas, lista = set(), []
    for ean in produto.eans:
        for e in entradas_por_ean.get(ean, []):
            if id(e) not in vistas:
                vistas.add(id(e))
                lista.append(e)
    return sorted(lista, key=lambda e: e.data, reverse=True)


def _criticar_fornecedores(f: Familia, produtos: list[Produto], entradas_por_ean: dict[str, list[Entrada]]) -> list[Achado]:
    """Código no fornecedor (F) e fornecedor principal. O Consinco acha o produto na nota do fornecedor pelo código F,
    que vale para um fornecedor da família (pela raiz do CNPJ), numa embalagem da família."""
    achados = []
    da_familia = {raiz_cnpj(x.documento) for x in f.fornecedores} - {""}
    embalagens = {str(e) for e in f.embalagens}
    recentes = []
    for p in produtos:
        notas = _entradas(p, entradas_por_ean)
        recentes += notas[:1]
        for c in p.codigos_fornecedor:
            if c.raiz is None:
                continue
            problemas = []
            if c.raiz not in da_familia:
                problemas.append(f"o CNPJ raiz {c.raiz} não é de nenhum fornecedor da família {f.id}, e a tela do "
                                 "Consinco mostra “fornecedor não encontrado”")
            if embalagens and c.embalagem not in embalagens:
                problemas.append(f"a embalagem {c.embalagem} não existe na família")
            if problemas:
                achados.append(Achado("produto", p.id, "codigo_fornecedor_invalido", CRITICA,
                                      f"O código no fornecedor {c.codigo}: {'; '.join(problemas)}. Na tela do Consinco, "
                                      "inclua o fornecedor na família ou troque o código do produto.",
                                      valor=f"{c.codigo}|{c.raiz}|{c.embalagem}",
                                      evidencias={"codigo": c.codigo, "raiz": c.raiz, "embalagem": c.embalagem,
                                                  "fornecedores_da_familia": sorted(da_familia)}))
        if any(c.raiz is None for c in p.codigos_fornecedor):
            continue  # cópia antiga, sem o CNPJ do código: não dá para saber de quem é
        tem = {c.raiz for c in p.codigos_fornecedor}
        ultima = next((e for e in notas if raiz_cnpj(e.documento)), None)
        if ultima is not None:
            if raiz_cnpj(ultima.documento) not in tem:
                fora = raiz_cnpj(ultima.documento) not in da_familia
                achados.append(Achado("produto", p.id, "codigo_fornecedor_ausente", CRITICA,
                                      f"O produto não tem código no fornecedor de {ultima.nome or ultima.documento} "
                                      f"(CNPJ {cnpj(ultima.documento)}), da nota de entrada mais recente "
                                      f"({_data_br(ultima.data)}). Sem ele, o Consinco não acha o produto na nota "
                                      "desse fornecedor. Inclua o código na tela do Consinco"
                                      + (" (antes, inclua o fornecedor na família: ele ainda não é dela)." if fora
                                         else "."),
                                      valor=raiz_cnpj(ultima.documento), sugestao=ultima.codigo,
                                      evidencias={"documento": ultima.documento, "data": ultima.data,
                                                  "codigo": ultima.codigo}))
        elif not tem:
            principal = next((x for x in f.fornecedores if x.principal and raiz_cnpj(x.documento)), None)
            if principal is not None:
                achados.append(Achado("produto", p.id, "codigo_fornecedor_ausente", CRITICA,
                                      f"O produto não tem código no fornecedor, nem do principal da família "
                                      f"({principal.nome or principal.documento}). Sem ele, o Consinco não acha o "
                                      "produto na nota do fornecedor. Inclua o código na tela do Consinco.",
                                      valor=raiz_cnpj(principal.documento),
                                      evidencias={"documento": principal.documento}))

    # Mesma empresa (raiz do CNPJ), outra filial, conta como o mesmo fornecedor: o código F também é pela raiz.
    principal = next((x for x in f.fornecedores if x.principal), None)
    ultima = max((e for e in recentes if raiz_cnpj(e.documento)), key=lambda e: e.data, default=None)
    if ultima is not None and (principal is None or raiz_cnpj(principal.documento) != raiz_cnpj(ultima.documento)):
        hoje = (f"O fornecedor principal da família é {principal.nome or principal.documento} "
                f"(CNPJ {cnpj(principal.documento) or principal.documento})" if principal
                else "A família não tem fornecedor principal")
        achados.append(Achado("familia", f.id, "fornecedor_principal", AVISO,
                              f"{hoje}, mas a nota de entrada mais recente dos produtos dela ({_data_br(ultima.data)}) "
                              f"é de {ultima.nome or ultima.documento} (CNPJ {cnpj(ultima.documento)}). Confira o "
                              "fornecedor principal na tela do Consinco.",
                              valor=f"{raiz_cnpj(principal.documento) if principal else ''}|{raiz_cnpj(ultima.documento)}",
                              sugestao=f"{ultima.nome} ({cnpj(ultima.documento)})".strip(),
                              evidencias={"principal": principal.documento if principal else "",
                                          "nota": cnpj(ultima.documento), "data": ultima.data}))
    return achados


def criticar(familias: list[Familia], produtos: list[Produto], marca_padrao: str = "1",
             ncm_das_notas: dict[str, Counter] | None = None,
             entradas_por_ean: dict[str, list[Entrada]] | None = None) -> list[Achado]:
    """Todas as críticas por regra do catálogo. `ncm_das_notas`: EAN -> NCMs dele nas notas de entrada;
    `entradas_por_ean`: EAN -> os itens de nota em que ele aparece (fornecedor, data e código no fornecedor)."""
    vocab = aprender(familias)
    ncm_das_notas = ncm_das_notas or {}
    entradas_por_ean = entradas_por_ean or {}
    por_id = {f.id: f for f in familias}
    da_familia = defaultdict(list)
    for p in produtos:
        da_familia[p.id_familia].append(p)
    achados: list[Achado] = []

    for f in familias:
        nome = f.nome or ""
        if a := _tamanho("familia", f.id, "Nome da família", nome, NOME_FAMILIA_MAX):
            achados.append(a)
        achados += _escrita("familia", f.id, "Nome da família", nome)

        numero, nome_marca = separar_marca(f.marca)
        if sem_marca(f.marca, marca_padrao):
            achados.append(Achado("familia", f.id, "sem_marca", CRITICA,
                                  "A família está sem marca (ou com a marca padrão SEM MARCA). Crie ou escolha a marca "
                                  "na tela do Consinco e associe à família.", valor=f.marca or ""))
        elif nome_marca and not marca_no_nome(nome_marca, nome):
            achados.append(Achado("familia", f.id, "marca_fora_do_nome", AVISO,
                                  f"A marca da família é {nome_marca}, mas ela não aparece no nome, nem abreviada. "
                                  "Confira se a marca está certa e se o nome traz a marca.",
                                  valor=f"{f.marca} | {nome}"))

        if f.tipo in vocab.forma_da_casa:
            forma = vocab.forma_da_casa[f.tipo]
            achados.append(Achado("familia", f.id, "tipo_da_casa", CRITICA,
                                  f"O tipo está como {f.tipo} ({vocab.tipos[f.tipo]} família(s)), mas a casa escreve "
                                  f"{forma} ({vocab.tipos[forma]} família(s)).", valor=nome,
                                  sugestao=normal(nome).replace(f.tipo, forma, 1),
                                  evidencias={"tipo": f.tipo, "forma_da_casa": forma,
                                              "familias_tipo": vocab.tipos[f.tipo], "familias_forma": vocab.tipos[forma]}))
        if f.tipo in vocab.com_gramatura and not tem_gramatura(nome):
            achados.append(Achado("familia", f.id, "sem_gramatura", AVISO,
                                  f"O nome não tem gramatura (ex.: 25G, 1L), e a maioria das famílias {f.tipo} tem.",
                                  valor=nome))

        precos = sorted({round(p.preco, 2) for p in da_familia.get(f.id, []) if p.preco})
        if len(precos) > 1:
            achados.append(Achado("familia", f.id, "preco_diferente", AVISO,
                                  "Os produtos da família têm preços diferentes: "
                                  + ", ".join(f"R$ {v:.2f}".replace(".", ",") for v in precos)
                                  + ". Confira se são mesmo da mesma família.",
                                  valor=" ".join(str(v) for v in precos)))

        ncm = _so_digitos(f.ncm)
        notas = Counter()
        for p in da_familia.get(f.id, []):
            for ean in p.eans:
                notas.update(ncm_das_notas.get(ean, {}))
        if not ncm:
            # No Consinco o NCM é da família: sem ele, todos os produtos dela ficam sem NCM.
            ids = [p.id for p in da_familia.get(f.id, [])]
            quais = (f"os {len(ids)} produto(s) dela ({', '.join(map(str, ids))}) ficam sem NCM" if ids
                     else "o produto que entrar nela fica sem NCM")
            sugestao, evidencias = "", {"produtos": ids}
            if notas:
                sugestao, vezes = notas.most_common(1)[0]
                evidencias["notas"] = dict(notas)
            achados.append(Achado("familia", f.id, "sem_ncm", CRITICA,
                                  f"A família não tem NCM, e {quais}. O NCM fica na família: informe-o na tela do "
                                  "Consinco." + (f" Nas notas de entrada, o NCM mais comum é {sugestao} ({vezes} "
                                                 "item(ns) de nota)." if sugestao else ""),
                                  valor="", sugestao=sugestao, evidencias=evidencias))
        achados += _criticar_fornecedores(f, da_familia.get(f.id, []), entradas_por_ean)

        if ncm and notas:
            mais, vezes = notas.most_common(1)[0]
            if mais != ncm and vezes > notas.get(ncm, 0):
                achados.append(Achado("familia", f.id, "ncm_notas", AVISO,
                                      f"O NCM da família é {f.ncm}, mas nas notas de entrada dos produtos dela o mais "
                                      f"comum é {mais} ({vezes} item(ns) de nota). Confira o NCM.",
                                      valor=f"{ncm} x {mais}", evidencias={"notas": dict(notas)}))

    # Famílias com o mesmo nome e os mesmos dados fiscais: candidatas a uma só (mover pela tela do Consinco).
    iguais = defaultdict(list)
    for f in familias:
        if normal(f.nome):
            iguais[(normal(f.nome), f.fiscal())].append(f.id)
    for (nome, _), ids in iguais.items():
        if len(ids) > 1:
            ids.sort()
            achados.append(Achado("familia", ids[0], "mesma_familia", AVISO,
                                  f"As famílias {', '.join(map(str, ids))} têm o mesmo nome ({nome}) e os mesmos dados "
                                  "fiscais. Podem ser uma só: mova os produtos na tela do Consinco.",
                                  valor=" ".join(map(str, ids)), evidencias={"familias": ids}))

    repetidas = defaultdict(list)
    for p in produtos:
        f = por_id.get(p.id_familia)
        if a := _tamanho("produto", p.id, "Descrição completa", p.completa or "", DESCRICAO_COMPLETA_MAX):
            achados.append(a)
        if a := _tamanho("produto", p.id, "Descrição reduzida", p.reduzida or "", DESCRICAO_REDUZIDA_MAX):
            achados.append(a)
        achados += _escrita("produto", p.id, "Descrição reduzida", p.reduzida or "")
        comp = complemento(f, p)
        if comp:
            if a := _tamanho("produto", p.id, "Complemento", comp, COMPLEMENTO_MAX):
                achados.append(a)
            if tem_gramatura(comp) and f is not None and tem_gramatura(f.nome):
                achados.append(Achado("produto", p.id, "gramatura_no_complemento", CRITICA,
                                      f"O complemento ({comp}) tem gramatura, e ela já está no nome da família. "
                                      "O complemento é só o que varia (sabor, versão, tamanho).", valor=p.completa))
            elif tem_gramatura(comp) and f is not None:
                achados.append(Achado("produto", p.id, "gramatura_no_complemento", CRITICA,
                                      f"O complemento ({comp}) tem gramatura: ela vai no nome da família, e o "
                                      "complemento fica só com o que varia (sabor, versão, tamanho).", valor=p.completa))
        if normal(p.completa):
            repetidas[normal(p.completa)].append(p.id)
    for descricao, ids in repetidas.items():
        if len(ids) > 1:
            for id_ in ids:
                outros = [str(i) for i in ids if i != id_]
                achados.append(Achado("produto", id_, "descricao_repetida", CRITICA,
                                      f"Outro produto tem a mesma descrição completa ({descricao}): "
                                      f"{', '.join(outros)}. No PDV e nas notas eles se confundem.",
                                      valor=descricao, evidencias={"produtos": sorted(ids)}))
    return achados
