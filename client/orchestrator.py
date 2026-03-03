"""
Orchestrator — GPT-4o com tool calling para descobrir e invocar agentes A2A.
"""
from __future__ import annotations

import json
import os
import time
from typing import AsyncGenerator

from openai import AsyncOpenAI

from .a2a_client import A2AClient, A2AError
from .logger import get_logger
from .models import AgentCard

log = get_logger("orchestrator")

SYSTEM_PROMPT = """Você é um assistente inteligente com acesso a agentes especialistas via protocolo A2A.

Você tem 3 ferramentas disponíveis:
1. `discover_agents` — Descobre quais agentes especialistas estão disponíveis no servidor A2A
2. `delegate_to_agent` — Envia uma tarefa para um agente especialista e aguarda o resultado
3. `get_task_status` — Verifica o status de uma task em andamento

Quando usar cada agente:
- **web-search**: Quando precisar de informações atuais, notícias, documentação online ou qualquer coisa que exija busca na internet
- **code-assistant**: Quando precisar gerar, analisar, revisar ou depurar código
- **data-analyst**: Quando precisar analisar dados, calcular estatísticas ou gerar insights a partir de dados

Diretrizes:
- Sempre que a pergunta do usuário se beneficiar de um agente especialista, use-o
- Combine resultados de múltiplos agentes quando necessário
- Sintetize as respostas dos agentes de forma clara e útil
- Se um agente falhar, informe o usuário e tente uma abordagem alternativa
- Responda sempre em português do Brasil
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "discover_agents",
            "description": "Descobre os agentes especialistas disponíveis no servidor A2A, suas capacidades e como usá-los.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delegate_to_agent",
            "description": "Envia uma tarefa para um agente especialista via protocolo A2A e aguarda o resultado.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill_id": {
                        "type": "string",
                        "description": "ID do skill/agente: 'web-search', 'code-assistant' ou 'data-analyst'",
                        "enum": ["web-search", "code-assistant", "data-analyst"],
                    },
                    "task": {
                        "type": "string",
                        "description": "A tarefa ou pergunta a ser enviada ao agente especialista",
                    },
                    "session_id": {
                        "type": "string",
                        "description": "ID de sessão para manter contexto multi-turn (opcional)",
                    },
                },
                "required": ["skill_id", "task"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_task_status",
            "description": "Verifica o status atual de uma task A2A pelo seu ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {
                        "type": "string",
                        "description": "ID da task a ser consultada",
                    }
                },
                "required": ["task_id"],
            },
        },
    },
]


class Orchestrator:
    def __init__(self, server_url: str) -> None:
        self._openai = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        self._server_url = server_url
        self._conversation: list[dict] = []
        self._agent_card: AgentCard | None = None
        log.info("🚀 Orchestrator iniciado  [dim]server=%s[/dim]", server_url)

    async def _discover_agents(self) -> str:
        log.info("🔎 discover_agents → %s", self._server_url)
        async with A2AClient(self._server_url) as client:
            card = await client.get_agent_card()
            self._agent_card = card

        log.info(
            "🔎 Agent Card recebido  [dim]name=%r  skills=%s[/dim]",
            card.name,
            [s.id for s in card.skills],
        )

        skills_info = []
        for skill in card.skills:
            examples = "\n    ".join(f"- {e}" for e in skill.examples[:3])
            skills_info.append(
                f"Skill ID: {skill.id}\n"
                f"  Nome: {skill.name}\n"
                f"  Descrição: {skill.description}\n"
                f"  Tags: {', '.join(skill.tags)}\n"
                f"  Exemplos:\n    {examples}"
            )

        return (
            f"Servidor A2A: {card.name} ({card.url})\n"
            f"Versão: {card.version}\n"
            f"Streaming: {card.capabilities.streaming}\n\n"
            f"Agentes disponíveis:\n\n" + "\n\n".join(skills_info)
        )

    async def _delegate_to_agent(
        self, skill_id: str, task: str, session_id: str | None = None
    ) -> str:
        log.info(
            "🤖 delegate_to_agent  [dim]skill=%s  task=%r[/dim]",
            skill_id,
            task[:60],
        )
        start = time.monotonic()

        async with A2AClient(self._server_url) as client:
            sent_task = await client.send_task(
                text=task,
                skill_id=skill_id,
                session_id=session_id,
            )
            final_task = await client.wait_for_task(sent_task.id)

        elapsed = time.monotonic() - start
        state = final_task.status.state.value
        log.info(
            "🤖 Delegação concluída  [dim]skill=%s  state=%s  %.2fs[/dim]",
            skill_id,
            state,
            elapsed,
        )

        if state == "completed":
            results = []
            for artifact in final_task.artifacts:
                for part in artifact.parts:
                    if hasattr(part, "text"):
                        results.append(part.text)
            return "\n\n".join(results) if results else "Task concluída sem conteúdo."

        if state == "failed":
            msg = ""
            if final_task.status.message:
                for part in final_task.status.message.parts:
                    if hasattr(part, "text"):
                        msg += part.text
            log.warning("Agente '%s' falhou: %s", skill_id, msg or "erro desconhecido")
            return f"Agente falhou: {msg or 'erro desconhecido'}"

        if state == "input-required":
            msg = ""
            if final_task.status.message:
                for part in final_task.status.message.parts:
                    if hasattr(part, "text"):
                        msg += part.text
            return f"Agente precisa de mais informações: {msg}"

        return f"Task no estado: {state}"

    async def _get_task_status(self, task_id: str) -> str:
        log.info("🔍 get_task_status  [dim]id=%s[/dim]", task_id[:8])
        async with A2AClient(self._server_url) as client:
            task = await client.get_task(task_id)

        state = task.status.state.value
        log.info(
            "🔍 Status  [dim]id=%s  state=%s  artifacts=%d[/dim]",
            task_id[:8],
            state,
            len(task.artifacts),
        )
        return (
            f"Task ID: {task.id}\n"
            f"Estado: {state}\n"
            f"Artifacts: {len(task.artifacts)}\n"
            f"Histórico: {len(task.history)} mensagens"
        )

    async def _handle_tool_call(self, name: str, arguments: str) -> str:
        args = json.loads(arguments)
        log.info(
            "🔧 Tool call  [dim]tool=%s  args=%s[/dim]",
            name,
            str(args)[:80],
        )
        try:
            if name == "discover_agents":
                return await self._discover_agents()
            elif name == "delegate_to_agent":
                return await self._delegate_to_agent(
                    skill_id=args["skill_id"],
                    task=args["task"],
                    session_id=args.get("session_id"),
                )
            elif name == "get_task_status":
                return await self._get_task_status(args["task_id"])
            else:
                log.warning("Tool desconhecida: %s", name)
                return f"Tool '{name}' desconhecida"
        except A2AError as exc:
            log.error("Erro A2A [%d]: %s", exc.code, exc)
            return f"Erro A2A [{exc.code}]: {exc}"
        except Exception as exc:
            log.exception("Erro ao executar tool '%s': %s", name, exc)
            return f"Erro ao executar '{name}': {exc}"

    async def chat(self, user_message: str) -> AsyncGenerator[str, None]:
        """
        Processa mensagem do usuário com suporte a tool calling.
        Yields chunks de texto para streaming no chat.
        """
        log.info(
            "💬 Chat  [dim]msg=%r  history=%d msgs[/dim]",
            user_message[:60],
            len(self._conversation),
        )
        self._conversation.append({"role": "user", "content": user_message})
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + self._conversation

        iteration = 0
        while True:
            iteration += 1
            log.debug(
                "🤖 OpenAI call  [dim]model=gpt-4o  iter=%d  msgs=%d[/dim]",
                iteration,
                len(messages),
            )
            response = await self._openai.chat.completions.create(
                model="gpt-4o",
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
            )

            choice = response.choices[0]
            log.debug(
                "🤖 OpenAI response  [dim]finish=%s  iter=%d[/dim]",
                choice.finish_reason,
                iteration,
            )

            if choice.finish_reason == "tool_calls":
                tool_calls = choice.message.tool_calls
                log.info(
                    "🔧 Tool calls  [dim]count=%d  tools=%s[/dim]",
                    len(tool_calls),
                    [tc.function.name for tc in tool_calls],
                )
                messages.append(choice.message)

                tool_results = []
                for tc in tool_calls:
                    result = await self._handle_tool_call(
                        tc.function.name, tc.function.arguments
                    )
                    tool_results.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result,
                    })

                messages.extend(tool_results)

            else:
                final_content = choice.message.content or ""
                log.info(
                    "✅ Resposta final  [dim]chars=%d  iters=%d[/dim]",
                    len(final_content),
                    iteration,
                )
                self._conversation.append(
                    {"role": "assistant", "content": final_content}
                )
                yield final_content
                break

    def reset_conversation(self) -> None:
        log.info("🔄 Conversa resetada  [dim]msgs=%d[/dim]", len(self._conversation))
        self._conversation.clear()
