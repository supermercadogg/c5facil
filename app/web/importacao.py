from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app import models as m
from app.conectores.consinco import Credencial
from app.conectores.erros import ErroConector, SessaoExpirada
from app.fontes.base import item_de
from app.importacao import fornecedor, servico
from app.lista import servico as lista
from app.nfe import repositorio as nfe
from app.parametros import carregar
from app.web.base import avisar, consinco_de, em_segundo_plano, fonte, operador, tela, templates

rotas = APIRouter(prefix="/importacao")

MANUAL = "/importacao/varejo-facil/manual"  # Importação › Varejo Fácil › Importação manual
LISTA = "/importacao/varejo-facil/lista"  # Importação › Varejo Fácil › Listagem (app/web/lista.py)

BUSCA_FAMILIA_MIN = 3  # letras mínimas para procurar família pelo nome
BUSCA_FAMILIA_MAX = 30  # famílias mostradas de uma vez

CAMPOS = ["descricao_reduzida", "complemento", "eans", "familia_modo", "seq_familia", "familia_nome",
          "pesavel", "permite_decimal", "ncm", "cest", "embalagem_sigla", "embalagem_compra_sigla",
          "embalagem_compra_qtd", "fornecedor_cnpj", "codigo_fornecedor", "cst_pis_entrada", "cst_pis_saida", "cst_cofins_entrada",
          "cst_cofins_saida", "natureza_receita", "preco"]


async def _proposta(s: AsyncSession, proposta_id: int) -> m.Proposta:
    proposta = await s.get(m.Proposta, proposta_id)
    if proposta is None:
        raise servico.ErroConector("Este item não existe mais. Volte para a lista.")
    await s.refresh(proposta, ["lote"])
    return proposta


@rotas.get("/varejo-facil")
async def endereco_antigo(_=Depends(operador)):
    """A Importação manual saiu deste endereço em 10/12/2026 (a Lista de importação entrou ao lado)."""
    return RedirectResponse(MANUAL, status_code=303)


@rotas.get("/varejo-facil/manual")
async def inicio(request: Request, _=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    lotes = (await s.scalars(
        select(m.Lote).where(m.Lote.tipo == "importacao", m.Lote.fonte == "varejofacil")
        .order_by(m.Lote.id.desc()).limit(20)
    )).all()
    return tela(request, "importacao/inicio.html", lotes=lotes)


async def _ler_pasta_nfe(request: Request, s: AsyncSession, usuario: str) -> bool:
    """Começa a ler a pasta de XMLs em segundo plano. False se já há uma leitura em andamento."""
    leitura = await nfe.iniciar_leitura(s, usuario)
    if leitura is None:
        return False
    em_segundo_plano(request, nfe.ler_pasta(leitura.id, request.app.state.pasta_nfe, request.app.state.fabrica))
    return True


@rotas.post("/nfe/ler")
async def ler_pasta_nfe(request: Request, cred: Credencial = Depends(operador), s: AsyncSession = Depends(db.sessao)):
    if not await _ler_pasta_nfe(request, s, cred.usuario):
        avisar(request, "A pasta de XMLs já está sendo lida. Espere terminar.", "erro")
    return RedirectResponse(LISTA, status_code=303)


@rotas.get("/nfe/situacao")
async def situacao_nfe(_=Depends(operador), s: AsyncSession = Depends(db.sessao)):
    leitura = await nfe.ultima(s)
    if leitura is None:
        return {"situacao": "", "etapa": "", "mensagem": ""}
    return {"situacao": leitura.situacao, "etapa": leitura.etapa, "mensagem": leitura.mensagem}


@rotas.post("/varejo-facil")
@rotas.post("/varejo-facil/manual")
async def criar(request: Request, codigos: str = Form(""), cred: Credencial = Depends(operador),
                s: AsyncSession = Depends(db.sessao)):
    chaves = servico.ler_chaves(codigos)
    if not chaves:
        avisar(request, "Cole pelo menos um código do Varejo Fácil, um por linha.", "erro")
        return RedirectResponse(MANUAL, status_code=303)
    lote = await servico.criar_lote(s, fonte="varejofacil", chaves=chaves, usuario=cred.usuario)
    params = await carregar(s)
    preparar = servico.preparar_lote(
        lote.id, fonte(request, lote.fonte, params), consinco_de(request, cred), request.app.state.fabrica)
    leitura = await nfe.iniciar_leitura(s, cred.usuario)
    if leitura is None:
        em_segundo_plano(request, preparar)
    else:
        em_segundo_plano(request, preparar_e_ler(preparar, leitura.id, request))
    return RedirectResponse(f"/importacao/lotes/{lote.id}", status_code=303)


async def preparar_e_ler(preparar, leitura_id: int, request: Request) -> None:
    """Prepara a lista e depois lê os XMLs novos da pasta (um de cada vez; as propostas consultam o índice ao abrir)."""
    await preparar
    await nfe.ler_pasta(leitura_id, request.app.state.pasta_nfe, request.app.state.fabrica)


@rotas.get("/lotes/{lote_id}")
async def lote(request: Request, lote_id: int, situacao: str = "", _=Depends(operador),
               s: AsyncSession = Depends(db.sessao)):
    lote = await s.get(m.Lote, lote_id)
    if lote is not None and lote.tipo == lista.TIPO:
        return RedirectResponse(LISTA, status_code=303)
    if lote is None or lote.tipo != "importacao":
        avisar(request, "Lote não encontrado.", "erro")
        return RedirectResponse(MANUAL, status_code=303)
    contagem = dict((await s.execute(
        select(m.Proposta.situacao, func.count()).where(m.Proposta.lote_id == lote_id).group_by(m.Proposta.situacao)
    )).all())
    consulta = select(m.Proposta).where(m.Proposta.lote_id == lote_id).order_by(m.Proposta.id)
    if situacao:
        consulta = consulta.where(m.Proposta.situacao == situacao)
    sem_leitura = await s.scalar(select(func.count()).where(
        m.Proposta.lote_id == lote_id, m.Proposta.situacao == m.PENDENTE, m.Proposta.dados_fonte.is_(None)))
    return tela(request, "importacao/lote.html", lote=lote, contagem=contagem, situacao=situacao,
                sem_leitura=sem_leitura, propostas=(await s.scalars(consulta.limit(1000))).all())


@rotas.post("/lotes/{lote_id}/continuar")
async def continuar(request: Request, lote_id: int, cred: Credencial = Depends(operador),
                    s: AsyncSession = Depends(db.sessao)):
    lote = await s.get(m.Lote, lote_id)
    if lote and lote.tipo == lista.TIPO:
        return RedirectResponse(LISTA, status_code=303)
    if lote and lote.situacao != "preparando":
        params = await carregar(s)
        em_segundo_plano(request, servico.preparar_lote(
            lote.id, fonte(request, lote.fonte, params), consinco_de(request, cred), request.app.state.fabrica
        ))
    return RedirectResponse(f"/importacao/lotes/{lote_id}", status_code=303)


async def _situacao_fornecedor(s, proposta, consinco, documento, params, campos_forn):
    """Consulta o Consinco para dizer se o fornecedor já existe, se só a pessoa existe, ou se dá para cadastrar."""
    try:
        situacao = await fornecedor.situacao(consinco, documento)
    except SessaoExpirada:
        raise
    except ErroConector as e:
        return fornecedor.Situacao("erro", nome=e.mensagem), campos_forn
    if situacao.estado == "nenhum" and campos_forn is None:
        dados = (proposta.dados_fonte or {}).get("fornecedor_dados") or {}
        campos_forn = await fornecedor.montar_campos(s, dados, situacao.documento, proposta.lote.fonte, params)
    return situacao, campos_forn


def _para_o_outro(request: Request, e: "servico.JaNaLista") -> RedirectResponse:
    """O item saiu da lista porque o produto dele já estava nela: abre o item que cuida do produto."""
    avisar(request, e.mensagem)
    return RedirectResponse(f"/importacao/propostas/{e.outra}", status_code=303)


async def _formulario(request, s, proposta, cred, campos=None, erros=None, status_code=200,
                      campos_forn=None, erros_forn=None):
    consinco = consinco_de(request, cred)
    params = await carregar(s)
    situacao_forn = aviso_ncm = notas_fornecedores = None
    natureza = {}
    deixou_de_ser_migrado = ""
    if proposta.situacao in servico.MIGRADO and campos is None:
        # Migrado também se confere: o código de transição pode ter saído do produto na tela do Consinco.
        try:
            if await servico.conferir_migrado(s, proposta, consinco, cred.usuario):
                deixou_de_ser_migrado = proposta.mensagem if proposta.situacao == m.PENDENTE else ""
        except SessaoExpirada:
            raise
        except ErroConector as e:
            avisar(request, f"Não foi possível conferir no Consinco agora: {e.mensagem}", "erro")
    if (proposta.situacao in servico.PODE_GRAVAR or proposta.situacao == m.INCONSISTENTE) and campos is None:
        # O Consinco é a verdade: confere antes de mostrar a proposta (pelo id da origem, não pelo código digitado),
        # primeiro pelo código de transição e depois pelos EANs (Inconsistente enquanto um for de outro produto).
        try:
            await servico.corrigir_chave(s, proposta)
            if (proposta.situacao in servico.CONFERE_EAN + servico.PODE_GRAVAR
                    and not await servico.conferir_no_consinco(s, proposta, consinco, cred.usuario)):
                await servico.conferir_eans(s, proposta, consinco, cred.usuario)
                if proposta.situacao in servico.PODE_GRAVAR:
                    campos = await servico.montar_campos(s, proposta, fonte(request, proposta.lote.fonte, params),
                                                         consinco)
        except servico.JaNaLista as e:
            return _para_o_outro(request, e)
    if proposta.situacao in servico.MIGRADO and proposta.dados_fonte is None:
        # Já está no Consinco: mostra também os dados da origem e as notas, como o item que o C5Facil gravou.
        aviso = await servico.ler_dados_do_migrado(s, proposta, fonte(request, proposta.lote.fonte, params))
        if aviso:
            avisar(request, aviso, "erro")
    if deixou_de_ser_migrado and proposta.situacao == m.PENDENTE and not proposta.mensagem:
        proposta.mensagem = deixou_de_ser_migrado  # a leitura da origem limpa a mensagem; o operador precisa do porquê
        await s.commit()
    if campos and proposta.situacao in servico.PODE_GRAVAR:
        situacao_forn, campos_forn = await _situacao_fornecedor(
            s, proposta, consinco, campos.get("fornecedor_cnpj", ""), params, campos_forn)
        aviso_ncm = await servico.aviso_ncm(consinco, campos.get("ncm", ""), params)
        natureza = await servico.natureza.para_tela(consinco, campos, proposta.dados_fonte)
    na_lista = proposta.lote.tipo == lista.TIPO
    grupo_de = lista.lider_de(proposta) if na_lista and proposta.situacao in servico.PODE_GRAVAR else ""
    if proposta.dados_fonte:
        notas_fornecedores = await nfe.dos_fornecedores(s, item_de(proposta.dados_fonte))
    anterior = await s.scalar(select(m.Proposta.id).where(
        m.Proposta.lote_id == proposta.lote_id, m.Proposta.id < proposta.id).order_by(m.Proposta.id.desc()))
    proxima = await s.scalar(select(m.Proposta.id).where(
        m.Proposta.lote_id == proposta.lote_id, m.Proposta.id > proposta.id).order_by(m.Proposta.id))
    return tela(request, "importacao/proposta.html", status_code=status_code, proposta=proposta, campos=campos or {},
                erros=erros or {}, aviso_ncm=aviso_ncm, natureza=natureza, params=params, anterior=anterior, proxima=proxima,
                fornecedor=situacao_forn, notas_fornecedores=notas_fornecedores, campos_forn=campos_forn or {}, erros_forn=erros_forn or {},
                origens=servico.ORIGENS, pendentes_familia=servico.ajustes_pendentes(proposta),
                gravacao_preco=servico.precos.gravacao_ligada(params),
                referencia_preco=servico.precos.referencia_preco(proposta.chave_fonte),
                metodo_cadastro=("estruturais" if servico.estruturais.iniciado(proposta.aprovada)
                                 else str(params.get("cadastro_produto_api") or "").strip().lower()),
                travada=servico.gravacao_travada(proposta, request.app.state.timeout * 2),
                na_lista=na_lista, grupo_de=grupo_de, url_lista=LISTA)


@rotas.get("/familias")
async def procurar_familias(request: Request, q: str = "", cred: Credencial = Depends(operador)):
    """Pedaço de tela com as famílias do Consinco cujo nome tem o texto digitado (busca da proposta)."""
    texto, familias, erro = q.strip(), [], ""
    if len(texto.replace(" ", "")) < BUSCA_FAMILIA_MIN:
        erro = f"Digite pelo menos {BUSCA_FAMILIA_MIN} letras do nome da família."
    else:
        try:
            familias = await consinco_de(request, cred).familias_por_nome(texto)
        except ErroConector as e:  # inclui sessão expirada: a mensagem já diz o que fazer
            erro = e.mensagem
    return templates.TemplateResponse(request, "importacao/_familias.html", {
        "texto": texto, "familias": familias[:BUSCA_FAMILIA_MAX], "total": len(familias), "erro": erro})


@rotas.get("/propostas/{proposta_id}")
async def proposta(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                   s: AsyncSession = Depends(db.sessao)):
    return await _formulario(request, s, await _proposta(s, proposta_id), cred)


async def _proxima_pendente(s: AsyncSession, proposta: m.Proposta) -> str:
    # Pelo banco: depois de gravar, a proposta foi relida e o lote dela não está mais carregado.
    if await s.scalar(select(m.Lote.tipo).where(m.Lote.id == proposta.lote_id)) == lista.TIPO:
        return LISTA
    seguinte = await s.scalar(select(m.Proposta.id).where(
        m.Proposta.lote_id == proposta.lote_id, m.Proposta.id > proposta.id, m.Proposta.situacao == m.PENDENTE,
    ).order_by(m.Proposta.id))
    return f"/importacao/propostas/{seguinte}" if seguinte else f"/importacao/lotes/{proposta.lote_id}"


@rotas.post("/propostas/{proposta_id}/aprovar")
async def aprovar(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                  s: AsyncSession = Depends(db.sessao)):
    proposta = await _proposta(s, proposta_id)
    form = await request.form()
    campos = {c: str(form.get(c, "")).strip() for c in CAMPOS}
    try:
        if proposta.lote.tipo != lista.TIPO:
            await servico.aprovar_e_gravar(s, proposta, campos, consinco_de(request, cred), proposta.lote.fonte)
        elif lista.lider_de(proposta):
            raise servico.ErroValidacao({"familia_modo": (
                f"Este produto está num grupo de família (a família do {lista.lider_de(proposta)}). Aprove pela "
                "planilha da Lista de importação. Nada foi gravado.")})
        else:  # pela lista: confere o complemento do líder de um grupo e guarda o rascunho
            await lista.aprovar(s, proposta, campos, consinco_de(request, cred), proposta.lote.fonte)
    except servico.ErroValidacao as e:
        return await _formulario(request, s, proposta, cred, campos=campos, erros=e.erros, status_code=422)
    except servico.JaNaLista as e:
        return _para_o_outro(request, e)
    tipo = "ok" if proposta.situacao in (m.GRAVADO, m.JA_CADASTRADO) and not servico.ajustes_pendentes(proposta) else "erro"
    avisar(request, f"{proposta.chave_fonte}: {proposta.mensagem}", tipo)
    if tipo == "erro":
        return RedirectResponse(f"/importacao/propostas/{proposta.id}", status_code=303)
    return RedirectResponse(await _proxima_pendente(s, proposta), status_code=303)


@rotas.post("/propostas/{proposta_id}/fornecedor")
async def cadastrar_fornecedor(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                               s: AsyncSession = Depends(db.sessao)):
    proposta = await _proposta(s, proposta_id)
    form = await request.form()
    campos_forn = {c: str(form.get(f"forn_{c}", "")).strip() for c in fornecedor.CAMPOS}
    try:
        resposta = await fornecedor.cadastrar(consinco_de(request, cred), campos_forn, await carregar(s))
    except servico.ErroValidacao as e:
        return await _formulario(request, s, proposta, cred, campos_forn=campos_forn, erros_forn=e.erros, status_code=422)
    except SessaoExpirada:
        raise
    except ErroConector as e:
        # Inclui o caso sem resposta: a tela consulta o Consinco de novo antes de oferecer outra tentativa.
        return await _formulario(request, s, proposta, cred, campos_forn=campos_forn,
                                 erros_forn={"geral": e.mensagem}, status_code=422)
    codigo = (resposta or {}).get("idFornecedor") if isinstance(resposta, dict) else None
    if isinstance(resposta, dict) and resposta.get("ja_existia"):
        avisar(request, f"O fornecedor já estava no Consinco (código {codigo}). Nada foi gravado agora.")
    else:
        avisar(request, f"Fornecedor gravado no Consinco (código {codigo or 'não informado'}).", "ok")
    return RedirectResponse(f"/importacao/propostas/{proposta.id}", status_code=303)


@rotas.post("/propostas/{proposta_id}/familia")
async def completar_familia(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                            s: AsyncSession = Depends(db.sessao)):
    proposta = await _proposta(s, proposta_id)
    await servico.completar(s, proposta, consinco_de(request, cred), proposta.lote.fonte)
    avisar(request, f"{proposta.chave_fonte}: {proposta.mensagem}", "erro" if servico.ajustes_pendentes(proposta) else "ok")
    return RedirectResponse(f"/importacao/propostas/{proposta.id}", status_code=303)


@rotas.post("/propostas/{proposta_id}/rejeitar")
async def rejeitar(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                   s: AsyncSession = Depends(db.sessao)):
    proposta = await _proposta(s, proposta_id)
    await servico.rejeitar(s, proposta, cred.usuario)
    avisar(request, f"{proposta.chave_fonte}: rejeitado. Nada foi gravado.")
    return RedirectResponse(await _proxima_pendente(s, proposta), status_code=303)


@rotas.post("/propostas/{proposta_id}/reabrir")
async def reabrir(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                  s: AsyncSession = Depends(db.sessao)):
    proposta = await _proposta(s, proposta_id)
    await servico.reabrir(s, proposta, cred.usuario)
    return RedirectResponse(f"/importacao/propostas/{proposta.id}", status_code=303)


@rotas.post("/propostas/{proposta_id}/conferir")
async def conferir(request: Request, proposta_id: int, cred: Credencial = Depends(operador),
                   s: AsyncSession = Depends(db.sessao)):
    proposta = await _proposta(s, proposta_id)
    await servico.conferir_travada(s, proposta, consinco_de(request, cred), request.app.state.timeout * 2)
    avisar(request, proposta.mensagem)
    return RedirectResponse(f"/importacao/propostas/{proposta.id}", status_code=303)
