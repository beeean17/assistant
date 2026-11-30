"""The adapter wrapping, exercised against a fake that mirrors the send path of
the Hermes Discord adapter: resolve channel -> forum check -> format_message ->
channel.send(content=chunk, reference=...)."""

import asyncio

import pytest

from discord_cards import register
from discord_cards.wiring import CardChannel, install

FINAL = {"notify": True}
CARD = "## 오늘 일정\n\n12:00~13:00 점심\n\n| 이름 | 값 |\n| --- | --- |\n| A | 1 |"
PLAIN = "네, 그렇게 할게요."


class Rejected(Exception):
    status = 400


class FakeChannel:
    def __init__(self, *, forum=False, fail_view_with=None):
        self.id = 42
        self.forum = forum
        self.fail_view_with = fail_view_with
        self.sent = []

    async def send(self, **kwargs):
        await asyncio.sleep(0)
        if "view" in kwargs and self.fail_view_with is not None:
            raise self.fail_view_with
        self.sent.append(kwargs)
        return type("Message", (), {"id": len(self.sent)})()


class FakeAdapter:
    def __init__(self, channel):
        self.channel = channel

    async def _resolve_channel(self, channel_id):
        return self.channel

    def _is_forum_parent(self, channel):
        return getattr(channel, "forum", False)

    def format_message(self, content):
        return content.replace("|", "¦")  # stands in for the table-to-bullets rewrite

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        channel = await self._resolve_channel(chat_id)
        formatted = self.format_message(content)
        reference = f"ref:{channel.id}:{reply_to}" if reply_to else None
        message = await channel.send(content=formatted, reference=reference)
        return message.id


@pytest.fixture
def channel():
    return FakeChannel()


@pytest.fixture
def adapter(channel):
    adapter = FakeAdapter(channel)
    assert install(adapter)
    return adapter


def payload(sent):
    (container,) = sent["view"].to_components()
    return [c.get("content") for c in container["components"]]


async def test_final_structured_reply_is_sent_as_a_card(adapter, channel):
    await adapter.send("1", CARD, reply_to="7", metadata=FINAL)
    (sent,) = channel.sent
    assert "content" not in sent
    assert sent["reference"] == "ref:42:7"
    assert payload(sent) == ["## 오늘 일정\n`12:00~13:00` 점심", None, "```\n이름  값\nA     1\n```"]


async def test_non_final_send_stays_plain(adapter, channel):
    await adapter.send("1", CARD, metadata={"thread_id": "9"})
    await adapter.send("1", CARD)
    assert [set(s) for s in channel.sent] == [{"content", "reference"}] * 2
    assert "¦" in channel.sent[0]["content"]


async def test_final_conversational_reply_stays_plain(adapter, channel):
    await adapter.send("1", PLAIN, metadata=FINAL)
    assert channel.sent == [{"content": PLAIN, "reference": None}]


async def test_forum_channel_keeps_the_adapter_path():
    channel = FakeChannel(forum=True)
    adapter = FakeAdapter(channel)
    install(adapter)
    await adapter.send("1", CARD, metadata=FINAL)
    (sent,) = channel.sent
    assert "view" not in sent and "¦" in sent["content"]


async def test_rejected_card_falls_back_to_formatted_plain_text():
    channel = FakeChannel(fail_view_with=Rejected("Invalid Form Body"))
    adapter = FakeAdapter(channel)
    install(adapter)
    await adapter.send("1", CARD, reply_to="7", metadata=FINAL)
    (sent,) = channel.sent
    assert sent["reference"] == "ref:42:7"
    assert sent["content"] == CARD.replace("|", "¦")


async def test_connection_error_is_not_resent_as_plain_text():
    channel = FakeChannel(fail_view_with=ConnectionResetError("gone"))
    adapter = FakeAdapter(channel)
    install(adapter)
    with pytest.raises(ConnectionResetError):
        await adapter.send("1", CARD, metadata=FINAL)
    assert channel.sent == []


async def test_oversized_reply_falls_back_to_plain_text(adapter, channel):
    big = "## 제목\n\n" + "가" * 4100
    await adapter.send("1", big, metadata=FINAL)
    (sent,) = channel.sent
    assert "view" not in sent and sent["content"] == big


async def test_broken_view_builder_falls_back_to_plain_text(channel):
    def boom(blocks):
        raise RuntimeError("no discord")

    proxy = CardChannel(channel, lambda c: c.upper(), view_builder=boom)
    await proxy.send(content="## a", reference=None)
    assert channel.sent == [{"content": "## A", "reference": None}]


async def test_proxy_passes_other_sends_and_attributes_through(channel):
    proxy = CardChannel(channel, lambda c: c)
    assert proxy.id == 42
    await proxy.send(content="## a", embed="e")
    assert channel.sent == [{"content": "## a", "embed": "e"}]


async def test_rendering_does_not_leak_into_other_or_later_sends(adapter, channel):
    await asyncio.gather(
        adapter.send("1", CARD, metadata=FINAL),
        adapter.send("1", "| a | b |", metadata=None),
        adapter.send("1", CARD, metadata=FINAL),
    )
    kinds = sorted("view" if "view" in s else s["content"] for s in channel.sent)
    assert kinds == ["view", "view", "¦ a ¦ b ¦"]
    assert await adapter._resolve_channel("1") is channel
    assert adapter.format_message("|") == "¦"


def test_install_is_idempotent(adapter):
    wrapped = adapter.send
    assert install(adapter)
    assert adapter.send is wrapped


def test_install_leaves_an_unexpected_adapter_untouched():
    class Other:
        async def send(self, chat_id, content):
            return None

    other = Other()
    original = other.send
    assert not install(other)
    assert other.send == original


def test_register_wires_a_discord_platform_handler(channel):
    calls = []

    class Ctx:
        def register_platform_handler(self, platform, factory):
            calls.append((platform, factory))

    register(Ctx())
    ((platform, factory),) = calls
    assert platform == "discord"
    adapter = FakeAdapter(channel)
    factory(object(), adapter)
    assert adapter.send.__name__ == "send" and getattr(adapter, "_discord_cards_installed")
