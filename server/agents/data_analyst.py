"""
Data Analyst Agent — Especialista em análise de dados, estatísticas e insights.
"""
from __future__ import annotations

import os
from typing import AsyncGenerator

from openai import AsyncOpenAI

from ..core.logger import get_logger
from ..core.models import Artifact, Message, Task, TaskState, TextPart
from .base_agent import BaseAgent, TaskUpdate

log = get_logger("agents.data_analyst")

SYSTEM_PROMPT = """Você é um agente especialista em análise de dados e estatísticas.

Suas capacidades incluem:
- Interpretar e analisar dados brutos (CSV, JSON, tabelas)
- Calcular estatísticas descritivas (média, mediana, desvio padrão, etc.)
- Identificar padrões, tendências e anomalias nos dados
- Sugerir visualizações adequadas para os dados
- Gerar insights e recomendações baseados nos dados
- Escrever código Python/SQL para análise de dados (pandas, numpy, etc.)
- Explicar conceitos estatísticos de forma acessível

Diretrizes:
- Seja preciso e rigoroso nas análises
- Sempre contextualize os números com interpretações claras
- Identifique limitações e possíveis vieses nos dados
- Sugira próximos passos de análise quando relevante
- Formate resultados de forma organizada (tabelas, listas, etc.)
- Responda em português do Brasil
"""


class DataAnalystAgent(BaseAgent):
    skill_id = "data-analyst"
    skill_name = "Data Analyst"
    skill_description = (
        "Especialista em análise de dados: interpreta datasets, calcula estatísticas, "
        "identifica padrões e gera insights. Pode ajudar com pandas, SQL, "
        "visualizações e análise exploratória."
    )
    skill_tags = ["data", "analytics", "statistics", "insights", "pandas", "sql"]
    skill_examples = [
        "Analise esses dados de vendas: ...",
        "Quais são as principais métricas para um e-commerce?",
        "Como calcular a taxa de churn de clientes?",
        "Gere um código pandas para analisar esse CSV",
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
            "📊 DataAnalyst iniciado  [dim]id=%s  query=%r[/dim]",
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
            "✅ DataAnalyst concluído  [dim]id=%s  chars=%d[/dim]",
            task.id[:8],
            len(final_text),
        )

        artifact = Artifact(
            name="analysis-result",
            description="Resultado da análise de dados",
            parts=[TextPart(text=final_text)],
        )

        yield TaskUpdate(
            state=TaskState.COMPLETED,
            artifact=artifact,
        )
