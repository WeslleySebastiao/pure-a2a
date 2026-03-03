"""
Agent Registry — Registra todos os agentes e gera o AgentCard do servidor.
"""
from __future__ import annotations

import os

from .agents.base_agent import BaseAgent
from .agents.code_assistant import CodeAssistantAgent
from .agents.data_analyst import DataAnalystAgent
from .agents.web_search import WebSearchAgent
from .core.models import AgentCard, AgentCapabilities, AgentSkill


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        for agent in [WebSearchAgent(), CodeAssistantAgent(), DataAnalystAgent()]:
            self._agents[agent.skill_id] = agent

    def get(self, skill_id: str) -> BaseAgent | None:
        return self._agents.get(skill_id)

    def all_agents(self) -> list[BaseAgent]:
        return list(self._agents.values())

    def build_agent_card(self) -> AgentCard:
        server_url = os.getenv("A2A_SERVER_URL", "http://localhost:8000")

        skills = [
            AgentSkill(
                id=agent.skill_id,
                name=agent.skill_name,
                description=agent.skill_description,
                tags=agent.skill_tags,
                examples=agent.skill_examples,
            )
            for agent in self._agents.values()
        ]

        return AgentCard(
            name="Pure A2A Server",
            description=(
                "Servidor A2A com agentes especialistas: "
                "busca web, assistente de código e análise de dados."
            ),
            url=server_url,
            version="1.0.0",
            capabilities=AgentCapabilities(
                streaming=True,
                push_notifications=False,
                state_transition_history=True,
            ),
            skills=skills,
        )


# Instância global (singleton)
registry = AgentRegistry()
