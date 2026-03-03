# pure-a2a

Sistema completo de agentes usando o protocolo **A2A (Agent-to-Agent)** do Google.

## Arquitetura

```
pure-a2a/
├── client/          # Chat CLI com OpenAI como orquestrador
└── server/          # Servidor A2A com agentes especialistas
```

### Fluxo

```
Usuário → [Chat CLI]
             → OpenAI GPT-4o (orquestrador)
                → discover_agents → GET /. well-known/agent.json
                → delegate_to_agent → POST / {tasks/send, skillId: "web-search"}
                                         → TaskManager (submitted → working → completed)
                                         → WebSearchAgent (DuckDuckGo + OpenAI)
                → Resultado sintetizado ao usuário
```

### Protocolo A2A Implementado

| Endpoint | Método | Descrição |
|---|---|---|
| `GET /.well-known/agent.json` | — | Agent Card |
| `POST /` | `tasks/send` | Cria/continua uma task |
| `POST /` | `tasks/get` | Consulta status da task |
| `POST /` | `tasks/cancel` | Cancela task |
| `POST /` | `tasks/sendSubscribe` | SSE streaming |

### Agentes

| Skill ID | Nome | Descrição |
|---|---|---|
| `web-search` | Web Search | Busca na web via DuckDuckGo + OpenAI |
| `code-assistant` | Code Assistant | Geração, análise e revisão de código |
| `data-analyst` | Data Analyst | Análise de dados e estatísticas |

---

## Configuração

```bash
# 1. Copie o .env e preencha
cp .env.example .env
# Edite .env e adicione sua OPENAI_API_KEY
```

## Executando

### Server (terminal 1)

```bash
cd server
pip install -r requirements.txt
cd ..
python -m uvicorn server.main:app --port 8000 --reload
```

### Client (terminal 2)

```bash
cd client
pip install -r requirements.txt
cd ..
python -m client.main
```

### Verificar Agent Card

```bash
curl http://localhost:8000/.well-known/agent.json | python -m json.tool
```

### Testar JSON-RPC direto

```bash
curl -X POST http://localhost:8000/ \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "id": "1",
    "method": "tasks/send",
    "params": {
      "skillId": "web-search",
      "message": {
        "role": "user",
        "parts": [{"type": "text", "text": "O que é o protocolo A2A?"}]
      }
    }
  }'
```

---

## Ciclo de vida de Tasks

```
submitted → working → completed
                    → failed
                    → input-required → working
                    → canceled
```
