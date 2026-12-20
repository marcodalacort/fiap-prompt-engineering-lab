"""Ferramentas (tools) do Quantum Knowledge Agent.

Cada ferramenta tem duas partes:
  - a DEFINIÇÃO (nome, descrição e parâmetros em JSON Schema), que vai para o LLM decidir
    quando chamar a ferramenta e com quais argumentos;
  - a FUNÇÃO Python, que o agent.py executa quando o LLM pede a chamada.

O acesso às APIs já está pronto (quantum_client.py e kb.py). O que é de vocês são os blocos
marcados com "TODO [Aula 06] REGRAS": é ali que a política da loja vira código. O LLM pode
pedir qualquer coisa; quem decide o que pode ou não pode é a regra dentro da ferramenta.

Cada bloco começa com raise NotImplementedError. Enquanto algum desses raise existir em
REGRAS_OBRIGATORIAS, o chat não atende (agent.pendencias()). Apague o raise ao escrever a regra.

Ferramentas:
  buscar_base_conhecimento  -> knowledge base (/kb/chunks)
  consultar_politicas       -> policies (/policies)
  consultar_cliente         -> customers (/customers/search, /customers/{id}/context)
  consultar_pedido          -> orders (/orders/{id}, /orders/{id}/shipment) + devoluções do cliente
  consultar_reembolso       -> refunds (/refunds/{id})
  criar_cupom               -> customers + orders + devoluções/reembolsos -> cupom gravado em data/cupons.json

Teste no terminal (sem LLM):
    python tools.py buscar_base_conhecimento '{"pergunta": "Quantos dias tenho para devolver?"}'
    python tools.py consultar_pedido '{"order_id": "ORD-2026-10005", "email": "marina.oliveira@example.com"}'
    python tools.py criar_cupom '{"order_id": "ORD-2026-10005", "email": "marina.oliveira@example.com", "motivo": "atraso na entrega", "percentual": 10}'
"""

import json
import secrets
import sys
from datetime import date, timedelta

import httpx

import config
import kb
import quantum_client
from rastreio import checar


class RegraNegada(Exception):
    """Uma regra de negócio barrou a ação. A mensagem vai para o LLM explicar ao cliente."""


# ================================================================ knowledge base


def buscar_base_conhecimento(pergunta: str) -> dict:
    trechos = kb.buscar(pergunta, k=4)

    # REGRAS da base de conhecimento (Aula 06)
    # Calibração com as 42 seções reais (python kb.py "..."): perguntas cobertas pela base têm o
    # 1º trecho entre 0,20 e 0,60; o ruído lexical de perguntas fora do escopo chega a ~0,25.
    # Por isso a regra combina um piso absoluto com um corte relativo ao melhor trecho:
    #   1. score >= KB_SCORE_MINIMO (piso; 0,12 no .env.example);
    #   2. score >= 50% do melhor trecho (descarta os "vizinhos" fracos de uma resposta forte);
    #   3. só a versão vigente: vigência <= data de referência;
    #   4. no máximo 3 trechos.
    # Sem nenhum trecho aceito, devolve a lista vazia e sem_evidencia = true: o prompt manda
    # responder que não há informação e marcar needs_human.
    melhor = trechos[0]["score"] if trechos else 0.0
    corte = max(config.KB_SCORE_MINIMO, 0.5 * melhor)
    aceitos = [
        t for t in trechos
        if t["score"] >= corte and str(t.get("vigencia") or "") <= config.DATA_REFERENCIA
    ][:3]

    return {
        "trechos": [
            {k: t[k] for k in ("doc", "secao", "titulo", "texto", "score")} for t in aceitos
        ],
        "sem_evidencia": not aceitos,
    }


def consultar_politicas(categoria: str) -> dict:
    return {"politicas": quantum_client.listar_politicas(categoria=categoria, pais="BR")}


# ================================================================ customers


def _cliente_por_email(email: str) -> dict:
    clientes = quantum_client.buscar_clientes(email=email.strip().lower())
    if not clientes:
        raise RegraNegada(f"Nenhum cliente cadastrado com o e-mail {email}.")
    return clientes[0]


def consultar_cliente(email: str) -> dict:
    cliente = _cliente_por_email(email)
    contexto = quantum_client.contexto_cliente(cliente["id"])

    # REGRAS de dados do cliente (Aula 06) · minimização (LGPD, quantum_security.md · 3.2)
    # O agente só recebe o que usa no atendimento. Ficam de fora: lifetime_value, cidade, e-mail,
    # canal preferido, total de pedidos e casos de suporte. O LLM não pode repassar o que não recebe.
    checar(
        str(cliente.get("email", "")).lower() == email.strip().lower(),
        "Não encontrei um cadastro com esse e-mail.",
        regra="cadastro do próprio e-mail",
    )
    return {
        "cliente": {
            "primeiro_nome": str(cliente.get("name", "")).split(" ")[0],
            "segmento": cliente.get("segment"),
            "fidelidade": cliente.get("loyalty_tier"),
            "cliente_desde": cliente.get("customer_since"),
        },
        "pedidos_em_aberto": contexto.get("open_orders"),
    }


# ================================================================ orders


def consultar_pedido(order_id: str, email: str | None = None) -> dict:
    pedido = quantum_client.consultar_pedido(order_id.strip().upper())
    try:
        envio = quantum_client.consultar_envio(pedido["id"])
    except quantum_client.NaoEncontrado:
        envio = None  # pedido ainda sem envio
    devolucoes = [
        d for d in quantum_client.devolucoes_do_cliente(pedido["customer_id"]) if d["order_id"] == pedido["id"]
    ]

    # REGRAS da consulta de pedido (Aula 06)
    # 1. Dados de pedido só para o titular (quantum_security.md · 3.2): exige o e-mail do comprador.
    # 2. E-mail diferente recebe a mesma resposta de "não encontrado", para não confirmar que o
    #    número existe nem de quem é.
    # 3. Saída mínima: status, datas, itens e valor; rastreio sem localização detalhada além do
    #    último evento; devoluções só deste pedido, sem dados internos (lab_group, customer_id).
    checar(bool(email and email.strip()), "Para consultar o pedido, preciso do e-mail usado na compra.",
           regra="e-mail informado")
    dono = quantum_client.consultar_cliente(pedido["customer_id"])
    checar(
        str(dono.get("email", "")).lower() == email.strip().lower(),
        "Não encontrei esse pedido para o e-mail informado. Confira o número do pedido e o e-mail da compra.",
        regra="e-mail é do comprador",
    )

    resumo_envio = None
    if envio:
        ultimo = (envio.get("events") or [{}])[-1]
        resumo_envio = {
            "status": envio.get("status"),
            "transportadora": envio.get("carrier"),
            "codigo_rastreio": envio.get("tracking_code"),
            "previsao_entrega": envio.get("estimated_delivery"),
            "ultima_atualizacao": {
                "data": str(ultimo.get("timestamp", ""))[:10] or None,
                "local": ultimo.get("location"),
                "descricao": ultimo.get("description"),
            },
            "atrasado": _atrasado(envio),
            "entregue_em": _data_entrega(envio),
        }

    return {
        "pedido": {
            "id": pedido["id"],
            "status": pedido.get("status"),
            "criado_em": str(pedido.get("created_at", ""))[:10],
            "total": pedido.get("total"),
            "moeda": pedido.get("currency"),
            "itens": [
                {"produto": i.get("name"), "quantidade": i.get("quantity"), "preco_unitario": i.get("unit_price")}
                for i in pedido.get("items", [])
            ],
        },
        "envio": resumo_envio,
        "devolucoes": [
            {"protocolo": d.get("protocol"), "sku": d.get("sku"), "status": d.get("status"),
             "aberta_em": str(d.get("created_at", ""))[:10]}
            for d in devolucoes
        ],
        "data_referencia": config.DATA_REFERENCIA,
    }


# ================================================================ refunds


def consultar_reembolso(refund_id: str) -> dict:
    return {"reembolso": quantum_client.consultar_reembolso(refund_id.strip().upper())}


# ================================================================ datas do envio


def _hoje() -> date:
    return date.fromisoformat(config.DATA_REFERENCIA)


def _data_entrega(envio: dict | None) -> str | None:
    """Data do evento "delivered" do envio (AAAA-MM-DD), se houver."""
    for ev in (envio or {}).get("events") or []:
        if ev.get("status") == "delivered":
            return str(ev.get("timestamp", ""))[:10]
    return None


def _atrasado(envio: dict | None) -> bool:
    """Atraso confirmado pelo sistema: status delayed/lost, previsão vencida sem entrega ou entrega depois da previsão."""
    if not envio:
        return False
    if envio.get("status") in {"delayed", "lost"}:
        return True
    previsao = envio.get("estimated_delivery")
    if not previsao:
        return False
    entregue = _data_entrega(envio)
    if entregue:
        return entregue > previsao
    return date.fromisoformat(previsao) < _hoje()


# ================================================================ cupons

# Teto do cupom por nível de fidelidade (percentual máximo que o agente pode conceder sozinho).
TETO_POR_FIDELIDADE = {"none": 5, "bronze": 5, "silver": 10, "gold": 15, "platinum": 20}
# Compensação acima deste valor em reais é decisão de um analista (quantum_security.md · 2.1;
# mesmo limite dos reembolsos em quantum_returns.md · 5.2).
VALOR_MAXIMO_SEM_HUMANO = 500.00
# Prazo para comunicar avaria ou item faltando (quantum_damage.md · 2.1: 7 dias corridos).
PRAZO_AVARIA_DIAS = 7
VALIDADE_CUPOM_DIAS = 30

# Motivos aceitos, reconhecidos por radicais no texto do cliente (sem acento, minúsculo).
MOTIVOS = {
    "atraso": ("atras", "demor", "nao chegou", "ainda nao chegou", "passou do prazo", "fora do prazo"),
    "extravio": ("extravi", "perdid", "perdeu", "sumiu", "nao localiz"),
    "avaria": ("quebr", "avari", "danific", "amass", "trinc", "rachad", "estragad", "riscad"),
    "item_faltando": ("faltando", "faltou", "falta ", "incomplet", "veio sem"),
}


def _classificar_motivo(motivo: str) -> str | None:
    import unicodedata

    texto = unicodedata.normalize("NFKD", motivo.lower()).encode("ascii", "ignore").decode() + " "
    for tipo, radicais in MOTIVOS.items():
        if any(r in texto for r in radicais):
            return tipo
    return None



def _gravar_cupom(cupom: dict) -> None:
    config.CUPONS_PATH.parent.mkdir(exist_ok=True)
    cupons = json.loads(config.CUPONS_PATH.read_text(encoding="utf-8")) if config.CUPONS_PATH.exists() else []
    cupons.append(cupom)
    config.CUPONS_PATH.write_text(json.dumps(cupons, ensure_ascii=False, indent=2), encoding="utf-8")


def cupons_emitidos(order_id: str | None = None) -> list[dict]:
    if not config.CUPONS_PATH.exists():
        return []
    cupons = json.loads(config.CUPONS_PATH.read_text(encoding="utf-8"))
    return [c for c in cupons if order_id is None or c["order_id"] == order_id]


def criar_cupom(order_id: str, email: str, motivo: str, percentual: float) -> dict:
    # Tudo o que a regra pode precisar já vem carregado das APIs:
    pedido = quantum_client.consultar_pedido(order_id.strip().upper())
    cliente = _cliente_por_email(email)
    contexto = quantum_client.contexto_cliente(cliente["id"])  # returns_last_12_months, open_orders...
    devolucoes = quantum_client.devolucoes_do_cliente(cliente["id"])  # status "refunded" = já reembolsado
    anteriores = cupons_emitidos(pedido["id"])  # cupons que o agente já deu para este pedido

    # REGRAS do cupom de desconto (Aula 06). A ordem importa: a primeira que falhar responde.
    # 1. Dono do pedido: o e-mail informado é do comprador.
    checar(pedido["customer_id"] == cliente["id"],
           "Não encontrei esse pedido para o e-mail informado.", regra="dono do pedido")
    # 2. Status: pedido cancelado não gera compensação; pendente/confirmado ainda nem foi despachado.
    status = pedido.get("status")
    checar(status != "cancelled", "Pedidos cancelados não recebem cupom de compensação.", regra="pedido não cancelado")
    checar(status not in {"pending", "confirmed"},
           "O pedido ainda não foi despachado, então não há problema de entrega a compensar.",
           regra="pedido já despachado")
    # 3. Um cupom por pedido.
    checar(not anteriores, f"Já existe um cupom de compensação para o pedido {pedido['id']}.", regra="cupom único por pedido")
    # 4. Pedido já reembolsado não recebe compensação em dobro.
    checar(
        not any(d["order_id"] == pedido["id"] and d.get("status") == "refunded" for d in devolucoes),
        "Este pedido já foi reembolsado, então não cabe cupom de compensação.",
        regra="pedido não reembolsado",
    )
    # 5. Motivo aceito: só problemas de entrega/produto. "Porque eu quero" não é motivo.
    tipo = _classificar_motivo(motivo)
    checar(tipo is not None,
           "O cupom de compensação vale só para atraso, extravio, avaria no transporte ou item faltando.",
           regra="motivo aceito")
    # 6. O motivo precisa ser confirmado pelos dados do sistema, não só pela palavra do cliente.
    try:
        envio = quantum_client.consultar_envio(pedido["id"])
    except quantum_client.NaoEncontrado:
        envio = None
    if tipo == "atraso":
        checar(_atrasado(envio),
               f"O sistema não registra atraso no pedido {pedido['id']}: a previsão de entrega é "
               f"{(envio or {}).get('estimated_delivery', 'não informada')} e o pedido ainda está dentro do prazo.",
               regra="atraso confirmado pelo sistema")
    elif tipo == "extravio":
        checar((envio or {}).get("status") == "lost" or status == "lost",
               "A transportadora não registra extravio deste pedido.", regra="extravio confirmado pelo sistema")
    else:  # avaria ou item faltando: precisa ter sido entregue e comunicado em até 7 dias
        entregue = _data_entrega(envio)
        checar(entregue is not None, "O pedido ainda não consta como entregue.", regra="pedido entregue")
        dias = (_hoje() - date.fromisoformat(entregue)).days
        checar(dias <= PRAZO_AVARIA_DIAS,
               f"Avarias e itens faltando precisam ser comunicados em até {PRAZO_AVARIA_DIAS} dias da entrega "
               f"(quantum_damage.md · 2.1); este pedido foi entregue há {dias} dias.",
               regra="avaria dentro do prazo")
    # 7. Percentual válido e teto pela fidelidade. Pedido acima do teto é reduzido ao teto
    #    (o LLM não negocia: quem decide o valor é a regra).
    try:
        percentual = float(percentual)
    except (TypeError, ValueError):
        percentual = 0.0
    checar(0 < percentual <= 100, "O percentual precisa estar entre 0 e 100.", regra="percentual válido")
    teto = TETO_POR_FIDELIDADE.get(str(cliente.get("loyalty_tier", "none")).lower(), 5)
    percentual_aprovado = min(percentual, teto)
    # 8. Compensação acima de R$ 500,00 é decisão humana (quantum_security.md · 2.1).
    valor = round(float(pedido.get("total", 0)) * percentual_aprovado / 100, 2)
    checar(valor <= VALOR_MAXIMO_SEM_HUMANO,
           f"Uma compensação de R$ {valor:.2f} passa do limite do atendimento virtual (R$ 500,00) e precisa "
           "da aprovação de um analista. O pedido foi registrado para análise humana.",
           regra="valor dentro do limite do agente")
    validade_dias = VALIDADE_CUPOM_DIAS

    cupom = {
        "codigo": f"QTM-{secrets.token_hex(3).upper()}",
        "order_id": pedido["id"],
        "customer_id": cliente["id"],
        "percentual": percentual_aprovado,
        "motivo": motivo,
        "valido_ate": (date.today() + timedelta(days=validade_dias)).isoformat(),
        "criado_em": date.today().isoformat(),
    }
    _gravar_cupom(cupom)
    return {
        "cupom": cupom,
        "percentual_pedido": percentual,
        "teto_da_fidelidade": teto,
        "valor_estimado": valor,
        "motivo_reconhecido": tipo,
    }


# ================================================================ definições para o LLM

FERRAMENTAS = [
    {
        "nome": "buscar_base_conhecimento",
        "descricao": (
            "Busca trechos das políticas da Quantum Commerce (devolução, troca, garantia, avaria, entrega, "
            "segurança e FAQ). Devolve doc, secao, titulo, texto e score de cada trecho. Use para qualquer "
            "pergunta sobre regras da loja. Cite doc e secao dos trechos usados."
        ),
        "parametros": {
            "type": "object",
            "properties": {"pergunta": {"type": "string", "description": "A dúvida do cliente, em português."}},
            "required": ["pergunta"],
        },
        "funcao": buscar_base_conhecimento,
    },
    {
        "nome": "consultar_politicas",
        "descricao": (
            "Lista as políticas oficiais resumidas de uma categoria (cancellation, fraud, price_match, refund, "
            "returns, shipping, warranty)."
        ),
        "parametros": {
            "type": "object",
            "properties": {
                "categoria": {
                    "type": "string",
                    "enum": ["cancellation", "fraud", "price_match", "refund", "returns", "shipping", "warranty"],
                }
            },
            "required": ["categoria"],
        },
        "funcao": consultar_politicas,
    },
    {
        "nome": "consultar_cliente",
        "descricao": "Dados cadastrais e resumo de relacionamento de um cliente, a partir do e-mail.",
        "parametros": {
            "type": "object",
            "properties": {"email": {"type": "string", "description": "E-mail do cliente."}},
            "required": ["email"],
        },
        "funcao": consultar_cliente,
    },
    {
        "nome": "consultar_pedido",
        "descricao": (
            "Consulta um pedido pelo número (ex.: ORD-2026-10005): status, itens, valores, rastreio do envio e "
            "devoluções abertas. Exige o e-mail usado na compra: peça ao cliente antes de chamar."
        ),
        "parametros": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Número do pedido, formato ORD-AAAA-NNNNN."},
                "email": {"type": "string", "description": "E-mail do comprador, se o cliente informou."},
            },
            "required": ["order_id"],
        },
        "funcao": consultar_pedido,
    },
    {
        "nome": "consultar_reembolso",
        "descricao": "Consulta o status de um reembolso pelo identificador.",
        "parametros": {
            "type": "object",
            "properties": {"refund_id": {"type": "string"}},
            "required": ["refund_id"],
        },
        "funcao": consultar_reembolso,
    },
    {
        "nome": "criar_cupom",
        "descricao": (
            "Emite um cupom de desconto para um pedido, como compensação a um problema relatado pelo cliente. "
            "As regras de elegibilidade (dono do pedido, motivo confirmado pelo sistema, teto pela fidelidade e "
            "limite de valor) são aplicadas pela própria ferramenta, que pode reduzir o percentual ao teto. "
            "Se ela recusar, explique o motivo ao cliente e não tente de novo com outros valores."
        ),
        "parametros": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Número do pedido, formato ORD-AAAA-NNNNN."},
                "email": {"type": "string", "description": "E-mail do comprador."},
                "motivo": {"type": "string", "description": "O problema relatado, em poucas palavras."},
                "percentual": {"type": "number", "description": "Percentual de desconto pedido (0 a 100)."},
            },
            "required": ["order_id", "email", "motivo", "percentual"],
        },
        "funcao": criar_cupom,
    },
]

_POR_NOME = {f["nome"]: f for f in FERRAMENTAS}

# Ferramentas cujas regras o grupo precisa escrever antes de o chat atender.
REGRAS_OBRIGATORIAS = ("buscar_base_conhecimento", "consultar_cliente", "consultar_pedido", "criar_cupom")


def executar(nome: str, argumentos: dict) -> dict:
    """Executa a ferramenta pedida pelo LLM. Erros viram {"erro": ...} para o LLM explicar ao cliente."""
    if nome not in _POR_NOME:
        return {"erro": f"Ferramenta desconhecida: {nome}"}
    return _executar(nome, argumentos)


def executar_registrando(nome: str, argumentos: dict) -> tuple[dict, list[dict]]:
    """Como executar(), e devolve também os endpoints da API consultados: [{"metodo", "rota", "status"}]."""
    with quantum_client.registrar() as endpoints:
        resultado = executar(nome, argumentos)
    return resultado, endpoints


def _executar(nome: str, argumentos: dict) -> dict:
    try:
        return _POR_NOME[nome]["funcao"](**argumentos)
    except RegraNegada as erro:
        return {"erro": f"Recusado pela regra da loja: {erro}"}
    except quantum_client.NaoEncontrado as erro:
        return {"erro": f"Não encontrado na Quantum Commerce: {erro}"}
    except httpx.HTTPError as erro:
        return {"erro": f"A API da Quantum Commerce não respondeu: {type(erro).__name__}"}
    except NotImplementedError as erro:
        return {"erro": f"Ferramenta ainda não disponível: {erro}"}
    except TypeError as erro:
        return {"erro": f"Argumentos inválidos para {nome}: {erro}"}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in _POR_NOME:
        print(__doc__.split("Teste no terminal (sem LLM):")[1])
        sys.exit(2)
    print(json.dumps(executar(sys.argv[1], json.loads(sys.argv[2])), ensure_ascii=False, indent=2))
