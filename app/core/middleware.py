import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.security import decode_access_token
from app.services.keep_alive import touch_activity


class JWTAuthMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        touch_activity()

        # Sanitize accidental trailing whitespace in URL path (e.g., from copy-paste in Postman)
        if isinstance(scope.get("path"), str) and scope["path"] != scope["path"].rstrip():
            scope["path"] = scope["path"].rstrip()
            if "raw_path" in scope:
                scope["raw_path"] = scope["path"].encode("ascii")

        headers = Headers(scope=scope)
        auth_header = headers.get("authorization")
        user_id = None
        user_email = None
        user_role = None
        is_authenticated = False

        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header[len("Bearer ") :].strip()
            payload = decode_access_token(token)
            if payload:
                user_id = payload.get("sub")
                user_email = payload.get("email")
                user_role = payload.get("role")
                is_authenticated = True

        state = scope.setdefault("state", {})
        state["user_id"] = user_id
        state["user_email"] = user_email
        state["user_role"] = user_role
        state["is_authenticated"] = is_authenticated

        start_time = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                process_time = time.perf_counter() - start_time
                res_headers = MutableHeaders(scope=message)
                res_headers.append("X-Process-Time", f"{process_time:.6f}")
            await send(message)

        await self.app(scope, receive, send_wrapper)
