"""Route final Discord replies through card rendering.

The Hermes Discord adapter sends replies as plain message content and has no
Components V2 path. Hermes hands the live adapter to plugin platform handlers,
so this module wraps three methods on that one instance:

- ``send``: marks a final, card-worthy reply as "rendering" for its duration.
- ``_resolve_channel``: while rendering, returns a channel proxy whose
  ``send(content=...)`` posts a card instead.
- ``format_message``: while rendering, leaves tables alone (the card renders
  them itself).

The adapter keeps doing everything else (chunking, reply references, message
bookkeeping). Any failure to build or post a card falls back to the adapter's
own plain-text send. These are adapter internals of the Hermes version pinned
in deploy/Dockerfile: ``install`` checks they exist and otherwise leaves the
adapter untouched.
"""

from __future__ import annotations

import contextvars
import logging
from typing import Any, Callable

from .render import fits, is_card_worthy, render_blocks
from .view import build_view

logger = logging.getLogger(__name__)

_REQUIRED = ("send", "format_message", "_resolve_channel", "_is_forum_parent")
_INSTALLED_FLAG = "_discord_cards_installed"


class _Ticket:
    """Marks one send call as rendering; switched off when that call ends."""

    def __init__(self) -> None:
        self.active = True


_current: contextvars.ContextVar[_Ticket | None] = contextvars.ContextVar(
    "discord_cards_ticket", default=None
)


def _active_ticket() -> _Ticket | None:
    ticket = _current.get()
    return ticket if ticket is not None and ticket.active else None


def wants_card(content: Any, metadata: Any) -> bool:
    """Only final replies (Hermes marks them ``notify``) with structure get a card."""
    if not isinstance(metadata, dict) or not metadata.get("notify"):
        return False
    if not isinstance(content, str):
        return False
    try:
        return is_card_worthy(content)
    except Exception:
        logger.exception("discord_cards: could not inspect reply, sending plain text")
        return False


class CardChannel:
    """Channel proxy: ``send(content=..., reference=...)`` posts a card."""

    def __init__(self, channel: Any, plain_format: Callable[[str], str],
                 view_builder: Callable[[list], Any] = build_view) -> None:
        self._channel = channel
        self._plain_format = plain_format
        self._view_builder = view_builder

    def __getattr__(self, name: str) -> Any:
        return getattr(self._channel, name)

    async def send(self, *args: Any, **kwargs: Any) -> Any:
        content = kwargs.get("content")
        if args or not isinstance(content, str) or set(kwargs) - {"content", "reference"}:
            return await self._channel.send(*args, **kwargs)
        reference = kwargs.get("reference")
        view = self._view(content)
        if view is not None:
            try:
                return await self._channel.send(view=view, reference=reference)
            except Exception as exc:
                if not _rejected_by_discord(exc):
                    raise  # connection trouble: the adapter's own handling applies
                logger.warning("discord_cards: card rejected, sending plain text: %s", exc)
            finally:
                view.stop()
        return await self._channel.send(content=self._plain_format(content), reference=reference)

    def _view(self, content: str) -> Any:
        try:
            blocks = render_blocks(content)
            return self._view_builder(blocks) if fits(blocks) else None
        except Exception:
            logger.exception("discord_cards: could not build card, sending plain text")
            return None


def _rejected_by_discord(exc: Exception) -> bool:
    """True when the card itself was refused, so a plain resend cannot duplicate it."""
    if isinstance(exc, (TypeError, ValueError)):
        return True
    status = getattr(exc, "status", None)
    return isinstance(status, int) and 400 <= status < 500


def install(adapter: Any) -> bool:
    """Wrap the adapter instance. Returns False (and changes nothing) if it does not fit."""
    if getattr(adapter, _INSTALLED_FLAG, False):
        return True
    missing = [name for name in _REQUIRED if not callable(getattr(adapter, name, None))]
    if missing:
        logger.warning("discord_cards: adapter lacks %s; cards disabled", ", ".join(missing))
        return False

    original_send = adapter.send
    original_format = adapter.format_message
    original_resolve = adapter._resolve_channel

    async def send(chat_id, content, reply_to=None, metadata=None, **kwargs):
        if not wants_card(content, metadata):
            return await original_send(chat_id, content, reply_to=reply_to, metadata=metadata, **kwargs)
        ticket = _Ticket()
        token = _current.set(ticket)
        try:
            return await original_send(chat_id, content, reply_to=reply_to, metadata=metadata, **kwargs)
        finally:
            ticket.active = False
            _current.reset(token)

    async def resolve_channel(*args, **kwargs):
        channel = await original_resolve(*args, **kwargs)
        ticket = _active_ticket()
        if ticket is None or channel is None:
            return channel
        if adapter._is_forum_parent(channel):
            ticket.active = False  # forum posts keep the adapter's plain path
            return channel
        return CardChannel(channel, original_format)

    def format_message(content):
        return content if _active_ticket() is not None else original_format(content)

    adapter.send = send
    adapter._resolve_channel = resolve_channel
    adapter.format_message = format_message
    setattr(adapter, _INSTALLED_FLAG, True)
    logger.info("discord_cards: card rendering installed on the Discord adapter")
    return True
