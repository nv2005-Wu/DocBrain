"""统一业务异常与错误码。"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "APP_ERROR",
        status_code: int = 400,
        detail: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.detail = detail


class NotFoundError(AppError):
    def __init__(self, message: str = "资源不存在", *, code: str = "NOT_FOUND") -> None:
        super().__init__(message, code=code, status_code=404)


class PermissionError_(AppError):
    def __init__(self, message: str = "无权限执行该操作", *, code: str = "FORBIDDEN") -> None:
        super().__init__(message, code=code, status_code=403)


class AuthError(AppError):
    def __init__(self, message: str = "未认证或凭证失效", *, code: str = "UNAUTHORIZED") -> None:
        super().__init__(message, code=code, status_code=401)


class ValidationError_(AppError):
    def __init__(self, message: str = "参数校验失败", *, detail: Any | None = None) -> None:
        super().__init__(message, code="VALIDATION_ERROR", status_code=422, detail=detail)


class QuotaExceededError(AppError):
    def __init__(self, message: str = "本月处理配额已用尽") -> None:
        super().__init__(message, code="QUOTA_EXCEEDED", status_code=429)


class RateLimitError(AppError):
    def __init__(self, message: str = "请求过于频繁") -> None:
        super().__init__(message, code="RATE_LIMITED", status_code=429)


def sanitize_error(exc: BaseException, *, limit: int = 500) -> str:
    """生成对用户可见的错误文本：只保留异常类型，不回显异常消息。

    第三方/解析库抛出的异常消息常包含文档片段、文件路径或上游响应体，
    直接写入 error_message / 事件 / webhook 会泄露敏感数据。
    完整堆栈只通过 logger.exception 留在服务端日志中。
    """
    name = type(exc).__name__
    detail = (str(exc) or "").strip()
    # 仅当消息看起来是安全的结构化短标识（无换行、无长文本）时保留
    if detail and len(detail) <= 120 and "\n" not in detail:
        return f"{name}: {detail}"[:limit]
    return name[:limit]
