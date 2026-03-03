"""
A2A HTTP Client — Comunica com servidores A2A via JSON-RPC 2.0.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import AsyncGenerator

import httpx

from .logger import get_logger
from .models import AgentCard, Task, TaskState

log = get_logger("a2a_client")


class A2AError(Exception):
    def __init__(self, code: int, message: str, data=None):
        super().__init__(message)
        self.code = code
        self.data = data


class A2AClient:
    def __init__(self, server_url: str, timeout: float = 60.0) -> None:
        self.server_url = server_url.rstrip("/")
        self._http = httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.close()

    # ------------------------------------------------------------------
    # Agent Card
    # ------------------------------------------------------------------

    async def get_agent_card(self) -> AgentCard:
        url = f"{self.server_url}/.well-known/agent.json"
        log.info("→  GET %s", url)
        resp = await self._http.get(url)
        resp.raise_for_status()
        card = AgentCard.model_validate(resp.json())
        log.info(
            "←  %d  Agent Card  [dim]name=%r  skills=%d[/dim]",
            resp.status_code,
            card.name,
            len(card.skills),
        )
        return card

    # ------------------------------------------------------------------
    # JSON-RPC helpers
    # ------------------------------------------------------------------

    def _build_request(self, method: str, params: dict) -> dict:
        return {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": method,
            "params": params,
        }

    async def _post(self, payload: dict) -> dict:
        method = payload.get("method", "?")
        log.info("→  POST /  [dim]method=%s[/dim]", method)
        start = time.monotonic()
        resp = await self._http.post(self.server_url + "/", json=payload)
        elapsed = time.monotonic() - start
        resp.raise_for_status()
        data = resp.json()
        if "error" in data and data["error"]:
            err = data["error"]
            log.error(
                "←  %d  Erro JSON-RPC  [dim]method=%s  code=%d  msg=%s[/dim]",
                resp.status_code,
                method,
                err["code"],
                err["message"],
            )
            raise A2AError(err["code"], err["message"], err.get("data"))
        log.debug(
            "←  %d  OK  [dim]method=%s  %.2fs[/dim]", resp.status_code, method, elapsed
        )
        return data.get("result", {})

    # ------------------------------------------------------------------
    # tasks/send
    # ------------------------------------------------------------------

    async def send_task(
        self,
        text: str,
        skill_id: str | None = None,
        task_id: str | None = None,
        session_id: str | None = None,
    ) -> Task:
        params: dict = {
            "message": {
                "role": "user",
                "parts": [{"type": "text", "text": text}],
            }
        }
        if task_id:
            params["id"] = task_id
        if session_id:
            params["sessionId"] = session_id
        if skill_id:
            params["skillId"] = skill_id

        log.info(
            "📤 tasks/send  [dim]skill=%s  text=%r[/dim]",
            skill_id or "-",
            text[:60],
        )
        result = await self._post(self._build_request("tasks/send", params))
        task = Task.model_validate(result)
        log.info(
            "📥 Task criada  [dim]id=%s  state=%s[/dim]",
            task.id[:8],
            task.status.state.value,
        )
        return task

    # ------------------------------------------------------------------
    # tasks/get
    # ------------------------------------------------------------------

    async def get_task(self, task_id: str) -> Task:
        params = {"id": task_id}
        result = await self._post(self._build_request("tasks/get", params))
        return Task.model_validate(result)

    # ------------------------------------------------------------------
    # tasks/cancel
    # ------------------------------------------------------------------

    async def cancel_task(self, task_id: str) -> Task:
        log.info("🚫 tasks/cancel  [dim]id=%s[/dim]", task_id[:8])
        params = {"id": task_id}
        result = await self._post(self._build_request("tasks/cancel", params))
        return Task.model_validate(result)

    # ------------------------------------------------------------------
    # Polling: aguarda task completar
    # ------------------------------------------------------------------

    async def wait_for_task(
        self,
        task_id: str,
        poll_interval: float = 0.5,
        timeout: float = 120.0,
    ) -> Task:
        import asyncio

        log.info("⏳ Aguardando task  [dim]id=%s[/dim]", task_id[:8])
        elapsed = 0.0
        last_state = None

        while elapsed < timeout:
            task = await self.get_task(task_id)
            state = task.status.state

            if state != last_state:
                log.info(
                    "⏳ Task state  [dim]id=%s  state=%s  elapsed=%.1fs[/dim]",
                    task_id[:8],
                    state.value,
                    elapsed,
                )
                last_state = state

            if state in (
                TaskState.COMPLETED,
                TaskState.FAILED,
                TaskState.CANCELED,
                TaskState.INPUT_REQUIRED,
            ):
                log.info(
                    "✅ Task finalizada  [dim]id=%s  state=%s  elapsed=%.1fs[/dim]",
                    task_id[:8],
                    state.value,
                    elapsed,
                )
                return task

            await asyncio.sleep(poll_interval)
            elapsed += poll_interval

        raise TimeoutError(f"Task '{task_id}' did not complete within {timeout}s")

    # ------------------------------------------------------------------
    # SSE Streaming: tasks/sendSubscribe
    # ------------------------------------------------------------------

    async def stream_task(
        self,
        text: str,
        skill_id: str | None = None,
        session_id: str | None = None,
    ) -> AsyncGenerator[Task, None]:
        params: dict = {
            "message": {
                "role": "user",
                "parts": [{"type": "text", "text": text}],
            }
        }
        if session_id:
            params["sessionId"] = session_id
        if skill_id:
            params["skillId"] = skill_id

        payload = self._build_request("tasks/sendSubscribe", params)
        log.info(
            "📡 tasks/sendSubscribe  [dim]skill=%s  text=%r[/dim]",
            skill_id or "-",
            text[:60],
        )

        async with self._http.stream("POST", self.server_url + "/", json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    log.info("📡 SSE stream concluído")
                    break
                try:
                    data = json.loads(raw)
                    task = Task.model_validate(data)
                    log.debug(
                        "📡 SSE evento  [dim]id=%s  state=%s[/dim]",
                        task.id[:8],
                        task.status.state.value,
                    )
                    yield task
                except Exception:
                    continue
