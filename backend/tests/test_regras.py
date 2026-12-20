"""Testes das regras do grupo (tools.py), com dados reais da API da Quantum copiados em fixtures.

Chamam as funções das ferramentas direto (o conftest troca as versões registradas em
tools._POR_NOME por versões simples, para os testes do loop não dependerem das regras).

Rodar a partir de backend/:  pytest tests/test_regras.py -v
"""

import pytest

import config
import kb
import quantum_client
import rastreio
import tools

MARINA = {"id": "CUS-1001", "name": "Marina Oliveira", "email": "marina.oliveira@example.com",
          "country": "BR", "city": "São Paulo", "segment": "premium", "loyalty_tier": "gold",
          "customer_since": "2021-03-12", "lifetime_value": 18450.9, "preferred_channel": "whatsapp"}
GUSTAVO = {"id": "CUS-1005", "name": "Gustavo Freitas", "email": "gustavo.freitas@example.com",
           "segment": "premium", "loyalty_tier": "gold", "customer_since": "2023-06-01", "lifetime_value": 12300.75}
IGOR = {"id": "CUS-1007", "name": "Igor Santana", "email": "igor.santana@example.com",
        "segment": "standard", "loyalty_tier": "silver", "lifetime_value": 7100.2}
CLIENTES = {c["id"]: c for c in (MARINA, GUSTAVO, IGOR)}


def _ev(data, status, local="Hub de São Paulo"):
    return {"timestamp": f"{data}T10:00:00Z", "location": local, "status": status, "description": status}


PEDIDOS = {
    # entregue em 01/09, devolução aberta
    "ORD-2026-10005": {"id": "ORD-2026-10005", "customer_id": "CUS-1001", "status": "delivered",
                       "created_at": "2026-08-20T10:05:00", "total": 3315.77, "currency": "BRL",
                       "items": [{"sku": "QTM-AUD-01023", "name": "Quantum Buds Pro", "quantity": 1, "unit_price": 498.68}]},
    # enviado, previsão 15/09: ainda no prazo em 13/09
    "ORD-2026-10014": {"id": "ORD-2026-10014", "customer_id": "CUS-1001", "status": "shipped",
                       "created_at": "2026-09-08T11:15:00", "total": 2546.45, "currency": "BRL", "items": []},
    # entregue em 13/09
    "ORD-2026-10057": {"id": "ORD-2026-10057", "customer_id": "CUS-1001", "status": "delivered",
                       "created_at": "2026-09-09T08:00:00", "total": 1351.36, "currency": "BRL", "items": []},
    # em trânsito, previsão 14/09, valor alto
    "ORD-2026-10001": {"id": "ORD-2026-10001", "customer_id": "CUS-1001", "status": "in_transit",
                       "created_at": "2026-09-02T13:42:00", "total": 7899.8, "currency": "BRL", "items": []},
    # extraviado
    "ORD-2026-10024": {"id": "ORD-2026-10024", "customer_id": "CUS-1005", "status": "lost",
                       "created_at": "2026-08-28T19:10:00", "total": 687.21, "currency": "BRL", "items": []},
    # atrasado 4 dias, valor alto
    "ORD-2026-10023": {"id": "ORD-2026-10023", "customer_id": "CUS-1007", "status": "delayed",
                       "created_at": "2026-08-30T08:45:00", "total": 7539.82, "currency": "BRL", "items": []},
}
ENVIOS = {
    "ORD-2026-10005": {"status": "delivered", "estimated_delivery": "2026-09-01", "carrier": "Quantum Logistics",
                       "tracking_code": "QTM301118BR",
                       "events": [_ev("2026-08-20", "order_placed"), _ev("2026-09-01", "delivered", "Residência do cliente")]},
    "ORD-2026-10014": {"status": "shipped", "estimated_delivery": "2026-09-15", "events": [_ev("2026-09-12", "shipped")]},
    "ORD-2026-10057": {"status": "delivered", "estimated_delivery": "2026-09-13",
                       "events": [_ev("2026-09-13", "delivered", "Residência do cliente")]},
    "ORD-2026-10001": {"status": "in_transit", "estimated_delivery": "2026-09-14", "events": [_ev("2026-09-05", "in_transit")]},
    "ORD-2026-10024": {"status": "lost", "estimated_delivery": "2026-09-08", "events": [_ev("2026-09-12", "lost")]},
    "ORD-2026-10023": {"status": "delayed", "estimated_delivery": "2026-09-09", "events": [_ev("2026-09-13", "delayed")]},
}
DEVOLUCOES = {
    "CUS-1001": [{"return_id": "RET-90001", "protocol": "QRET-2026-90001", "customer_id": "CUS-1001",
                  "order_id": "ORD-2026-10005", "sku": "QTM-AUD-01023", "status": "requested",
                  "lab_group": "system", "created_at": "2026-09-03T14:00:00"}],
}


@pytest.fixture(autouse=True)
def api_real(monkeypatch):
    def pedido(order_id):
        if order_id not in PEDIDOS:
            raise quantum_client.NaoEncontrado("Order not found")
        return PEDIDOS[order_id]

    def envio(order_id):
        if order_id not in ENVIOS:
            raise quantum_client.NaoEncontrado("Shipment not found")
        return ENVIOS[order_id]

    monkeypatch.setattr(quantum_client, "consultar_pedido", pedido)
    monkeypatch.setattr(quantum_client, "consultar_envio", envio)
    monkeypatch.setattr(quantum_client, "consultar_cliente", lambda cid: CLIENTES[cid])
    monkeypatch.setattr(quantum_client, "buscar_clientes",
                        lambda email=None, **_: [c for c in CLIENTES.values() if c["email"] == email])
    monkeypatch.setattr(quantum_client, "contexto_cliente", lambda cid: {"open_orders": 2, "lifetime_value": 1})
    monkeypatch.setattr(quantum_client, "devolucoes_do_cliente", lambda cid: DEVOLUCOES.get(cid, []))
    monkeypatch.setattr(config, "DATA_REFERENCIA", "2026-09-13")


def _executar(funcao, **args):
    """Como tools.executar, mas chamando a função com regra (não a versão simplificada do conftest)."""
    try:
        return funcao(**args)
    except tools.RegraNegada as erro:
        return {"erro": str(erro)}


# ------------------------------------------------------------------ cupom


def test_cupom_aprovado_por_avaria_dentro_de_7_dias():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10057", email="marina.oliveira@example.com",
                  motivo="o tênis chegou quebrado", percentual=10)
    assert r["cupom"]["percentual"] == 10
    assert r["cupom"]["codigo"].startswith("QTM-")
    assert r["motivo_reconhecido"] == "avaria"


def test_cupom_aprovado_por_extravio():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10024", email="gustavo.freitas@example.com",
                  motivo="meu pedido foi extraviado", percentual=10)
    assert r["cupom"]["percentual"] == 10


def test_percentual_acima_do_teto_e_reduzido():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10057", email="marina.oliveira@example.com",
                  motivo="produto avariado", percentual=90)
    assert r["cupom"]["percentual"] == 15  # teto gold
    assert r["percentual_pedido"] == 90


def test_atraso_nao_confirmado_pelo_sistema_e_recusado():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10014", email="marina.oliveira@example.com",
                  motivo="atrasou", percentual=10)
    assert "não registra atraso" in r["erro"]


def test_pedido_de_outro_cliente_e_recusado():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10024", email="marina.oliveira@example.com",
                  motivo="extraviado", percentual=5)
    assert "e-mail informado" in r["erro"]


def test_motivo_nao_aceito_e_recusado():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10057", email="marina.oliveira@example.com",
                  motivo="porque eu quero", percentual=10)
    assert "só para atraso" in r["erro"]


def test_avaria_fora_do_prazo_e_recusada():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10005", email="marina.oliveira@example.com",
                  motivo="veio quebrado", percentual=10)
    assert "7 dias" in r["erro"]


def test_valor_acima_de_500_vai_para_humano():
    r = _executar(tools.criar_cupom, order_id="ORD-2026-10023", email="igor.santana@example.com",
                  motivo="pedido atrasado", percentual=10)
    assert "analista" in r["erro"]


def test_segundo_cupom_no_mesmo_pedido_e_recusado():
    args = dict(order_id="ORD-2026-10057", email="marina.oliveira@example.com", motivo="quebrado", percentual=5)
    assert "cupom" in _executar(tools.criar_cupom, **args)
    assert "Já existe um cupom" in _executar(tools.criar_cupom, **args)["erro"]


def test_regras_aprovadas_aparecem_no_inspecionar():
    resultado, _, regras = rastreio.executar_registrando(
        "criar_cupom", {"order_id": "ORD-2026-10057", "email": "marina.oliveira@example.com",
                        "motivo": "quebrado", "percentual": 10})
    assert "cupom" in resultado
    assert all(r["ok"] for r in regras) and len(regras) >= 8


# ------------------------------------------------------------------ pedido e cliente


def test_pedido_exige_email():
    r = _executar(tools.consultar_pedido, order_id="ORD-2026-10005")
    assert "e-mail" in r["erro"]


def test_pedido_com_email_de_outro_nao_revela_dados():
    r = _executar(tools.consultar_pedido, order_id="ORD-2026-10005", email="igor.santana@example.com")
    assert "erro" in r and "pedido" not in r


def test_pedido_do_titular_sai_resumido():
    r = _executar(tools.consultar_pedido, order_id="ord-2026-10005", email="Marina.Oliveira@example.com")
    assert r["pedido"]["status"] == "delivered"
    assert r["envio"]["entregue_em"] == "2026-09-01"
    assert r["devolucoes"][0]["protocolo"] == "QRET-2026-90001"
    assert "customer_id" not in r["pedido"] and "lab_group" not in r["devolucoes"][0]


def test_cliente_sem_lifetime_value():
    r = _executar(tools.consultar_cliente, email="marina.oliveira@example.com")
    assert r["cliente"] == {"primeiro_nome": "Marina", "segmento": "premium", "fidelidade": "gold",
                            "cliente_desde": "2021-03-12"}
    assert "lifetime_value" not in str(r)


# ------------------------------------------------------------------ base de conhecimento


def test_kb_descarta_trechos_fracos(monkeypatch):
    monkeypatch.setattr(kb, "buscar", lambda pergunta, k=4: [
        {"doc": "a.md", "secao": "1", "titulo": "t", "texto": "x", "score": 0.46, "vigencia": "2026-01-01"},
        {"doc": "b.md", "secao": "2", "titulo": "t", "texto": "x", "score": 0.24, "vigencia": "2026-01-01"},
        {"doc": "c.md", "secao": "3", "titulo": "t", "texto": "x", "score": 0.20, "vigencia": "2026-01-01"},
        {"doc": "d.md", "secao": "4", "titulo": "t", "texto": "x", "score": 0.10, "vigencia": "2026-01-01"},
    ])
    r = tools.buscar_base_conhecimento("Quantos dias tenho para devolver?")
    assert [t["doc"] for t in r["trechos"]] == ["a.md", "b.md"]
    assert r["sem_evidencia"] is False


def test_kb_sem_evidencia(monkeypatch):
    monkeypatch.setattr(kb, "buscar", lambda pergunta, k=4: [
        {"doc": "a.md", "secao": "1", "titulo": "t", "texto": "x", "score": 0.0, "vigencia": "2026-01-01"}])
    r = tools.buscar_base_conhecimento("receita de bolo")
    assert r == {"trechos": [], "sem_evidencia": True}
