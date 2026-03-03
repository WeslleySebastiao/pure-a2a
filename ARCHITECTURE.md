# pure-a2a — Arquitetura e Funcionamento

## O que é o protocolo A2A?

O **A2A (Agent-to-Agent)** é um protocolo aberto do Google que padroniza a comunicação entre agentes de IA. Em vez de cada sistema inventar sua própria forma de chamar outros agentes, o A2A define um contrato claro:

- Como um agente se **apresenta** (Agent Card)
- Como uma **tarefa** é criada, acompanhada e encerrada
- Como as **mensagens** são estruturadas (texto, arquivo, dados)
- Como os **resultados** são entregues (Artifacts)
- Como acompanhar o progresso em **tempo real** (SSE streaming)

Tudo isso via **JSON-RPC 2.0** sobre HTTP — simples, interoperável, sem SDK proprietário.

---

## Visão Geral do Sistema

```
┌─────────────────────────────────────────────────────────────────┐
│                         USUÁRIO                                  │
│                    (terminal / chat CLI)                         │
└─────────────────────────┬───────────────────────────────────────┘
                          │ digita mensagem
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    A2A CLIENT  (client/)                         │
│                                                                  │
│   ┌─────────────────────────────────────────────────────────┐   │
│   │              Orchestrator (GPT-4o)                      │   │
│   │                                                          │   │
│   │  "Preciso de informações atuais? → web-search"          │   │
│   │  "É um problema de código?       → code-assistant"      │   │
│   │  "É sobre dados/estatísticas?    → data-analyst"        │   │
│   └──────────────────────┬──────────────────────────────────┘   │
│                          │ tool calling (OpenAI function calls)   │
│   ┌──────────────────────▼──────────────────────────────────┐   │
│   │              A2AClient (HTTP)                            │   │
│   │   • GET /.well-known/agent.json  (discover)             │   │
│   │   • POST / tasks/send            (delegar)              │   │
│   │   • POST / tasks/get             (polling)              │   │
│   └──────────────────────────────────────────────────────────┘   │
└─────────────────────────┬───────────────────────────────────────┘
                          │ HTTP / JSON-RPC 2.0
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    A2A SERVER  (server/)                         │
│                                                                  │
│   ┌──────────────────────────────────────────────────────────┐  │
│   │  GET /.well-known/agent.json  →  Agent Card              │  │
│   │  POST /                       →  JSON-RPC Dispatcher     │  │
│   └──────────────────────┬───────────────────────────────────┘  │
│                          │                                        │
│   ┌──────────────────────▼───────────────────────────────────┐  │
│   │              Task Manager                                  │  │
│   │   submitted → working → completed / failed / canceled    │  │
│   └──────────────────────┬───────────────────────────────────┘  │
│                          │ despacha para o agente correto         │
│         ┌────────────────┼────────────────┐                      │
│         ▼                ▼                ▼                       │
│   ┌──────────┐   ┌──────────────┐  ┌───────────────┐           │
│   │web-search│   │code-assistant│  │ data-analyst  │           │
│   │DuckDuckGo│   │   GPT-4o     │  │   GPT-4o      │           │
│   │+ GPT-4o  │   │              │  │               │           │
│   └──────────┘   └──────────────┘  └───────────────┘           │
└─────────────────────────────────────────────────────────────────┘
```

---

## Componente 1 — A2A Client

O client é o ponto de entrada do usuário. Ele tem duas responsabilidades distintas:

### 1.1 Chat CLI (`client/main.py`)

Interface de terminal construída com `rich`. Lê input do usuário, chama o Orchestrator e renderiza a resposta em Markdown formatado.

```
╔═══════════════════════════════════════════════════╗
║           Pure A2A — Chat com Agentes             ║
╚═══════════════════════════════════════════════════╝

Você > Pesquise as novidades do Python 3.13
```

Comandos especiais: `sair`, `exit`, `reset` (limpa histórico de conversa).

---

### 1.2 Orchestrator (`client/orchestrator.py`)

O cérebro do client. É um agente **GPT-4o** com três tools disponíveis via function calling:

| Tool | O que faz |
|---|---|
| `discover_agents` | Chama `GET /.well-known/agent.json` e lista os agentes disponíveis |
| `delegate_to_agent` | Envia uma task para o servidor via `tasks/send` e aguarda o resultado |
| `get_task_status` | Consulta o estado atual de uma task pelo ID |

**Como o Orchestrator decide o que fazer:**

```
Mensagem do usuário
       │
       ▼
  GPT-4o analisa
       │
  ┌────┴─────────────────────────────────────────┐
  │  Precisa de agente?                           │
  │                                               │
  │  Sim → tool_call: delegate_to_agent           │
  │         skill_id: "web-search" /              │
  │                   "code-assistant" /          │
  │                   "data-analyst"              │
  │                                               │
  │  Não → responde diretamente                   │
  └───────────────────────────────────────────────┘
       │
       ▼
  Resultado do agente chega de volta
       │
       ▼
  GPT-4o sintetiza e formula a resposta final
```

O GPT-4o pode encadear múltiplos tool calls em uma só resposta. Exemplo: primeiro chama `discover_agents`, depois chama `delegate_to_agent` com a skill correta.

---

### 1.3 A2AClient (`client/a2a_client.py`)

HTTP client assíncrono (`httpx`) que implementa o protocolo A2A. Métodos disponíveis:

```python
# Descobre as capacidades do servidor
await client.get_agent_card()

# Cria uma task e retorna imediatamente (assíncrono)
task = await client.send_task(text="...", skill_id="web-search")

# Consulta o estado de uma task
task = await client.get_task(task_id)

# Aguarda a task completar (polling com intervalo de 0.5s)
final = await client.wait_for_task(task_id)

# Cancela uma task em andamento
task = await client.cancel_task(task_id)

# Streaming SSE — recebe atualizações em tempo real
async for task_update in client.stream_task(text="...", skill_id="web-search"):
    print(task_update.status.state)
```

---

## Componente 2 — A2A Server

O servidor expõe a API A2A e orquestra a execução dos agentes especialistas.

### 2.1 Endpoints

```
GET  /.well-known/agent.json   →  Agent Card (apresentação do servidor)
POST /                          →  JSON-RPC 2.0 dispatcher
```

O endpoint `POST /` aceita um único body JSON-RPC e roteia para o método correto.

---

### 2.2 Agent Card (`GET /.well-known/agent.json`)

Cada servidor A2A se apresenta com um Agent Card — um JSON que descreve tudo que ele sabe fazer:

```json
{
  "name": "Pure A2A Server",
  "description": "Servidor A2A com agentes especialistas...",
  "url": "http://localhost:8000",
  "version": "1.0.0",
  "capabilities": {
    "streaming": true,
    "pushNotifications": false,
    "stateTransitionHistory": true
  },
  "skills": [
    {
      "id": "web-search",
      "name": "Web Search",
      "description": "Busca informações na web em tempo real...",
      "tags": ["search", "web", "research", "news"],
      "examples": ["Pesquise sobre as novidades do Python 3.13", "..."]
    },
    {
      "id": "code-assistant",
      "name": "Code Assistant",
      "description": "Especialista em programação...",
      "tags": ["code", "programming", "debug", "review"]
    },
    {
      "id": "data-analyst",
      "name": "Data Analyst",
      "description": "Especialista em análise de dados...",
      "tags": ["data", "analytics", "statistics", "insights"]
    }
  ]
}
```

O client descobre os agentes disponíveis lendo esse JSON — sem necessidade de configuração manual.

---

### 2.3 JSON-RPC Dispatcher (`server/core/jsonrpc.py`)

Toda comunicação com o servidor usa **JSON-RPC 2.0**. Uma request tem sempre este formato:

```json
{
  "jsonrpc": "2.0",
  "id": "uuid-da-request",
  "method": "tasks/send",
  "params": { ... }
}
```

O dispatcher valida o formato, encontra o handler do método e retorna:

```json
{
  "jsonrpc": "2.0",
  "id": "uuid-da-request",
  "result": { ... }
}
```

Ou em caso de erro:

```json
{
  "jsonrpc": "2.0",
  "id": "uuid-da-request",
  "error": {
    "code": -32001,
    "message": "Task not found"
  }
}
```

Métodos suportados e seus códigos de erro:

| Método | Descrição | Erro específico |
|---|---|---|
| `tasks/send` | Cria ou continua uma task | `-32602` params inválidos |
| `tasks/get` | Consulta estado da task | `-32001` task não encontrada |
| `tasks/cancel` | Cancela uma task | `-32002` task não cancelável |
| `tasks/sendSubscribe` | SSE streaming | — (resposta em stream) |

---

### 2.4 Task Manager (`server/core/task_manager.py`)

Gerencia o ciclo de vida de todas as tasks em memória com `asyncio.Lock` para segurança concorrente.

**Máquina de estados:**

```
                     ┌──────────┐
               ┌────►│ CANCELED │
               │     └──────────┘
               │
  ┌───────────┐│    ┌─────────┐    ┌───────────────┐    ┌───────────┐
  │ SUBMITTED ├┼───►│ WORKING ├───►│ INPUT-REQUIRED├───►│  WORKING  │
  └───────────┘│    └────┬────┘    └───────────────┘    └─────┬─────┘
               │         │                                      │
               │    ┌────▼────┐    ┌────────┐                  │
               │    │COMPLETED│    │ FAILED │◄─────────────────┘
               │    └─────────┘    └────────┘
               │         ▲              ▲
               └─────────┴──────────────┘
                   (WORKING pode ir para qualquer estado terminal)
```

Transições inválidas lançam `InvalidStateTransitionError`. Isso garante que uma task não pode, por exemplo, ir de `completed` para `working`.

---

### 2.5 Modelos A2A (`server/core/models.py`)

Os dados trafegam em estruturas Pydantic v2 que refletem exatamente a spec do protocolo A2A.

**Hierarquia de dados:**

```
Task
├── id: str
├── sessionId: str | None          ← agrupa tasks de uma mesma conversa
├── status: TaskStatus
│   ├── state: TaskState           ← submitted | working | completed | ...
│   ├── message: Message | None    ← última mensagem do agente
│   └── timestamp: str
├── artifacts: list[Artifact]      ← resultados produzidos
│   └── Artifact
│       ├── name: str
│       ├── parts: list[Part]
│       └── index: int
└── history: list[Message]         ← histórico completo de mensagens
    └── Message
        ├── role: "user" | "agent"
        └── parts: list[Part]
            ├── TextPart  → { type: "text", text: "..." }
            ├── FilePart  → { type: "file", file: { name, mimeType, bytes } }
            └── DataPart  → { type: "data", data: { ... } }
```

**Por que Parts são uma lista?** Uma mensagem pode combinar texto + arquivo + dados estruturados em uma só resposta. Exemplo: um agente de análise pode retornar um texto explicativo (`TextPart`) junto com um CSV (`FilePart`) e métricas em JSON (`DataPart`).

---

### 2.6 Agentes Especialistas

Todos os agentes herdam de `BaseAgent` e implementam o método `process()` como um **async generator** — ele emite `TaskUpdate`s conforme processa.

```python
class BaseAgent(ABC):
    skill_id: str           # identificador único: "web-search"
    skill_name: str         # nome legível: "Web Search"
    skill_description: str  # descrição para o Agent Card
    skill_tags: list[str]
    skill_examples: list[str]

    @abstractmethod
    async def process(task, message) -> AsyncGenerator[TaskUpdate, None]:
        ...
```

#### Web Search Agent (`web-search`)

Usa **DuckDuckGo** (via `duckduckgo-search`) + **GPT-4o-mini** com tool calling:

```
Mensagem do usuário
       │
       ▼
  GPT-4o-mini  ──────────────────┐
       │                          │ decide buscar
       │ (finish_reason = stop)   │
       │                          ▼
  Resposta final           web_search(query="...")
       │                          │
       ▼                          ▼
  Artifact criado          DuckDuckGo retorna
  (search-result)          até 5 resultados
                                  │
                                  └──► GPT-4o-mini recebe e sintetiza
```

O loop continua até `finish_reason` ser `stop` (sem mais tool calls). O GPT decide quantas buscas precisa fazer.

#### Code Assistant Agent (`code-assistant`)

Usa **GPT-4o** direto, sem tools externas. Constrói o histórico completo da task para suportar conversas multi-turn (o usuário pode fazer follow-up questions sobre o mesmo código).

#### Data Analyst Agent (`data-analyst`)

Idêntico ao Code Assistant em estrutura, mas com system prompt especializado em análise de dados. Pode gerar código pandas/SQL, interpretar datasets colados no chat e sugerir visualizações.

---

## Fluxo Completo — Passo a Passo

Exemplo: usuário pergunta *"Pesquise as novidades do Python 3.13"*

```
[00.000s] Usuário digita a mensagem no chat CLI

[00.001s] Orchestrator adiciona msg ao histórico e chama GPT-4o
          → GPT-4o decide: precisa de web-search
          → finish_reason = "tool_calls"
          → tool: delegate_to_agent(skill_id="web-search", task="...")

[00.050s] Orchestrator._handle_tool_call("delegate_to_agent", ...)

[00.051s] A2AClient.send_task(text="...", skill_id="web-search")
          → POST http://localhost:8000/
            {
              "jsonrpc": "2.0",
              "method": "tasks/send",
              "params": {
                "skillId": "web-search",
                "message": { "role": "user", "parts": [{"type": "text", "text": "..."}] }
              }
            }

[00.060s] Server recebe request
          → JSONRPCDispatcher despacha para handle_tasks_send()
          → TaskManager.create_task() → Task(id="f3a1b2c8", state=SUBMITTED)
          → Agente selecionado: WebSearchAgent
          → asyncio.create_task(_run_agent(...))  ← background, não bloqueia
          → Retorna Task imediatamente (state=SUBMITTED)

[00.070s] Client recebe Task(id="f3a1b2c8", state=SUBMITTED)
          → Inicia polling: A2AClient.wait_for_task("f3a1b2c8")

[00.070s] Server (background): _run_agent() inicia
          → TaskManager.update_status(WORKING)
          → WebSearchAgent.process() começa

[00.080s] WebSearchAgent chama GPT-4o-mini
          → GPT decide buscar: tool_call: web_search(query="Python 3.13 new features")
          → _do_search("Python 3.13 new features", max_results=5)
          → DuckDuckGo retorna 5 resultados

[00.800s] GPT-4o-mini sintetiza os resultados
          → finish_reason = "stop"
          → Artifact criado: { name: "search-result", parts: [TextPart(text="...")] }

[00.810s] TaskManager.add_artifact(...)
          → TaskManager.update_status(COMPLETED)

[00.500s] Client polling (0.5s interval) detecta state=WORKING → loga
[01.000s] Client polling detecta state=COMPLETED
          → wait_for_task() retorna Task final
          → Extrai texto do Artifact

[01.001s] Resultado volta para o Orchestrator como tool result
          → GPT-4o recebe o resultado e formula resposta final
          → finish_reason = "stop"

[01.050s] Resposta final exibida no chat em Markdown
```

---

## Comunicação em Tempo Real (SSE)

Além do modo polling, o servidor suporta **Server-Sent Events** via `tasks/sendSubscribe`.

```
Client                              Server
  │                                   │
  │  POST / tasks/sendSubscribe        │
  │──────────────────────────────────►│
  │                                   │ cria Task
  │                                   │ inicia agente (background)
  │◄──────────────────────────────────│ HTTP 200 + Content-Type: text/event-stream
  │                                   │
  │  data: {"status":{"state":"submitted",...}}
  │◄─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─│
  │                                   │
  │  data: {"status":{"state":"working",...}}
  │◄─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─│
  │                                   │
  │  data: {"status":{"state":"completed",...},"artifacts":[...]}
  │◄─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─│
  │                                   │
  │  data: [DONE]                     │
  │◄─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─│
  │                                   │ stream encerrado
```

O server faz polling interno da task (a cada 0.5s) e envia um evento SSE sempre que o estado muda.

---

## Sistema de Logs

Ambos os componentes usam `logging` + `RichHandler` para logs coloridos e estruturados no terminal.

**Convenção de ícones:**

| Ícone | Significado |
|---|---|
| `→` | Requisição saindo |
| `←` | Resposta chegando |
| `📥` | Task criada |
| `⚙️` | Task em processamento |
| `✅` | Sucesso / conclusão |
| `❌` | Falha |
| `🔍` | Busca DuckDuckGo |
| `🔧` | Tool call (function calling) |
| `🤖` | Chamada ao OpenAI |
| `📡` | SSE streaming |
| `⏳` | Aguardando (polling) |
| `💬` | Mensagem do usuário |
| `🚫` | Cancelamento |
| `⚠` | Warning |
| `💥` | Erro crítico |

**Níveis:**
- `INFO` — fluxo normal (criação de tasks, transições, resultados)
- `DEBUG` — detalhes internos (iterações de loop, chamadas OpenAI)
- `WARNING` — situações inesperadas mas recuperáveis (skill não encontrada, fallback usado)
- `ERROR` / `EXCEPTION` — falhas com traceback

---

## Estrutura de Arquivos

```
pure-a2a/
├── client/
│   ├── main.py           Chat CLI (rich, asyncio)
│   ├── orchestrator.py   GPT-4o + tool calling → A2A
│   ├── a2a_client.py     HTTP client A2A (httpx, JSON-RPC 2.0)
│   ├── models.py         Modelos Pydantic (espelho do server)
│   ├── logger.py         RichHandler setup
│   └── requirements.txt
│
├── server/
│   ├── main.py           FastAPI app (endpoints, SSE, background tasks)
│   ├── agent_registry.py Singleton com todos os agentes + Agent Card
│   ├── core/
│   │   ├── models.py     Modelos A2A (Task, Message, Part, Artifact, AgentCard)
│   │   ├── task_manager.py  Estado das tasks (asyncio.Lock, state machine)
│   │   ├── jsonrpc.py    Dispatcher JSON-RPC 2.0
│   │   └── logger.py     RichHandler setup
│   └── agents/
│       ├── base_agent.py    ABC BaseAgent + TaskUpdate
│       ├── web_search.py    DuckDuckGo + GPT-4o-mini (tool calling)
│       ├── code_assistant.py  GPT-4o (multi-turn)
│       └── data_analyst.py    GPT-4o (multi-turn)
│
├── .env.example
├── README.md       Guia de instalação e comandos
└── ARCHITECTURE.md  Este documento
```

---

## Conceitos-Chave do A2A Usados

| Conceito | Onde | Como |
|---|---|---|
| **Agent Card** | `GET /.well-known/agent.json` | Auto-descoberta de capacidades |
| **Task** | `TaskManager` | Unidade central de trabalho com estado |
| **Message + Parts** | `models.py` | Mensagens multi-formato (text/file/data) |
| **Artifact** | Resultado das tasks | Output tipado produzido pelo agente |
| **JSON-RPC 2.0** | `jsonrpc.py` | Protocolo de transporte padrão |
| **SSE Streaming** | `tasks/sendSubscribe` | Atualizações em tempo real |
| **State Machine** | `task_manager.py` | Transições validadas e auditadas |
| **Skill Routing** | `skillId` no params | Client escolhe o agente pelo ID |
| **Multi-turn** | `sessionId` + `history` | Contexto preservado entre mensagens |
