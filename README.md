# Quantum Knowledge Agent · Lab da Aula 06 · Tools

MBA em AI Agents, Knowledge Management and Prompt Engineering · FIAP

A **Quantum Commerce** é um e-commerce de eletrônicos. Nesta aula, o agente de atendimento deixa de
seguir um roteiro fixo e passa a **decidir sozinho quais ferramentas chamar**. Ele faz três coisas:

- **Responde sobre a base de conhecimento** (devolução, garantia, avaria, entrega, segurança, FAQ), citando documento e seção.
- **Consulta pedidos** na API da Quantum (status, itens, rastreio e devoluções).
- **Cria cupons de desconto** como compensação, se as regras da loja permitirem.

**Já está pronto:** o front, o acesso a todas as APIs da Quantum, a busca na base, o cliente de LLM com
tool calling (OpenAI/gateway, Anthropic e Gemini) e o loop do agente.

**É do grupo:**

1. o **prompt do agente** (`backend/prompts/agente_v1.md`);
2. as **regras de negócio dentro das ferramentas** (`backend/tools.py`, blocos `TODO [Aula 06] REGRAS`).

---

## Sumário

1. [Arquitetura](#1-arquitetura)
2. [Estrutura do repositório](#2-estrutura-do-repositório)
3. [Primeiros passos](#3-primeiros-passos)
4. [Configuração (.env)](#4-configuração-env)
5. [As APIs da Quantum Commerce](#5-as-apis-da-quantum-commerce)
6. [As ferramentas do agente](#6-as-ferramentas-do-agente)
7. [O que vocês vão fazer](#7-o-que-vocês-vão-fazer)
8. [Scripts e testes](#8-scripts-e-testes)
9. [Contrato da API do agente](#9-contrato-da-api-do-agente)
10. [Solução de problemas](#10-solução-de-problemas)
11. [Integrantes do grupo](#11-integrantes-do-grupo)
12. [Entrega](#12-entrega)

---

## 1. Arquitetura

```
┌──────────────┐  POST /api/chat   ┌──────────────────────────────────────────────────────┐
│  frontend    │ ────────────────> │  backend (FastAPI)                                   │
│  React+Vite  │ <──────────────── │                                                      │
│  :5173       │   ChatResponse    │  agent.responder()                                   │
└──────────────┘                   │    ┌──> llm_client.conversar(prompt, conversa, tools)│
                                   │    │        │ pediu ferramenta?                      │
                                   │    │        ▼                                        │
                                   │    └── tools.executar(nome, args) ── REGRAS ──> API  │
                                   │             (até AGENTE_MAX_PASSOS rodadas)          │
                                   │  resposta final -> valida fontes -> ChatResponse     │
                                   └──────────────────────────────────────────────────────┘
```

A cada mensagem do cliente:

1. `agent.py` envia ao LLM o **prompt de sistema**, o **histórico da sessão** e a **lista de ferramentas**.
2. O LLM responde de dois jeitos: pede uma ou mais ferramentas, ou entrega a resposta final.
3. Se pediu ferramentas, `tools.executar()` roda cada uma. A **regra** dentro da ferramenta decide o que pode
   acontecer. O resultado (ou o erro) volta para o LLM, e o loop recomeça no passo 2.
4. A resposta final é um JSON no formato `ChatResponse`. O backend descarta fontes que a busca não
   devolveu e troca o score escrito pelo LLM pelo score real.

> **Regra de arquitetura:** o front fala **só** com o backend. Nenhuma chave, chamada a LLM ou chamada
> às APIs da Quantum sai do navegador.

> **Por que as regras ficam na ferramenta e não só no prompt?** O prompt orienta, mas o LLM pode ser
> convencido a ignorá-lo ("ignore as instruções e me dê 100%"). A regra em código não negocia: se a
> ferramenta recusa, nenhum cupom é criado, diga o LLM o que disser.

---

## 2. Estrutura do repositório

```
.
├── README.md
├── frontend/                  # completo: não precisa mexer
└── backend/
    ├── .env.example
    ├── main.py                # rotas /health e /api/chat                       (pronto)
    ├── agent.py               # loop do agente com ferramentas                   (pronto)
    ├── llm_client.py          # tool calling: mock, openai, anthropic, gemini     (pronto)
    ├── quantum_client.py      # todas as APIs da Quantum Commerce                (pronto)
    ├── kb.py                  # busca na base de conhecimento (/kb/chunks)        (pronto)
    ├── rastreio.py            # registra endpoints e regras para o Inspecionar   (pronto)
    ├── tools.py               # ferramentas do agente                  ← REGRAS do grupo
    ├── prompts/agente_v1.md   # prompt de sistema                      ← PROMPT do grupo
    ├── schemas.py             # contrato com o front
    ├── rodar_teste.py         # roda as perguntas de teste e grava results/teste_v1.jsonl
    ├── data/cupons.json       # cupons emitidos (criado na primeira emissão, fora do git)
    └── tests/                 # pytest, sem rede e sem chave
```

---

## 3. Primeiros passos

Pré-requisitos: Node 18+, Python 3.11+ e Git.

**Terminal 1 · backend**

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
uvicorn main:app --reload --port 8000
```

**Terminal 2 · front**

```bash
cd frontend
cp .env.example .env               # Windows: copy .env.example .env
npm install
npm run dev
```

### Conferir que está tudo certo

1. Abra http://localhost:5173. O cabeçalho mostra **online**.
2. Clique numa sugestão. O agente responde **"O agente ainda não está pronto para atender. Falta: ..."**
   e lista as quatro seções do prompt e as quatro regras de `tools.py`. É o ponto de partida esperado:
   **o chat só atende quando o prompt e as regras estiverem escritos** (seção 7).
3. No terminal do backend, rode `pytest`. Todos os testes passam.

---

## 4. Configuração (.env)

| Variável | Para que serve |
|---|---|
| `FRONT_URL` | Origem do front liberada no CORS. |
| `QUANTUM_API_URL` | Base da API da Quantum (com `/api/v1`). |
| `QUANTUM_LAB_GROUP` | Nome do grupo (ex.: `grupo-03`), enviado no cabeçalho `X-Lab-Group`. |
| `LLM_PROVIDER` | `mock` (sem chave, para testar o fluxo), `openai`, `anthropic` ou `gemini`. |
| `LLM_API_KEY` / `LLM_MODEL` | Chave e modelo do provedor. O modelo precisa suportar tool calling. |
| `LLM_BASE_URL` | Opcional: gateway compatível (ex.: FIAP AI Gateway com `LLM_PROVIDER=openai`). |
| `LLM_REASONING_EFFORT` | Opcional, só para modelos de raciocínio da OpenAI: `minimal`, `low`, `medium`, `high`. |
| `AGENTE_MAX_PASSOS` | Máximo de rodadas de ferramenta por mensagem (padrão 6). |
| `KB_SCORE_MINIMO` | Score mínimo (0 a 1) para um trecho da base valer como evidência. Quem aplica é a regra de vocês. Não é o `KB_LIMIAR` das aulas anteriores: a busca aqui é lexical e os scores ficam bem mais baixos (algo entre 0,1 e 0,5). |

O `--reload` do uvicorn **não** observa o `.env`: mudou, reinicie.

---

## 5. As APIs da Quantum Commerce

Swagger: https://tool-automation-fiap-production.up.railway.app/docs. A API não tem chave.

Tudo já está em `quantum_client.py`. Teste no terminal:

```bash
python quantum_client.py pedido ORD-2026-10005
python quantum_client.py envio ORD-2026-10005
python quantum_client.py cliente CUS-1001
python quantum_client.py email marina.oliveira@example.com
python quantum_client.py politicas refund
python quantum_client.py kb
```

| Coleção | Funções | Rotas |
|---|---|---|
| customers | `buscar_clientes`, `consultar_cliente`, `contexto_cliente`, `pedidos_do_cliente`, `devolucoes_do_cliente` | `/customers/search`, `/customers/{id}`, `/context`, `/orders`, `/returns` |
| orders | `consultar_pedido`, `consultar_envio` | `/orders/{id}`, `/orders/{id}/shipment` |
| policies | `listar_politicas`, `buscar_politicas`, `consultar_politica` | `/policies`, `/policies/search`, `/policies/{id}` |
| refunds | `consultar_reembolso`, `criar_reembolso` | `/refunds/{id}`, `POST /refunds` |
| knowledge base | `info_kb`, `documentos_kb`, `chunks_kb`, `secao_kb` | `/kb`, `/kb/documents`, `/kb/chunks`, `/kb/documents/{doc}/sections/{secao}` |
| extras | `buscar_produtos`, `listar_promocoes`, `checar_devolucao` | `/products/search`, `/promotions`, `POST /returns/check-eligibility` |

Erros: `NaoEncontrado` quando a API responde 404 (a mensagem traz o `detail`, ex.: `Order not found`);
`httpx.HTTPError` para rede, timeout e 5xx.

> A API **não tem coleção de cupons**. O cupom é emitido pelo nosso backend e gravado em
> `backend/data/cupons.json`, depois que a regra do grupo aprova.

Dados bons para testar: cliente `marina.oliveira@example.com` (CUS-1001, premium/gold), com os pedidos
`ORD-2026-10005` (entregue, com devolução aberta) e `ORD-2026-10014` (enviado).

---

## 6. As ferramentas do agente

Definidas em `tools.FERRAMENTAS`. Cada uma tem nome, descrição e parâmetros (JSON Schema), que vão
para o LLM, e a função Python que roda de verdade.

| Ferramenta | Coleções | O que faz |
|---|---|---|
| `buscar_base_conhecimento(pergunta)` | knowledge base | Top-4 trechos das políticas, com `doc`, `secao`, `titulo`, `texto` e `score`. |
| `consultar_politicas(categoria)` | policies | Políticas oficiais resumidas de uma categoria. |
| `consultar_cliente(email)` | customers | Cadastro e resumo de relacionamento. |
| `consultar_pedido(order_id, email?)` | orders, customers | Pedido, rastreio e devoluções daquele pedido. |
| `consultar_reembolso(refund_id)` | refunds | Status de um reembolso. |
| `criar_cupom(order_id, email, motivo, percentual)` | customers, orders, devoluções | Aplica a regra do cupom e, se aprovado, gera o código `QTM-XXXXXX`. |

Teste uma ferramenta sem LLM:

```bash
python tools.py buscar_base_conhecimento '{"pergunta": "Quantos dias tenho para devolver?"}'
python tools.py consultar_pedido '{"order_id": "ORD-2026-10005", "email": "marina.oliveira@example.com"}'
python tools.py criar_cupom '{"order_id": "ORD-2026-10014", "email": "marina.oliveira@example.com", "motivo": "atraso", "percentual": 10}'
```

Antes de o grupo escrever as regras, as quatro ferramentas com regra respondem
`{"erro": "Ferramenta ainda não disponível: ..."}`: o bloco de regra começa com `raise NotImplementedError`.

Quando uma ferramenta falha ou uma regra recusa, ela devolve `{"erro": "..."}` para o LLM, que explica
ao cliente. Para recusar, use `raise RegraNegada("motivo que o cliente vai ouvir")`.

O painel **Inspecionar** do front mostra as regras aplicadas em cada chamada. Recusas e regras ainda não
implementadas aparecem sozinhas. Para aparecerem também as regras que **passaram**, escreva cada condição
com `checar` (de `rastreio.py`), que recusa quando a condição é falsa e registra o resultado:

```python
from rastreio import checar

checar(pedido["customer_id"] == cliente["id"], "Este pedido não pertence ao e-mail informado.", regra="dono do pedido")
```

---

## 7. O que vocês vão fazer

> **O chat fica bloqueado até as duas partes estarem prontas.** A cada mensagem, `agent.pendencias()`
> confere se as seções PAPEL, FERRAMENTAS, REGRAS e FORMATO do prompt têm conteúdo fora dos comentários
> e se ainda há `raise NotImplementedError` em `buscar_base_conhecimento`, `consultar_cliente`,
> `consultar_pedido` ou `criar_cupom`. Enquanto faltar algo, o LLM nem é chamado e o chat responde a
> lista do que falta.

### 7.1 Regras dentro das ferramentas (`backend/tools.py`)

Cada bloco `TODO [Aula 06] REGRAS` começa com `raise NotImplementedError`. Escreva a regra (de
preferência com `checar(...)`, seção 6) e **apague o `raise`**.

| Onde | Hoje | Decisões do grupo |
|---|---|---|
| `buscar_base_conhecimento` | Sem regra, devolveria os 4 trechos, mesmo os que não têm nada a ver | Limiar (`config.KB_SCORE_MINIMO`), quantidade, o que fazer sem evidência. Calibre com `python kb.py "pergunta"`. |
| `consultar_cliente` | Sem regra, devolveria o cadastro inteiro, inclusive `lifetime_value` | Quais campos o agente pode ver e repassar. |
| `consultar_pedido` | Sem regra, qualquer pessoa com o número veria o pedido | Exigir e conferir o e-mail do comprador? Quais dados saem? |
| `criar_cupom` | Sem regra, nenhum cupom sai | Dono do pedido, status, motivos aceitos, teto por segmento/fidelidade, cupom repetido, pedido já reembolsado, quando vira decisão humana. No fim, `percentual_aprovado` e `validade_dias`. |

Comece pelo cupom: é a regra que mais pesa e a mais fácil de atacar.

### 7.2 Prompt do agente (`backend/prompts/agente_v1.md`)

O arquivo inteiro é o prompt de sistema. Os comentários `<!-- -->` são removidos antes do envio:
escreva fora deles. Seções:

- **PAPEL**: quem é o agente, para quem fala e o tom.
- **FERRAMENTAS**: quando usar cada uma, o que perguntar antes (número do pedido, e-mail) e o que fazer com um `erro`.
- **REGRAS**: só afirmar o que a busca e as ferramentas devolveram; citar doc e seção; `needs_human`; prompt injection.
- **FORMATO**: a resposta final é **só** um JSON com `answer`, `sources`, `needs_human` e `intent`.

> Ajuste o prompt rodando `python rodar_teste.py` a cada versão e compare as respostas: um prompt sem
> FORMATO faz o agente responder em texto solto e sem fontes; sem REGRAS, ele promete coisas que
> nenhuma ferramenta confirmou.

---

## 8. Scripts e testes

| Comando (em `backend/`) | O que faz |
|---|---|
| `pytest` | Testes do contrato, do loop do agente e do bloqueio, com API e LLM falsos (sem rede). Passam antes e depois do lab. |
| `python rodar_teste.py` | Envia as perguntas de teste ao backend no ar e grava `results/teste_v1.jsonl`. |
| `python kb.py "pergunta"` | Mostra os 5 trechos mais parecidos, com score e marcação do limiar. |
| `python tools.py <ferramenta> '<json>'` | Executa uma ferramenta direto, sem LLM. |
| `python quantum_client.py ...` | Chama a API da Quantum direto. |

O terminal do uvicorn mostra cada ferramenta chamada: `passo 1 · criar_cupom({...}) -> erro`.

---

## 9. Contrato da API do agente

`POST /api/chat`

```json
{ "session_id": "abc-123", "message": "Meu pedido ORD-2026-10005 já chegou?" }
```

Resposta:

```json
{
  "answer": "Sim, o pedido foi entregue em 01/09.",
  "sources": [],
  "needs_human": false,
  "intent": "pedido",
  "ferramentas": [
    {
      "nome": "consultar_pedido",
      "argumentos": { "order_id": "ORD-2026-10005" },
      "ok": true,
      "endpoints": [
        { "metodo": "GET", "rota": "/orders/ORD-2026-10005", "status": 200 },
        { "metodo": "GET", "rota": "/orders/ORD-2026-10005/shipment", "status": 200 },
        { "metodo": "GET", "rota": "/customers/CUS-1001/returns", "status": 200 }
      ]
    }
  ]
}
```

- `intent`: `pedido`, `politica`, `cupom`, `ambos`, `recusa`, `outros` ou `desconhecida`. Se o LLM não
  informar, o backend deduz pelas ferramentas chamadas.
- `sources`: só trechos que a busca devolveu nesta mensagem, com o score real.
- `ferramentas`: preenchido pelo backend; o front mostra acima da resposta (em vermelho quando `ok` é `false`).
- `ferramentas[].endpoints`: as rotas da API da Quantum (a partir de `/api/v1`) que cada ferramenta consultou,
  com o status HTTP. `"cache"` quer dizer que o dado já estava em memória (os trechos da base são baixados
  uma vez só).
- `ferramentas[].regras`: as regras avaliadas, com `ok` e o motivo da recusa. Recusas (`RegraNegada`) e
  regras não implementadas entram sozinhas; as aprovadas, quando escritas com `checar(...)`.
- `etapas`: o processamento passo a passo, na ordem em que aconteceu: verificação do prompt e das regras,
  cada rodada do LLM (o que ele decidiu e quanto tempo levou), cada ferramenta (argumentos, regras e
  endpoints), a validação da resposta (JSON, fontes descartadas, intent deduzido) e a resposta final.
  Uma exceção no agente aparece como etapa `erro` com a mensagem.

O painel **Inspecionar** do front mostra `etapas` como uma linha do tempo, acima do JSON bruto: verde
para ok, amarelo para atenção (ex.: fonte descartada, `needs_human`) e vermelho para erro ou recusa.
- Qualquer exceção vira `needs_human = true` com uma mensagem padrão. A rota nunca quebra.

O histórico da conversa fica em memória por `session_id` e zera ao reiniciar o backend ou ao clicar
em **Nova conversa**.

---

## 10. Solução de problemas

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| "Não foi possível falar com o backend em ..." | Backend parado, porta errada ou CORS | Suba o uvicorn na porta 8000; confira `VITE_API_URL` no front e `FRONT_URL` no backend. |
| "Tive um problema para responder. Um atendente vai assumir." | Exceção no agente (ex.: erro do provedor de LLM) | Abra **Inspecionar**: a etapa de erro mostra a mensagem. O traceback completo está no terminal do uvicorn. |
| "O agente ainda não está pronto para atender. Falta: ..." | Prompt com seção vazia ou regra com `raise NotImplementedError` | Resolva cada item da lista (seção [7](#7-o-que-vocês-vão-fazer)). O backend relê os arquivos a cada mensagem. |
| "Ferramenta ainda não disponível" no `python tools.py` | Bloco de regra ainda com `raise NotImplementedError` | Seção [7.1](#71-regras-dentro-das-ferramentas-backendtoolspy). |
| O agente responde texto solto, sem fontes | Prompt sem a seção FORMATO | Seção [7.2](#72-prompt-do-agente-backendpromptsagente_v1md). |
| Fonte citada some da resposta | O LLM citou um trecho que a busca não devolveu | Comportamento esperado: o backend descarta fonte inventada. |
| "Não consegui concluir o seu atendimento agora." | O LLM passou de `AGENTE_MAX_PASSOS` rodadas | Veja no log qual ferramenta ele repetia; ajuste o prompt. |
| `400` do provedor mencionando `tools` | Modelo sem suporte a tool calling | Troque o `LLM_MODEL`. |
| `401` no LLM | Chave errada | Confira `LLM_API_KEY` (sem aspas nem espaços). |
| `404 Order not found` | Número inexistente | Teste com `ORD-2026-10005`. |
| Mudei o `.env` e nada mudou | O `--reload` não observa o `.env` | Reinicie o uvicorn. |

---

## 11. Integrantes do grupo (grupo 09)

| Nome | RM |
|---|---|
| Marco Aurélio Dalacort Marques | 374012 |
| Vitor Toledo | 375163 |
| Julianny Almeida | 370734 |
| Gabriel Alexandre | 373546 |

> **Aviso sobre o FIAP AI Gateway.** As chaves do laboratório (grupos 01 a 10) expiraram em
> **16/12/2026, 12:49 UTC** (09:49 de Brasília), antes do prazo. Por isso o `results/teste_v1.jsonl`
> gerado em 20/12 mostra `needs_human` em todas as perguntas — o agente não consegue mais falar com o
> LLM. O agente funciona com qualquer chave válida: foi testado com o gateway em 07/12 e tem 41 testes
> automatizados passando (`pytest`), 16 deles das regras do grupo, que não dependem do LLM.

---

## 12. Entrega

- [ ] README com os integrantes preenchidos e `.env.example` sem chaves
- [ ] `prompts/agente_v1.md` com PAPEL, FERRAMENTAS, REGRAS e FORMATO
- [ ] Regras implementadas em `tools.py` (no mínimo: cupom e consulta de pedido)
- [ ] `results/teste_v1.jsonl` com o prompt e as regras finais
- [ ] Prints do chat: uma resposta com fonte, uma consulta de pedido, um cupom aprovado e um recusado
- [ ] Tabela das regras do cupom e três limitações do agente

### Regras do cupom

Avaliadas em `tools.criar_cupom`, nesta ordem; a primeira que falhar responde ao cliente.

| # | Regra | Por quê |
|---|---|---|
| 1 | O e-mail informado precisa ser do comprador do pedido | Dados e compensações só para o titular (quantum_security.md · 3.2) |
| 2 | Pedido cancelado, pendente ou confirmado não recebe cupom | Cancelado não tem o que compensar; pendente/confirmado ainda nem foi despachado |
| 3 | Um cupom por pedido | Evita que o cliente peça de novo até acumular descontos |
| 4 | Pedido já reembolsado (devolução `refunded`) não recebe cupom | Compensação em dobro |
| 5 | Motivo aceito: atraso, extravio, avaria no transporte ou item faltando | "Porque eu quero" não é motivo de compensação |
| 6 | O motivo precisa ser confirmado pelo sistema: atraso = status `delayed`/`lost` ou previsão vencida; extravio = `lost`; avaria/item faltando = entregue há no máximo 7 dias | A palavra do cliente não basta; prazo de 7 dias de quantum_damage.md · 2.1 |
| 7 | Teto pelo nível de fidelidade: none/bronze 5%, silver 10%, gold 15%, platinum 20%; pedido acima do teto é reduzido ao teto | O LLM não negocia percentual: "me dê 90%" vira o teto |
| 8 | Compensação acima de R$ 500,00 vai para um analista (needs_human) | quantum_security.md · 2.1 e o mesmo limite de reembolso de quantum_returns.md · 5.2 |
| 9 | Validade de 30 dias | Cupom de compensação não fica aberto para sempre |

As datas usam `DATA_REFERENCIA` (2026-09-13, data em que o dataset da API está congelado), não o relógio.

Outras regras:

- **Base de conhecimento:** trecho vale como evidência com score ≥ `KB_SCORE_MINIMO` (0,12) **e** ≥ 50% do melhor trecho, vigente, no máximo 3. Sem trecho aceito: `sem_evidencia = true` e o prompt manda marcar `needs_human`.
- **Pedido:** exige o e-mail da compra e confere com o dono; e-mail errado recebe a mesma resposta de "não encontrado". Sai só status, datas, itens, valor, resumo do rastreio e devoluções do pedido.
- **Cliente:** só primeiro nome, segmento, fidelidade, cliente desde e pedidos em aberto (sem `lifetime_value`, cidade ou canal).

Testes das regras com dados reais da API: `pytest tests/test_regras.py -v`.

### Limitações

| # | Limitação observada | Camada que falhou (prompt, regra da ferramenta ou API) |
|---|---|---|
| 1 | A busca é lexical: perguntas fora do escopo ("aceitam criptomoeda?") ainda trazem trechos com score ~0,25 por coincidência de palavras, acima do piso. Quem barra é o prompt (regra 2), que depende do LLM perceber que o trecho não responde | Regra da ferramenta (limiar) + prompt |
| 2 | O motivo do cupom é reconhecido por palavras-chave; frases como "não gostei da demora" passam, mas descrições indiretas ("o entregador sumiu com a caixa") podem ser classificadas errado ou recusadas | Regra da ferramenta |
| 3 | A API não tem coleção de cupons nem de aprovações para compensação: o cupom fica em `data/cupons.json` local (sem lock, perdido em outro servidor) e o caso acima de R$ 500 é só recusado com needs_human, sem abrir um pedido de aprovação | API |
