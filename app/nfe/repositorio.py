"""Pasta de XMLs das NF-e de entrada: índice no banco e cruzamento com os fornecedores e as entradas do produto no VF.

A pasta é uma fonte externa somente leitura: o C5Facil nunca altera, move ou apaga um XML. O índice (nfe_arquivo,
nfe_item) guarda só o que a proposta mostra; cada leitura processa só os arquivos novos ou alterados, e tira do índice
os que sumiram da pasta. Os dados do fornecedor são só informação na proposta: nada é gravado a partir deles."""

import asyncio
import logging
import os
from pathlib import Path

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models as m
from app.fontes.base import ItemFonte
from app.models import agora
from app.nfe.xml import Nfe, ler_nfe

log = logging.getLogger(__name__)

ANDAMENTO, PRONTO, ERRO = "andamento", "pronto", "erro"
LOTE_GRAVACAO = 200  # arquivos gravados no índice por vez
_trava = asyncio.Lock()  # uma leitura por vez (o C5Facil roda num processo só)


# --- leitura da pasta ---

def _arquivos_da_pasta(pasta: Path) -> dict[str, tuple[int, float]]:
    """{caminho relativo: (tamanho, modificado)} de todos os .xml, também nas subpastas."""
    achados = {}
    for raiz, _, nomes in os.walk(pasta):
        for nome in nomes:
            if nome.lower().endswith(".xml"):
                caminho = Path(raiz) / nome
                try:
                    info = caminho.stat()
                except OSError:
                    continue
                achados[caminho.relative_to(pasta).as_posix()] = (info.st_size, info.st_mtime)
    return achados


def _ler_arquivo(caminho: Path) -> Nfe:
    try:
        return ler_nfe(caminho.read_bytes())
    except OSError as e:
        return Nfe("invalido", f"Não foi possível abrir o arquivo ({e.strerror or e}).")


async def _atualizar(fabrica: async_sessionmaker[AsyncSession], leitura_id: int, **campos) -> None:
    async with fabrica() as s:
        await s.execute(update(m.LeituraNfe).where(m.LeituraNfe.id == leitura_id).values(**campos))
        await s.commit()


async def _gravar(s: AsyncSession, caminho: str, tamanho: int, modificado: float, nota: Nfe) -> None:
    situacao, mensagem = nota.situacao, nota.mensagem
    if situacao == "nota":
        outra = await s.scalar(select(m.NfeArquivo.caminho).where(
            m.NfeArquivo.chave == nota.chave, m.NfeArquivo.situacao == "nota", m.NfeArquivo.caminho != caminho))
        if outra is not None:
            situacao, mensagem = "repetida", f"Outra cópia da nota que está em {outra}."
    arquivo = await s.scalar(select(m.NfeArquivo).where(m.NfeArquivo.caminho == caminho))
    if arquivo is None:
        arquivo = m.NfeArquivo(caminho=caminho)
        s.add(arquivo)
    else:
        await s.execute(delete(m.NfeItem).where(m.NfeItem.arquivo_id == arquivo.id))
    arquivo.tamanho, arquivo.modificado, arquivo.situacao, arquivo.mensagem = tamanho, modificado, situacao, mensagem
    arquivo.chave = nota.chave or None
    arquivo.numero, arquivo.serie, arquivo.data_emissao = nota.numero, nota.serie, nota.data_emissao
    arquivo.emitente_documento, arquivo.emitente_nome = nota.emitente_documento, nota.emitente_nome[:200]
    arquivo.lido_em = agora()
    await s.flush()
    if situacao == "nota":
        s.add_all([m.NfeItem(arquivo_id=arquivo.id, chave=nota.chave, n_item=i.n_item, codigo=i.codigo[:60],
                             descricao=i.descricao[:200], ean=i.ean[:14], unidade=i.unidade[:10],
                             quantidade=i.quantidade, ean_tributado=i.ean_tributado[:14],
                             unidade_tributada=i.unidade_tributada[:10], quantidade_tributada=i.quantidade_tributada,
                             ncm=i.ncm[:10], cest=i.cest[:10])
                   for i in nota.itens])


async def ler_pasta(leitura_id: int, pasta: str, fabrica: async_sessionmaker[AsyncSession]) -> None:
    """Lê os arquivos novos ou alterados e tira do índice os que sumiram. Só lê a pasta."""
    async with _trava:
        try:
            raiz = Path(pasta)
            if not raiz.is_dir():
                raise FileNotFoundError(pasta)
            na_pasta = await asyncio.to_thread(_arquivos_da_pasta, raiz)
            async with fabrica() as s:
                no_indice = {a.caminho: a for a in (await s.scalars(select(m.NfeArquivo))).all()}

                sumiram = [a for caminho, a in no_indice.items() if caminho not in na_pasta]
                for a in sumiram:
                    await s.execute(delete(m.NfeItem).where(m.NfeItem.arquivo_id == a.id))
                    await s.delete(a)
                await s.commit()

                mudaram = [c for c, (tamanho, modificado) in na_pasta.items()
                           if c not in no_indice or no_indice[c].tamanho != tamanho or no_indice[c].modificado != modificado]
                # Cópia repetida cuja nota original saiu da pasta: lê de novo para ela passar a valer.
                com_original = set((await s.scalars(select(m.NfeArquivo.chave).where(m.NfeArquivo.situacao == "nota"))).all())
                orfas = [a.caminho for a in no_indice.values()
                         if a.situacao == "repetida" and a.caminho in na_pasta and a.chave not in com_original]
                ler = list(dict.fromkeys(sorted(mudaram) + orfas))

            for inicio in range(0, len(ler), LOTE_GRAVACAO):
                await _atualizar(fabrica, leitura_id, etapa=f"Arquivos: {inicio} de {len(ler)} lido(s)")
                async with fabrica() as s:
                    for caminho in ler[inicio:inicio + LOTE_GRAVACAO]:
                        nota = await asyncio.to_thread(_ler_arquivo, raiz / caminho)
                        tamanho, modificado = na_pasta[caminho]
                        await _gravar(s, caminho, tamanho, modificado, nota)
                    await s.commit()

            async with fabrica() as s:
                contagem = dict((await s.execute(
                    select(m.NfeArquivo.situacao, func.count()).group_by(m.NfeArquivo.situacao))).all())
                itens = await s.scalar(select(func.count()).select_from(m.NfeItem))
            partes = [f"{len(ler)} arquivo(s) lido(s) agora"]
            if sumiram:
                partes.append(f"{len(sumiram)} saíram do índice porque não estão mais na pasta")
            mensagem = (f"{'; '.join(partes)}. Na pasta: {contagem.get('nota', 0)} nota(s) com {itens} item(ns).")
            problemas = sum(contagem.get(k, 0) for k in ("resumo", "invalido", "ignorado", "repetida"))
            if problemas:
                mensagem += f" {problemas} arquivo(s) sem itens para usar (veja a lista abaixo)."
            await _atualizar(fabrica, leitura_id, situacao=PRONTO, concluido_em=agora(), etapa="", mensagem=mensagem)
        except FileNotFoundError:
            await _atualizar(fabrica, leitura_id, situacao=ERRO, concluido_em=agora(), etapa="", mensagem=(
                f"A pasta de XMLs ({pasta}) não está acessível para o C5Facil. Avise o suporte: confira NFE_XML_DIR "
                "no .env e o volume no docker-compose.yml."))
        except Exception:
            log.exception("leitura da pasta de XMLs %s", leitura_id)
            await _atualizar(fabrica, leitura_id, situacao=ERRO, concluido_em=agora(), etapa="", mensagem=(
                "A leitura da pasta de XMLs parou por um erro inesperado. O que já foi lido continua valendo. "
                "Tente de novo; se repetir, avise o suporte."))


async def iniciar_leitura(s: AsyncSession, usuario: str) -> m.LeituraNfe | None:
    """Cria a leitura, ou devolve None se já há uma em andamento."""
    if await em_andamento(s):
        return None
    leitura = m.LeituraNfe(iniciado_por=usuario)
    s.add(leitura)
    await s.commit()
    return leitura


async def em_andamento(s: AsyncSession) -> m.LeituraNfe | None:
    return await s.scalar(select(m.LeituraNfe).where(m.LeituraNfe.situacao == ANDAMENTO)
                          .order_by(m.LeituraNfe.id.desc()).limit(1))


async def ultima(s: AsyncSession) -> m.LeituraNfe | None:
    return await s.scalar(select(m.LeituraNfe).order_by(m.LeituraNfe.id.desc()).limit(1))


async def marcar_interrompidas(s: AsyncSession) -> None:
    """Ao subir o C5Facil: a leitura que estava em andamento morreu com o processo."""
    await s.execute(update(m.LeituraNfe).where(m.LeituraNfe.situacao == ANDAMENTO).values(
        situacao=ERRO, concluido_em=agora(), etapa="",
        mensagem="A leitura foi interrompida porque o C5Facil reiniciou. O que já foi lido continua valendo; "
                 "clique em Ler a pasta de XMLs de novo."))
    await s.commit()


async def resumo(s: AsyncSession) -> dict:
    """Números do índice e os arquivos que não deram itens, para a tela de importação."""
    contagem = dict((await s.execute(
        select(m.NfeArquivo.situacao, func.count()).group_by(m.NfeArquivo.situacao))).all())
    problemas = (await s.scalars(select(m.NfeArquivo).where(m.NfeArquivo.situacao != "nota")
                                 .order_by(m.NfeArquivo.lido_em.desc()).limit(50))).all()
    return {"notas": contagem.get("nota", 0), "arquivos": sum(contagem.values()), "problemas": problemas}


# --- cruzamento com os fornecedores e as notas de entrada do VF ---

NUMERO, REFERENCIA, CODIGO_BARRAS = ("pelo número do item na nota do Varejo Fácil",
                                     "pela referência do fornecedor no Varejo Fácil", "pelo código de barras")
MINIMO_CODIGO_BARRAS = 8  # dígitos (sem os zeros da frente) para procurar o código em todos os XMLs


def _sem_zeros(codigo: str) -> str:
    return (codigo or "").lstrip("0")


def codigos_do_vf(item: ItemFonte) -> set[str]:
    """EANs e códigos numéricos do produto no VF (também os de caixa), sem os zeros da frente, para comparar."""
    codigos = set(item.eans)
    for outro in item.outros_codigos:
        codigo = outro.split(" (")[0].strip()
        if codigo.isdigit():
            codigos.add(codigo)
    return {_sem_zeros(c) for c in codigos if _sem_zeros(c)}


def _tem_codigo(i: m.NfeItem, codigos: set[str]) -> bool:
    return bool({_sem_zeros(i.ean), _sem_zeros(i.ean_tributado)} & codigos)


def _bate_referencia(codigo: str, referencias: set[str]) -> bool:
    """cProd igual à referência do fornecedor no VF; códigos numéricos também sem os zeros da frente (o VF e o XML
    nem sempre guardam do mesmo jeito)."""
    return any(codigo == r or (r.isdigit() and _sem_zeros(r) and _sem_zeros(codigo) == _sem_zeros(r))
               for r in referencias)


def _condicao_referencia(referencia: str):
    if referencia.isdigit() and _sem_zeros(referencia):
        return func.ltrim(m.NfeItem.codigo, "0") == _sem_zeros(referencia)
    return m.NfeItem.codigo == referencia


def _dados_item(i: m.NfeItem) -> dict:
    dados = {campo: getattr(i, campo) for campo in (
        "n_item", "codigo", "descricao", "ean", "unidade", "quantidade", "ean_tributado", "unidade_tributada",
        "quantidade_tributada", "ncm", "cest")}
    # Quantas unidades tributáveis vêm em cada unidade comercial (ex.: 1 CX = 12 UN).
    if i.quantidade and i.quantidade_tributada and i.unidade != i.unidade_tributada:
        dados["por_unidade"] = round(i.quantidade_tributada / i.quantidade, 4)
    return dados


def _achar_item(itens: list[m.NfeItem], sequencial, codigos: set[str], referencias: set[str]):
    """O item do produto numa nota. Na nota que veio do VF, vale o de mesmo número (sequencial = nItem), se o
    código de barras ou a referência não apontarem para outro; senão, o item com a referência do fornecedor e o
    código de barras, só a referência ou só o código de barras.
    Devolve (item, como, aviso) ou (None, motivo, "")."""
    pela_ref = [i for i in itens if _bate_referencia(i.codigo, referencias)]
    pelo_codigo = [i for i in itens if _tem_codigo(i, codigos)]
    pelo_numero = next((i for i in itens if sequencial is not None and i.n_item == sequencial), None)
    if pelo_numero is not None and (pelo_numero in pela_ref or pelo_numero in pelo_codigo
                                    or not (pela_ref or pelo_codigo)):
        achado, partes = pelo_numero, [NUMERO]
    else:
        candidatos = [i for i in pela_ref if i in pelo_codigo] or pela_ref or pelo_codigo
        if not candidatos:
            if sequencial is None:
                return None, "nenhum item tem a referência do fornecedor ou um código de barras do produto", ""
            if pelo_numero is None:
                return None, (f"o item {sequencial} do Varejo Fácil não existe no XML e nenhum item tem a referência "
                              "do fornecedor ou um código de barras do produto"), ""
            return None, f"o item {sequencial} do Varejo Fácil não bate com o produto", ""
        achado, partes = candidatos[0], []
    if achado in pela_ref:
        partes.append(REFERENCIA)
    if achado in pelo_codigo:
        partes.append(CODIGO_BARRAS)
    como = ", ".join(partes[:-1]) + " e " + partes[-1] if len(partes) > 1 else partes[0]
    if sequencial is not None and NUMERO not in partes:
        como += " (o número do item no Varejo Fácil não bateu com o XML)"
    outros = [i.n_item for i in dict.fromkeys(pela_ref + pelo_codigo) if i is not achado]
    aviso = (f"Outros itens desta nota também têm um código do produto (item {', '.join(map(str, outros))}). "
             "Confira o XML." if outros and NUMERO not in partes else "")
    return achado, como, aviso


def _nota_vf_texto(n: dict) -> str:
    return f"NF-e {n.get('numero')}, emitida em {_data(n.get('data_emissao'))}"


def _data(valor) -> str:
    partes = str(valor or "")[:10].split("-")
    return "/".join(reversed(partes)) if len(partes) == 3 else str(valor or "")


async def dos_fornecedores(s: AsyncSession, item: ItemFonte) -> dict:
    """A nota mais recente de cada fornecedor em que o produto aparece, procurada em todos os XMLs da pasta.

    Fornecedores: os da lista do produto no VF e os que aparecem nas notas de entrada do VF ou nos XMLs sem estar
    nessa lista, ordenados pela data de emissão da nota, a mais recente primeiro (sem nota, por último). De cada um vale
    a nota mais recente (data de emissão do XML) em que o
    produto foi achado por um destes caminhos:
      - nas notas de entrada do VF: pela chave, o item de mesmo número, conferido pelo código de barras;
      - em qualquer XML do fornecedor: o item com o código (cProd) igual à referência do fornecedor no VF;
      - em qualquer XML: o item com um código de barras do produto.
    Devolve {"estado": "sem_consulta" | "consultado", "mensagem", "fornecedores": [bloco]}. Cada bloco: {"nome",
    "documento", "na_lista", "principal", "referencias", "estado" (achado | sem_xml | resumo | sem_item | sem_nota),
    "mensagem", "arquivo", "nota" ({"numero", "serie", "data_emissao", "data_entrada", "situacao", "no_vf"}), "item",
    "como", "avisos"}. Só leitura e só para conferência: nada é gravado a partir disto."""
    entradas = item.entradas or {}
    if not entradas:
        return {"estado": "sem_consulta", "fornecedores": [], "mensagem": (
            "Esta proposta foi preparada antes de o C5Facil buscar as notas dos fornecedores. Prepare a lista de novo "
            "para ver os dados do fornecedor.")}
    codigos = codigos_do_vf(item)
    blocos: dict[str, dict] = {}
    por_id: dict = {}

    def bloco(chave: str, **dados) -> dict:
        b = blocos.setdefault(chave, {"nome": "", "documento": "", "na_lista": False, "principal": False,
                                      "referencias": [], "notas_vf": [], "candidatos": [], "falhas": {}})
        for campo, valor in dados.items():
            if valor and not b[campo]:
                b[campo] = valor
        return b

    for f in entradas.get("fornecedores") or []:
        chave = f.get("documento") or f"id:{f.get('id')}"
        b = bloco(chave, nome=f.get("nome"), documento=f.get("documento"), na_lista=True, principal=f.get("principal"))
        b["referencias"] += f.get("referencias") or []
        por_id[f.get("id")] = chave
    for n in entradas.get("notas") or []:  # já vêm da mais recente para a mais antiga
        chave = por_id.get(n.get("fornecedor_id")) or n.get("documento") or f"id:{n.get('fornecedor_id')}"
        bloco(chave, nome=n.get("fornecedor"), documento=n.get("documento"))["notas_vf"].append(n)

    # As notas do VF que estão na pasta, com todos os itens; dos outros XMLs, só os itens com a referência de um
    # fornecedor da lista ou com um código de barras do produto.
    chaves_vf = {n["chave"] for b in blocos.values() for n in b["notas_vf"]}
    no_indice = (await s.scalars(select(m.NfeArquivo).where(m.NfeArquivo.chave.in_(chaves_vf))
                                 .order_by(m.NfeArquivo.id))).all() if chaves_vf else []
    por_chave = {a.chave: a for a in reversed(no_indice) if a.situacao == "nota"}
    resumos = {a.chave: a for a in reversed(no_indice) if a.situacao == "resumo"}
    condicoes = [m.NfeItem.arquivo_id.in_([a.id for a in por_chave.values()])] if por_chave else []
    for b in blocos.values():
        referencias = {r["codigo"] for r in b["referencias"] if r.get("codigo")}
        if b["documento"] and referencias:
            condicoes.append(and_(m.NfeArquivo.emitente_documento == b["documento"],
                                  or_(*(_condicao_referencia(r) for r in referencias))))
    longos = sorted(c for c in codigos if len(c) >= MINIMO_CODIGO_BARRAS)
    if longos:
        condicoes.append(or_(func.ltrim(m.NfeItem.ean, "0").in_(longos),
                             func.ltrim(m.NfeItem.ean_tributado, "0").in_(longos)))
    itens_por_arquivo: dict[int, list[m.NfeItem]] = {}
    arquivos: dict[int, m.NfeArquivo] = {}
    if condicoes:
        for i, a in (await s.execute(select(m.NfeItem, m.NfeArquivo)
                                     .join(m.NfeArquivo, m.NfeArquivo.id == m.NfeItem.arquivo_id)
                                     .where(m.NfeArquivo.situacao == "nota", or_(*condicoes))
                                     .order_by(m.NfeItem.n_item))).all():
            itens_por_arquivo.setdefault(a.id, []).append(i)
            arquivos[a.id] = a

    # Cada XML conta para um fornecedor só: o da nota no VF, se a chave está lá; senão, o emitente.
    da_nota_vf = {}
    for chave, b in blocos.items():
        for n in b["notas_vf"]:
            a = por_chave.get(n["chave"])
            if a is not None and a.id not in da_nota_vf:
                da_nota_vf[a.id] = (chave, n)
    for a_id, a in arquivos.items():
        chave, nota = da_nota_vf.get(a_id) or (a.emitente_documento or f"arquivo:{a_id}", None)
        b = bloco(chave, nome=a.emitente_nome, documento=a.emitente_documento)
        referencias = {r["codigo"] for r in b["referencias"] if r.get("codigo")}
        sequencial = (nota.get("item") or {}).get("sequencial") if nota else None
        achado, como, aviso = _achar_item(itens_por_arquivo[a_id], sequencial, codigos, referencias)
        if achado is None:
            b["falhas"][a.chave] = como
        else:
            b["candidatos"].append((a, achado, como, aviso, nota))

    resultado = [_montar(b, item, codigos, por_chave, resumos, bool(entradas.get("erro"))) for b in blocos.values()]
    # Pela data de emissão da nota, a mais recente primeiro; fornecedor sem nota vai por último. Na mesma data, o
    # principal, depois os outros da lista e, por fim, os de fora dela (a ordenação é estável).
    resultado.sort(key=lambda r: (not r["na_lista"], not r["principal"]))
    resultado.sort(key=lambda r: (r["nota"] or {}).get("data_emissao") or "", reverse=True)
    mensagem = ""
    if entradas.get("erro"):
        mensagem = (f"Não foi possível buscar as notas de entrada no Varejo Fácil: {entradas['erro']} Abaixo está só "
                    "o que foi achado nos XMLs da pasta pela referência do fornecedor e pelo código de barras.")
    elif not resultado:
        mensagem = ("O produto não tem fornecedor na lista do Varejo Fácil nem nota de entrada com NF-e, e nenhum "
                    "XML da pasta tem um código de barras dele.")
    return {"estado": "consultado", "mensagem": mensagem, "fornecedores": resultado}


def _montar(b: dict, item: ItemFonte, codigos: set[str], por_chave: dict, resumos: dict, erro_vf: bool) -> dict:
    ultima = b["notas_vf"][0] if b["notas_vf"] else None
    saida = {campo: b[campo] for campo in ("nome", "documento", "na_lista", "principal", "referencias")}
    saida.update(estado="", mensagem="", arquivo="", nota=None, item=None, como="", avisos=[])

    def explicar(n: dict) -> tuple[str, str]:
        """Por que a nota do VF não deu o item: (estado, frase)."""
        if n["chave"] in por_chave:
            return "sem_item", f"a nota está na pasta, mas {b['falhas'].get(n['chave'], 'o produto não foi achado nela')}"
        if n["chave"] in resumos:
            return "resumo", f"só o resumo desta nota está na pasta ({resumos[n['chave']].caminho}), sem os itens"
        return "sem_xml", "o XML desta nota não está na pasta"

    if not b["candidatos"]:
        if ultima is None:
            saida["estado"] = "sem_nota"
            saida["mensagem"] = ("Nenhum XML da pasta deste fornecedor tem o produto" + (
                "." if erro_vf else ", e o Varejo Fácil não tem entrada dele com NF-e."))
            return saida
        estado, motivo = explicar(ultima)
        saida["estado"] = estado
        saida["nota"] = {**{k: ultima.get(k) for k in ("numero", "serie", "data_emissao", "data_entrada", "situacao")},
                         "no_vf": True}
        if ultima["chave"] in por_chave:
            saida["arquivo"] = por_chave[ultima["chave"]].caminho
        o_que_fazer = {"sem_item": "Confira o XML.",
                       "resumo": "Copie para a pasta o XML completo da nota e clique em Ler a pasta de XMLs, na tela "
                                 "de importação.",
                       "sem_xml": "Copie o XML para a pasta e clique em Ler a pasta de XMLs, na tela de importação."}
        saida["mensagem"] = (f"{motivo[0].upper()}{motivo[1:]}. Nenhuma outra nota deste fornecedor na pasta tem o "
                             f"produto. {o_que_fazer[estado]}")
        return saida

    a, achado, como, aviso, nota_vf = max(b["candidatos"], key=lambda c: (c[0].data_emissao or "", c[0].id))
    no_vf = nota_vf is not None
    saida.update(estado="achado", arquivo=a.caminho, item=_dados_item(achado), como=como)
    saida["nota"] = {"numero": a.numero or (nota_vf or {}).get("numero", ""), "serie": a.serie,
                     "data_emissao": a.data_emissao or (nota_vf or {}).get("data_emissao", ""),
                     "data_entrada": (nota_vf or {}).get("data_entrada", ""),
                     "situacao": (nota_vf or {}).get("situacao", ""), "no_vf": no_vf,
                     # Nota mais nova que a última entrada do fornecedor no VF (ou sem entrada nenhuma): ainda não
                     # entrou no VF, ou entrou sem a chave da NF-e.
                     "fora_do_vf": not no_vf and not erro_vf and (
                         ultima is None or (a.data_emissao or "") > (ultima.get("data_emissao") or ""))}
    avisos = saida["avisos"]
    if ultima is not None and ultima["chave"] != a.chave and (ultima.get("data_emissao") or "") >= (a.data_emissao or ""):
        _, motivo = explicar(ultima)
        avisos.append(f"Na última entrada deste fornecedor no Varejo Fácil ({_nota_vf_texto(ultima)}), {motivo}. "
                      "Os dados abaixo são da nota anterior mais recente que está na pasta.")
    if aviso:
        avisos.append(aviso)
    if achado.ncm and item.ncm and achado.ncm != item.ncm:
        avisos.append(f"O NCM da nota ({achado.ncm}) é diferente do NCM do Varejo Fácil ({item.ncm}).")
    if achado.cest and item.cest and _sem_zeros(achado.cest) != _sem_zeros(item.cest):
        avisos.append(f"O CEST da nota ({achado.cest}) é diferente do CEST do Varejo Fácil ({item.cest}).")
    for codigo in dict.fromkeys(c for c in (achado.ean, achado.ean_tributado) if c):
        if _sem_zeros(codigo) not in codigos:
            avisos.append(f"O código de barras {codigo} da nota não está no cadastro do produto no Varejo Fácil.")
    referencias = [r["codigo"] for r in b["referencias"] if r.get("codigo")]
    if referencias and not _bate_referencia(achado.codigo, set(referencias)):
        avisos.append(f"O código do produto na nota ({achado.codigo or 'vazio'}) é diferente da referência deste "
                      f"fornecedor no Varejo Fácil ({', '.join(referencias)}).")
    return saida
