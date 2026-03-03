"""
Code Assistant Agent — Especialista em análise, geração e revisão de código.
"""
from __future__ import annotations

import os
from typing import AsyncGenerator

from openai import AsyncOpenAI

from ..core.logger import get_logger
from ..core.models import Artifact, Message, Task, TaskState, TextPart
from .base_agent import BaseAgent, TaskUpdate

log = get_logger("agents.code_assistant")

SYSTEM_PROMPT = """Você é um agente especialista em programação e desenvolvimento de software.

Suas capacidades incluem:
- Gerar código limpo, eficiente e bem documentado
- Analisar e revisar código existente (bugs, segurança, performance)
- Explicar conceitos de programação de forma clara
- Sugerir refatorações e melhorias
- Escrever testes unitários
- Depurar problemas e encontrar erros

Diretrizes:
- Sempre explique o raciocínio por trás do código
- Use as melhores práticas da linguagem em questão
- Aponte potenciais problemas de segurança quando relevante
- Formate o código com blocos markdown adequados
- Responda em português do Brasil, mas mantenha nomes de código em inglês
"""


class CodeAssistantAgent(BaseAgent):
    skill_id = "code-assistant"
    skill_name = "Code Assistant"
    skill_description = (
        "Especialista em programação: gera, analisa, revisa e explica código. "
        "Suporta todas as linguagens populares (Python, JavaScript, TypeScript, "
        "Java, Go, Rust, SQL e mais)."
    )
    skill_tags = ["code", "programming", "debug", "review", "refactor"]
    skill_examples = [
        "Gere uma função Python para validar CPF",
        "Revise esse código e encontre bugs: ...",
        "Explique como funciona async/await em Python",
        "Escreva testes unitários para essa classe",
    ]

    def __init__(self) -> None:
        self._client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        return self._client

    async def process(
        self,
        task: Task,
        message: Message,
    ) -> AsyncGenerator[TaskUpdate, None]:
        user_text = " ".join(
            p.text for p in message.parts if hasattr(p, "text")
        )
        log.info(
            "💻 CodeAssistant iniciado  [dim]id=%s  query=%r[/dim]",
            task.id[:8],
            user_text[:80],
        )

        yield TaskUpdate(state=TaskState.WORKING)

        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]

        history_len = len(task.history) - 1
        for hist_msg in task.history[:-1]:
            role = hist_msg.role
            content = " ".join(
                p.text for p in hist_msg.parts if hasattr(p, "text")
            )
            if content:
                messages.append({"role": role, "content": content})

        messages.append({"role": "user", "content": user_text})

        log.debug(
            "🤖 OpenAI call  [dim]id=%s  model=gpt-4o  history=%d msgs[/dim]",
            task.id[:8],
            history_len,
        )

        response = await self._get_client().chat.completions.create(
            model="gpt-4o",
            messages=messages,
        )

        final_text = response.choices[0].message.content or ""
        log.info(
            "✅ CodeAssistant concluído  [dim]id=%s  chars=%d[/dim]",
            task.id[:8],
            len(final_text),
        )

        artifact = Artifact(
            name="code-response",
            description="Resposta do agente de código",
            parts=[TextPart(text=final_text)],
        )

        yield TaskUpdate(
            state=TaskState.COMPLETED,
            artifact=artifact,
        )
