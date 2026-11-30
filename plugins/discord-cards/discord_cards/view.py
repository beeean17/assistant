"""Build a discord.py Components V2 view from card blocks."""

from __future__ import annotations

from .render import Block, Text

ACCENT_COLOUR = 0x5865F2


def build_view(blocks: list[Block], *, accent: int = ACCENT_COLOUR):
    """One container holding the blocks in order.

    The caller stops the view after sending: it has no interactive items and
    must not stay registered with the client.
    """
    import discord
    from discord import ui

    class CardView(ui.LayoutView):
        pass

    children = [
        ui.TextDisplay(block.content)
        if isinstance(block, Text)
        else ui.Separator(spacing=discord.SeparatorSpacing.small)
        for block in blocks
    ]
    view = CardView(timeout=None)
    view.add_item(ui.Container(*children, accent_colour=accent))
    return view
