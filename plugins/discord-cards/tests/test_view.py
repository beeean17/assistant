from discord_cards.render import Divider, Text
from discord_cards.view import ACCENT_COLOUR, build_view

# Discord component type ids.
CONTAINER, TEXT_DISPLAY, SEPARATOR = 17, 10, 14


def test_view_is_one_container_with_blocks_in_order():
    view = build_view([Text("## 제목\n요약"), Divider(), Text("### 절\n내용")])
    (container,) = view.to_components()
    assert container["type"] == CONTAINER
    assert container["accent_color"] == ACCENT_COLOUR
    assert [c["type"] for c in container["components"]] == [TEXT_DISPLAY, SEPARATOR, TEXT_DISPLAY]
    assert container["components"][0]["content"] == "## 제목\n요약"
    assert container["components"][1]["divider"] is True


def test_view_has_nothing_to_dispatch():
    view = build_view([Text("x")])
    assert not view.is_dispatchable()
    view.stop()  # safe on a view that was never sent
