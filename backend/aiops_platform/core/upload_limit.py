"""Bound request bodies before multipart parsing can spool unlimited temporary data."""
from fastapi.responses import JSONResponse

from ..config import get_settings


class _BodyTooLarge(Exception):
    pass


class UploadLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") != "/api/datasets/upload":
            return await self.app(scope, receive, send)
        # Multipart metadata gets a small fixed allowance; file bytes have their own exact limit.
        limit = get_settings().upload_max_bytes + 64 * 1024
        headers = dict(scope.get("headers", []))
        response = JSONResponse({"error": {"error_code": "UPLOAD_TOO_LARGE", "message": "文件超过上传大小限制",
                                           "retryable": False}}, status_code=413)
        try:
            declared = int(headers.get(b"content-length", b"0"))
        except ValueError:
            declared = 0
        if declared > limit:
            return await response(scope, receive, send)
        received, exceeded = 0, False

        async def limited_receive():
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _BodyTooLarge()
            return message

        async def limited_send(message):
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except Exception:
            if not exceeded:
                raise
        if exceeded:
            await response(scope, receive, send)
