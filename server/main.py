"""
A2A Server — FastAPI app principal.

Endpoints:
  GET  /.well-known/agent.json  → Agent Card
  POST /                         → JSON-RPC 2.0 (tasks/send, tasks/get, tasks/cancel)
  POST /                         → SSE stream (tasks/sendSubscribe)
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from .agent_registry import registry
from .core.jsonrpc import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    PARSE_ERROR,
    TASK_NOT_CANCELABLE,
    TASK_NOT_FOUND,
    JSONRPCDispatcher,
    error_response,
    success_response,
)
from .core.logger import get_logger
from .core.models import (
    Message,
    Task,
    TaskCancelParams,
    TaskGetParams,
    TaskSendParams,
    TaskState,
    TextPart,
)
from .core.task_manager import TaskManager, TaskNotFoundError

load_dotenv()

log = get_logger("server.main")
task_manager = TaskManager()
dispatcher = JSONRPCDispatcher()


# ---------------------------------------------------------------------------
# Handlers JSON-RPC
# ---------------------------------------------------------------------------

async def handle_tasks_send(params: dict | None) -> dict:
    if not params:
        raise ValueError("params are required for tasks/send")

    send_params = TaskSendParams.model_validate(params)
    message = send_params.message

    # Task nova ou continuação
    if send_params.id:
        try:
            task = await task_manager.get_task(send_params.id)
            await task_manager.append_user_message(task.id, message)
            log.info(
                "🔄 tasks/send (continuação)  [dim]id=%s  skill=%s[/dim]",
                task.id[:8],
                send_params.skill_id or "-",
            )
        except TaskNotFoundError:
            task = await task_manager.create_task(
                message=message,
                task_id=send_params.id,
                session_id=send_params.session_id,
            )
    else:
        task = await task_manager.create_task(
            message=message,
            session_id=send_params.session_id,
        )

    # Seleciona o agente
    skill_id = send_params.skill_id
    if not skill_id and task.history:
        skill_id = (task.metadata or {}).get("skillId")

    agent = registry.get(skill_id) if skill_id else None
    if agent is None:
        agent = registry.get("code-assistant")
        if skill_id:
            log.warning(
                "Skill '%s' não encontrada — usando fallback: code-assistant", skill_id
            )

    if agent is None:
        await task_manager.update_status(task.id, TaskState.FAILED)
        raise ValueError(f"No agent found for skill '{skill_id}'")

    log.info(
        "🤖 Agente selecionado  [dim]id=%s  agent=%s[/dim]",
        task.id[:8],
        agent.skill_id,
    )

    asyncio.create_task(_run_agent(task, message, agent))
    return task.model_dump(by_alias=True, exclude_none=True)


async def handle_tasks_get(params: dict | None) -> dict:
    if not params:
        raise ValueError("params are required for tasks/get")

    get_params = TaskGetParams.model_validate(params)
    log.debug("🔍 tasks/get  [dim]id=%s[/dim]", get_params.id[:8])
    try:
        task = await task_manager.get_task(get_params.id)
    except TaskNotFoundError as exc:
        raise KeyError(str(exc)) from exc

    return task.model_dump(by_alias=True, exclude_none=True)


async def handle_tasks_cancel(params: dict | None) -> dict:
    if not params:
        raise ValueError("params are required for tasks/cancel")

    cancel_params = TaskCancelParams.model_validate(params)
    log.info("🚫 tasks/cancel  [dim]id=%s[/dim]", cancel_params.id[:8])
    try:
        task = await task_manager.cancel_task(cancel_params.id)
    except TaskNotFoundError as exc:
        raise KeyError(str(exc)) from exc

    return task.model_dump(by_alias=True, exclude_none=True)


# ---------------------------------------------------------------------------
# Registro dos métodos no dispatcher
# ---------------------------------------------------------------------------

dispatcher.register("tasks/send", handle_tasks_send)
dispatcher.register("tasks/get", handle_tasks_get)
dispatcher.register("tasks/cancel", handle_tasks_cancel)


# ---------------------------------------------------------------------------
# Runner do agente (background task)
# ---------------------------------------------------------------------------

async def _run_agent(task: Task, message: Message, agent) -> None:
    start = time.monotonic()
    log.info(
        "▶  Iniciando agente  [dim]id=%s  agent=%s[/dim]",
        task.id[:8],
        agent.skill_id,
    )
    try:
        async for update in agent.process(task, message):
            if update.state == TaskState.WORKING:
                await task_manager.update_status(task.id, TaskState.WORKING)

            elif update.state == TaskState.COMPLETED:
                if update.artifact:
                    await task_manager.add_artifact(task.id, update.artifact)
                result_text = ""
                if update.artifact and update.artifact.parts:
                    part = update.artifact.parts[0]
                    if hasattr(part, "text"):
                        result_text = part.text

                agent_msg = Message(
                    role="agent",
                    parts=[TextPart(text=result_text)] if result_text else [],
                )
                await task_manager.update_status(
                    task.id, TaskState.COMPLETED, agent_msg
                )
                elapsed = time.monotonic() - start
                log.info(
                    "⏱  Agente concluído  [dim]id=%s  agent=%s  %.2fs[/dim]",
                    task.id[:8],
                    agent.skill_id,
                    elapsed,
                )

            elif update.state == TaskState.FAILED:
                await task_manager.update_status(
                    task.id, TaskState.FAILED, update.message
                )

            elif update.state == TaskState.INPUT_REQUIRED:
                await task_manager.update_status(
                    task.id, TaskState.INPUT_REQUIRED, update.message
                )

    except Exception as exc:
        log.exception(
            "💥 Erro no agente  [dim]id=%s  agent=%s[/dim]: %s",
            task.id[:8],
            agent.skill_id,
            exc,
        )
        error_msg = Message(
            role="agent",
            parts=[TextPart(text=f"Erro interno: {exc}")],
        )
        try:
            await task_manager.update_status(task.id, TaskState.FAILED, error_msg)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# SSE: tasks/sendSubscribe
# ---------------------------------------------------------------------------

async def _sse_stream(task_id: str):
    """Faz polling do status da task e envia eventos SSE."""
    log.info("📡 SSE stream iniciado  [dim]id=%s[/dim]", task_id[:8])
    last_state = None
    timeout = 120
    elapsed = 0
    interval = 0.5

    while elapsed < timeout:
        await asyncio.sleep(interval)
        elapsed += interval

        try:
            task = await task_manager.get_task(task_id)
        except TaskNotFoundError:
            break

        state = task.status.state

        if state != last_state:
            log.debug(
                "📡 SSE evento  [dim]id=%s  state=%s[/dim]", task_id[:8], state.value
            )
            last_state = state
            data = task.model_dump(by_alias=True, exclude_none=True)
            yield f"data: {json.dumps(data)}\n\n"

        if state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELED):
            break

    log.info(
        "📡 SSE stream encerrado  [dim]id=%s  elapsed=%.1fs[/dim]",
        task_id[:8],
        elapsed,
    )
    yield "data: [DONE]\n\n"


# ---------------------------------------------------------------------------
# FastAPI App
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    agents = [a.skill_id for a in registry.all_agents()]
    log.info("🚀 A2A Server iniciado  [dim]port=%s[/dim]", os.getenv("A2A_SERVER_PORT", "8000"))
    log.info("🤖 Agentes registrados: %s", agents)
    yield
    log.info("🛑 A2A Server encerrado")


app = FastAPI(title="Pure A2A Server", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/.well-known/agent.json")
async def agent_card(request: Request):
    log.info("📋 Agent Card solicitado  [dim]from=%s[/dim]", request.client.host if request.client else "?")
    card = registry.build_agent_card()
    return JSONResponse(card.model_dump(by_alias=True, exclude_none=True))


@app.post("/")
async def jsonrpc_endpoint(request: Request):
    try:
        raw = await request.json()
    except Exception:
        log.warning("⚠  JSON inválido na request")
        resp = error_response(None, PARSE_ERROR, "Parse error: invalid JSON")
        return JSONResponse(resp.model_dump(exclude_none=True), status_code=400)

    method = raw.get("method", "")
    req_id = raw.get("id", "-")
    log.info(
        "→  %s  [dim]req_id=%s  from=%s[/dim]",
        method,
        req_id,
        request.client.host if request.client else "?",
    )

    # SSE streaming
    if method == "tasks/sendSubscribe":
        params = raw.get("params") or {}
        try:
            send_params = TaskSendParams.model_validate(params)
        except Exception as exc:
            log.warning("⚠  Params inválidos para tasks/sendSubscribe: %s", exc)
            resp = error_response(raw.get("id"), INVALID_PARAMS, str(exc))
            return JSONResponse(resp.model_dump(exclude_none=True))

        task = await task_manager.create_task(
            message=send_params.message,
            task_id=send_params.id,
            session_id=send_params.session_id,
        )

        skill_id = send_params.skill_id
        agent = registry.get(skill_id) if skill_id else registry.get("code-assistant")

        if agent is None:
            log.error("Skill não encontrada: %s", skill_id)
            resp = error_response(raw.get("id"), INVALID_PARAMS, f"Skill '{skill_id}' not found")
            return JSONResponse(resp.model_dump(exclude_none=True))

        log.info(
            "📡 tasks/sendSubscribe  [dim]id=%s  agent=%s[/dim]",
            task.id[:8],
            agent.skill_id,
        )
        asyncio.create_task(_run_agent(task, send_params.message, agent))

        return StreamingResponse(
            _sse_stream(task.id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # JSON-RPC padrão
    response = await dispatcher.dispatch(raw)
    if response is None:
        return JSONResponse({}, status_code=204)

    status_code = 200
    if response.error:
        code = response.error.code
        log.warning(
            "⚠  Erro JSON-RPC  [dim]method=%s  code=%d  msg=%s[/dim]",
            method,
            code,
            response.error.message,
        )
        if code in (PARSE_ERROR, INVALID_REQUEST):
            status_code = 400
        elif code == TASK_NOT_FOUND:
            status_code = 404

    return JSONResponse(
        response.model_dump(exclude_none=True),
        status_code=status_code,
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("A2A_SERVER_PORT", "8000"))
    uvicorn.run("server.main:app", host="0.0.0.0", port=port, reload=True)
