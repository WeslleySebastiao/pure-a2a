"""
JSON-RPC 2.0 Dispatcher para o A2A Server.
"""
from __future__ import annotations

from typing import Any, Callable, Coroutine

from .models import JSONRPCError, JSONRPCRequest, JSONRPCResponse

# Códigos de erro JSON-RPC padrão
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

# Códigos A2A customizados
TASK_NOT_FOUND = -32001
TASK_NOT_CANCELABLE = -32002
PUSH_NOTIFICATION_NOT_SUPPORTED = -32003
UNSUPPORTED_OPERATION = -32004


def error_response(
    request_id: Any,
    code: int,
    message: str,
    data: Any = None,
) -> JSONRPCResponse:
    return JSONRPCResponse(
        id=request_id,
        error=JSONRPCError(code=code, message=message, data=data),
    )


def success_response(request_id: Any, result: Any) -> JSONRPCResponse:
    return JSONRPCResponse(id=request_id, result=result)


HandlerFn = Callable[..., Coroutine[Any, Any, Any]]


class JSONRPCDispatcher:
    """Registra e despacha métodos JSON-RPC 2.0."""

    def __init__(self) -> None:
        self._methods: dict[str, HandlerFn] = {}

    def register(self, method: str, handler: HandlerFn) -> None:
        self._methods[method] = handler

    async def dispatch(self, raw: dict[str, Any]) -> JSONRPCResponse | None:
        """
        Processa uma request JSON-RPC.
        Retorna None para notificações (sem `id`).
        """
        req_id = raw.get("id")

        # Validação básica da request
        if raw.get("jsonrpc") != "2.0" or "method" not in raw:
            return error_response(req_id, INVALID_REQUEST, "Invalid JSON-RPC request")

        method = raw["method"]
        params = raw.get("params")

        handler = self._methods.get(method)
        if handler is None:
            return error_response(req_id, METHOD_NOT_FOUND, f"Method '{method}' not found")

        try:
            result = await handler(params)
            if req_id is None:
                return None  # notificação — sem resposta
            return success_response(req_id, result)
        except ValueError as exc:
            return error_response(req_id, INVALID_PARAMS, str(exc))
        except KeyError as exc:
            return error_response(req_id, TASK_NOT_FOUND, f"Task not found: {exc}")
        except Exception as exc:
            return error_response(req_id, INTERNAL_ERROR, str(exc))
