import asyncio
import inspect
import json
import logging
import uuid
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator

from pydantic import BaseModel, ValidationError

from api_interface.errors import RemoteRpcError, error_payload
from api_interface.schemas.proto import ObservableRpcEnvelopeSchema, MsgType
from api_interface.ws_chunking import ChunkReassembler, PayloadTooLargeError, build_frames
from common import log_preview as _log_preview
from common.router import Router, missing_required_deps, resolve_deps
from common.tracing import current_traceparent, remote_parent

logger = logging.getLogger("services")


class RpcTransport(ABC):
    """Minimal abstraction over a bidirectional message channel.

    Implementations must yield raw JSON strings from __aiter__ and end
    iteration (StopAsyncIteration) when the connection closes.
    """

    @abstractmethod
    async def send_text(self, text: str) -> None: ...

    @abstractmethod
    async def close(self) -> None: ...

    @abstractmethod
    def __aiter__(self) -> AsyncIterator[str]: ...


class ObservableRpcConnection:
    """Transport-agnostic ObservableRPC protocol handler.

    Handles chunking, pending-request queues, and message dispatch.
    Subclasses extend behaviour via:
      - _get_dispatch_context_extra(envelope) -> dict   extra handler context
      - _post_dispatch(envelope)                  flush hook before response
      - _on_body(envelope, msg_type, payload)     override dispatch behaviour
    """

    def __init__(
        self,
        transport: RpcTransport | None,
        router: Router,
        *,
        account_id: str | None = None,
        session_id: str | None = None,
        disconnect_error: str = "Connection closed",
        max_size: int | None = None,
    ):
        self._transport = transport
        self._router = router
        self._router.add_service(self)
        self._reassembler = ChunkReassembler(max_size=max_size)
        self._pending: dict[str, asyncio.Queue] = {}
        self.account_id = account_id
        self.session_id = session_id
        self._disconnect_error = disconnect_error

    async def run(self) -> None:
        try:
            async for raw in self._transport:
                envelope = ObservableRpcEnvelopeSchema.model_validate(json.loads(raw))
                asyncio.create_task(self._on_envelope(envelope))
        finally:
            await self._on_disconnect()

    def has_local_handler(self, req_type: str | None) -> bool:
        return self._router.has_handler(req_type or "")

    async def send_envelope(self, envelope: ObservableRpcEnvelopeSchema) -> None:
        logger.info(
            "[%s] -> %s chunk_id=%s chunk_end=%s len=%d",
            type(self).__name__, envelope.msg_type, envelope.chunk_id, envelope.chunk_end, len(envelope.data or ""),
        )
        await self._transport.send_text(envelope.model_dump_json(exclude_none=True))

    async def send_frames(
        self,
        payload: Any,
        msg_type: MsgType,
        *,
        request_id: str | None = None,
        session_id: str | None = None,
        traceparent: str | None = None,
    ) -> None:
        for frame in build_frames(payload, msg_type, request_id=request_id, session_id=session_id,
                                  traceparent=traceparent):
            await self.send_envelope(frame)

    async def send_change_event(self, data: dict | BaseModel, session_id: str | None = None) -> None:
        if self._transport is None:
            return
        payload = data.model_dump() if isinstance(data, BaseModel) else data
        await self.send_frames(payload, MsgType.change_event, session_id=session_id)

    async def send_error(
        self, error: str | BaseException, request_id: str | None = None, session_id: str | None = None
    ) -> None:
        payload = error_payload(error)
        logger.info("[%s] -> error request_id=%r %r", type(self).__name__, request_id, payload)
        await self.send_frames(payload, MsgType.error, request_id=request_id, session_id=session_id)

    async def disconnect(self) -> None:
        await self._transport.close()

    async def call(
        self,
        payload: dict | BaseModel,
        *,
        session_id: str | None = None,
    ) -> AsyncIterator[tuple[MsgType, Any]]:
        request_id = str(uuid.uuid4())
        queue: asyncio.Queue = asyncio.Queue()
        self._pending[request_id] = queue
        data = payload.model_dump() if isinstance(payload, BaseModel) else payload
        try:
            # The receiver's spans join the caller's trace (None, nothing sent, when tracing is off).
            await self.send_frames(data, MsgType.request, request_id=request_id, session_id=session_id,
                                   traceparent=current_traceparent())
            while True:
                msg_type, item_payload = await queue.get()
                yield msg_type, item_payload
                if msg_type in (MsgType.response, MsgType.stream_response_done, MsgType.error):
                    return
        finally:
            self._pending.pop(request_id, None)

    async def request(
        self,
        payload: dict | BaseModel,
        *,
        session_id: str | None = None,
        timeout: float = 30.0,
    ) -> Any:
        async def _run() -> Any:
            _unset = object()
            result: Any = _unset
            items: list = []
            async for msg_type, item_payload in self.call(payload, session_id=session_id):
                if msg_type == MsgType.error:
                    raise RemoteRpcError.from_payload(item_payload)
                if msg_type == MsgType.response:
                    result = item_payload
                elif msg_type == MsgType.stream_response:
                    items.append(item_payload)
            return items if result is _unset else result
        return await asyncio.wait_for(_run(), timeout=timeout)

    async def stream_request(
        self,
        payload: dict | BaseModel,
        *,
        session_id: str | None = None,
    ) -> AsyncIterator[Any]:
        async for msg_type, item_payload in self.call(payload, session_id=session_id):
            if msg_type == MsgType.error:
                raise RuntimeError(item_payload)
            if msg_type in (MsgType.response, MsgType.stream_response):
                yield item_payload

    # ── extension hooks ────────────────────────────────────────────────────────

    async def _get_dispatch_context_extra(self, envelope: ObservableRpcEnvelopeSchema) -> dict:
        """Extra type-keyed context entries merged into handler dispatch."""
        return {}

    async def _post_dispatch(self, envelope: ObservableRpcEnvelopeSchema) -> None:
        """Called after the handler completes, before the response is sent."""
        pass

    async def _on_error(self, envelope: ObservableRpcEnvelopeSchema, payload: Any) -> None:
        """Called when an error frame arrives outside of a pending request. Never replies."""
        logger.warning("[%s] received error request_id=%r: %r", type(self).__name__, envelope.request_id, payload)

    # ── internal protocol ──────────────────────────────────────────────────────

    async def _on_envelope(self, envelope: ObservableRpcEnvelopeSchema) -> None:
        if envelope.request_id and envelope.request_id in self._pending:
            reassembled = await self._reassemble(envelope)
            if reassembled is not None:
                self._pending[envelope.request_id].put_nowait(reassembled)
            return
        if await self._dispatch_default_envelope(envelope):
            return
        reassembled = await self._reassemble(envelope)
        if reassembled is None:
            return
        msg_type, payload = reassembled
        try:
            await self._on_body(envelope, msg_type, payload)
        except Exception:
            logger.exception(
                "[%s] Unhandled exception handling message request_id=%r session_id=%r",
                type(self).__name__, envelope.request_id, envelope.session_id,
            )

    async def _on_body(self, envelope: ObservableRpcEnvelopeSchema, msg_type: MsgType, payload: Any) -> None:
        if msg_type == MsgType.error:
            await self._on_error(envelope, payload)
            return
        if msg_type != MsgType.request:
            await self.send_error(f"unexpected msg_type: {msg_type.value!r}", envelope.request_id, self.session_id)
            return
        payload = payload if isinstance(payload, dict) else {}
        await self._dispatch_and_reply(envelope, payload)

    async def _on_disconnect(self) -> None:
        for queue in self._pending.values():
            queue.put_nowait((MsgType.error, self._disconnect_error))
        self._pending.clear()
        logger.info("[%s] disconnected account_id=%r", type(self).__name__, self.account_id)

    async def _reassemble(self, envelope: ObservableRpcEnvelopeSchema) -> tuple[MsgType, Any] | None:
        try:
            reassembled = self._reassembler.feed(envelope)
        except PayloadTooLargeError as exc:
            logger.warning("[%s] %s", type(self).__name__, exc)
            await self.send_error(exc, envelope.request_id, envelope.session_id)
            return None
        if reassembled is None:
            return None
        msg_type, payload = reassembled
        try:
            preview = _log_preview(payload)
        except Exception:
            preview = str(payload)[:200]
        logger.info(
            "[%s] <- recv request_id=%r session_id=%r msg_type=%r req_type=%r %s",
            type(self).__name__, envelope.request_id, envelope.session_id, msg_type, envelope.req_type, preview,
        )
        return msg_type, payload

    async def _dispatch_default_envelope(self, envelope: ObservableRpcEnvelopeSchema) -> bool:
        handler = self._router.get_default_envelope_handler()
        if handler is None:
            return False
        context = await self._prepare_context(handler)
        if context is None:
            return True
        context = {**context, ObservableRpcEnvelopeSchema: envelope}
        kwargs = resolve_deps(handler, {}, context)
        handled = bool(await handler(**kwargs))
        if handled and envelope.chunk_end:
            logger.info(
                "[%s] -> default_envelope session_id=%r msg_type=%r req_type=%r",
                type(self).__name__, envelope.session_id, envelope.msg_type, envelope.req_type,
            )
        return handled

    async def _dispatch_and_reply(self, envelope: ObservableRpcEnvelopeSchema, payload: dict) -> None:
        if not envelope.traceparent:
            await self._handle_request(envelope, payload)
            return
        # The sender's span (the last frame's traceparent) is the parent of the handler's spans.
        with remote_parent(envelope.traceparent):
            await self._handle_request(envelope, payload)

    async def _handle_request(self, envelope: ObservableRpcEnvelopeSchema, payload: dict) -> None:
        req_type = envelope.req_type
        request_id = envelope.request_id
        session_id = envelope.session_id or self.session_id
        handler = self._router.get(req_type or "")
        if handler is None:
            await self.send_error(f"unknown message type: {req_type or '(none)'}", request_id, session_id)
            return
        base_context = await self._prepare_context(handler)
        if base_context is None:
            return
        extra_context = await self._get_dispatch_context_extra(envelope)
        context = {**base_context, **extra_context}
        try:
            kwargs = resolve_deps(handler, payload, context)
            result = handler(**kwargs)
            if not inspect.isasyncgen(result):
                result = await result
        except ValidationError as exc:
            await self.send_error(exc, request_id, session_id)
            return
        except Exception as exc:
            logger.exception("[%s] handler for %r failed", type(self).__name__, req_type)
            await self.send_error(exc, request_id, session_id)
            return
        await self._post_dispatch(envelope)
        if inspect.isasyncgen(result):
            try:
                async for item in result:
                    item_payload = item.model_dump() if hasattr(item, "model_dump") else item
                    await self.send_frames(item_payload, MsgType.stream_response, request_id=request_id, session_id=session_id)
            except Exception as exc:
                logger.exception("[%s] handler stream failed", type(self).__name__)
                await self.send_error(exc, request_id, session_id)
                return
            await self.send_frames(None, MsgType.stream_response_done, request_id=request_id, session_id=session_id)
        else:
            if hasattr(result, "model_dump"):
                result_payload = result.model_dump()
            elif isinstance(result, list):
                result_payload = [item.model_dump() if hasattr(item, "model_dump") else item for item in result]
            else:
                result_payload = result
            await self.send_frames(result_payload, MsgType.response, request_id=request_id, session_id=session_id)

    async def _prepare_context(self, handler) -> dict | None:
        context = dict(self._router._context)
        if missing := missing_required_deps(handler, context):
            logger.info("[%s] skipping %s — required deps None: %s", type(self).__name__, handler.__name__, missing)
            return None
        return context
