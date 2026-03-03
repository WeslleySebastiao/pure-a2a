"""
Web Search Agent — Busca informações na web usando DuckDuckGo + OpenAI.
"""
from __future__ import annotations

import json
import os
from typing import AsyncGenerator

from duckduckgo_search import DDGS
from openai import AsyncOpenAI

from ..core.logger import get_logger
from ..core.models import Artifact, Message, Task, TaskState, TextPart
from .base_agent import BaseAgent, TaskUpdate

log = get_logger("agents.web_search")

SYSTEM_PROMPT = """Você é um agente especialista em busca de informações na web.

Você recebe consultas em linguagem natural, usa a ferramenta de busca para encontrar
informações relevantes e responde de forma clara, organizada e com as fontes citadas.

Sempre:
- Faça buscas focadas e relevantes
- Sintetize as informações de múltiplas fontes
- Cite as URLs das fontes encontradas
- Responda em português do Brasil
"""

SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": "Busca informações na web usando DuckDuckGo",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Consulta de busca em inglês ou português",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Número máximo de resultados (padrão: 5)",
                    "default": 5,
                },
            },
            "required": ["query"],
        },
    },
}


def _do_search(query: str, max_results: int = 5) -> list[dict]:
    log.info("🔍 DuckDuckGo search  [dim]q=%r  max=%d[/dim]", query, max_results)
    with DDGS() as ddgs:
        results = list(ddgs.text(query, max_results=max_results))
    log.info("🔍 Resultados recebidos  [dim]q=%r  count=%d[/dim]", query, len(results))
    return results


class WebSearchAgent(BaseAgent):
    skill_id = "web-search"
    skill_name = "Web Search"
    skill_description = (
        "Busca informações na web em tempo real. "
        "Ideal para notícias recentes, documentação, artigos e qualquer "
        "informação que precise ser consultada online."
    )
    skill_tags = ["search", "web", "research", "news"]
    skill_examples = [
        "Pesquise sobre as novidades do Python 3.13",
        "O que aconteceu no mundo hoje?",
        "Quais são os melhores frameworks para FastAPI?",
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
            "🌐 WebSearch iniciado  [dim]id=%s  query=%r[/dim]",
            task.id[:8],
            user_text[:80],
        )

        yield TaskUpdate(state=TaskState.WORKING)

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ]

        iteration = 0
        while True:
            iteration += 1
            log.debug(
                "🤖 OpenAI call  [dim]id=%s  model=gpt-4o-mini  iter=%d[/dim]",
                task.id[:8],
                iteration,
            )
            response = await self._get_client().chat.completions.create(
                model="gpt-4o-mini",
                messages=messages,
                tools=[SEARCH_TOOL],
                tool_choice="auto",
            )

            choice = response.choices[0]
            log.debug(
                "🤖 OpenAI response  [dim]id=%s  finish=%s[/dim]",
                task.id[:8],
                choice.finish_reason,
            )

            if choice.finish_reason == "tool_calls":
                tool_calls = choice.message.tool_calls
                messages.append(choice.message)

                for tc in tool_calls:
                    args = json.loads(tc.function.arguments)
                    log.info(
                        "🔧 Tool call  [dim]id=%s  tool=web_search  q=%r[/dim]",
                        task.id[:8],
                        args.get("query", ""),
                    )
                    results = _do_search(
                        args["query"], args.get("max_results", 5)
                    )
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(results, ensure_ascii=False),
                    })
            else:
                final_text = choice.message.content or ""
                log.info(
                    "✅ WebSearch concluído  [dim]id=%s  chars=%d[/dim]",
                    task.id[:8],
                    len(final_text),
                )
                artifact = Artifact(
                    name="search-result",
                    description="Resultado da busca web",
                    parts=[TextPart(text=final_text)],
                )
                yield TaskUpdate(
                    state=TaskState.COMPLETED,
                    artifact=artifact,
                )
                break
