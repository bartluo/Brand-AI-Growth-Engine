"""统一业务异常与错误码结构。"""
from __future__ import annotations

import json

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def _jsonable(value):
    """将 FastAPI exc.errors() 中的不可序列化字段（如 ctx 含 bytes/异常对象）清洗为可 JSON 序列化结构。

    Starlette 的异常处理器按"基类优先"匹配：AppError 派生自 RequestValidationError 的校验失败
    场景下，若 details 直接塞入 exc.errors()，其 ctx 可能含 bytes（如密码哈希比对）或 ValueError
    （自定义 field_validator），json.dumps 崩溃导致 500。这里做一次"序列化往返"，
    确保返回的结构一定能被 JSONResponse 编码。
    """
    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return [str(v) for v in (value if isinstance(value, list) else [value])]


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code


class NotFoundError(AppError):
    def __init__(self, resource: str, entity_id: str | None = None) -> None:
        msg = f"{resource}不存在" if not entity_id else f"{resource}不存在: {entity_id}"
        super().__init__(code="NOT_FOUND", message=msg, status_code=404)


class ConflictError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(code="CONFLICT", message=message, status_code=409)


class ValidationError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(code="VALIDATION_ERROR", message=message, status_code=422)


def register_exception_handlers(app) -> None:
    @app.exception_handler(RequestValidationError)
    async def handle_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # 统一为 {code, message, details} 结构，避免 FastAPI 默认 detail 与业务错误不一致
        # AppError 派生自 RequestValidationError 时保留其 code/message/status（校验失败则走 422 兜底）
        if isinstance(exc, AppError):
            return JSONResponse(
                status_code=exc.status_code,
                content={"code": exc.code, "message": exc.message},
            )
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first.get("loc", []) if x != "body")
        message = f"参数校验失败: {loc} {first.get('msg', '')}".strip()
        return JSONResponse(
            status_code=422,
            content={"code": "VALIDATION_ERROR", "message": message, "details": _jsonable(exc.errors())},
        )

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"code": "INTERNAL_ERROR", "message": "服务内部错误，请查看服务日志"},
        )
