from discord_cards.render import (
    MAX_COMPONENTS,
    MAX_TEXT_CHARS,
    Divider,
    Text,
    fits,
    is_card_worthy,
    render_blocks,
)


def texts(blocks):
    return [b.content for b in blocks if isinstance(b, Text)]


# --- is_card_worthy -------------------------------------------------------


def test_plain_conversation_is_not_a_card():
    assert not is_card_worthy("네, 내일 오전으로 옮겨 둘게요.")
    assert not is_card_worthy("- 우유\n- 달걀")
    assert not is_card_worthy("")


def test_heading_or_table_makes_a_card():
    assert is_card_worthy("## 오늘 일정\n\n없음")
    assert is_card_worthy("| 이름 | 수량 |\n| --- | --- |\n| A | 3 |")


def test_deep_heading_alone_is_not_a_card():
    assert not is_card_worthy("#### 참고\n\n본문")


def test_two_time_range_lines_make_a_card():
    assert is_card_worthy("12:00~13:00 점심\n18:30~19:30 저녁")
    assert is_card_worthy("- 12:00~13:00 점심\n- 18:30~19:30 저녁")
    assert not is_card_worthy("회의는 12:00~13:00 입니다.")
    assert not is_card_worthy("12:00~13:00 점심")


def test_structure_inside_code_fence_does_not_count():
    fenced = "```\n## not a heading\n12:00~13:00 a\n13:00~14:00 b\n| a | b |\n| - | - |\n```"
    assert not is_card_worthy(fenced)


# --- sections and dividers ------------------------------------------------


def test_sections_are_split_by_dividers():
    blocks = render_blocks("## 제목\n\n요약 문장.\n\n### 첫째\n\n내용 1\n\n### 둘째\n\n내용 2")
    assert blocks == [
        Text("## 제목\n요약 문장."),
        Divider(),
        Text("### 첫째\n내용 1"),
        Divider(),
        Text("### 둘째\n내용 2"),
    ]


def test_heading_right_after_heading_gets_no_divider():
    blocks = render_blocks("## 제목\n\n### 소제목\n\n내용")
    assert blocks == [Text("## 제목\n### 소제목\n내용")]


def test_text_before_first_heading_is_kept_and_divided():
    blocks = render_blocks("먼저 한 줄.\n\n## 제목\n\n내용")
    assert blocks == [Text("먼저 한 줄."), Divider(), Text("## 제목\n내용")]


def test_rules_become_dividers_without_duplicates_or_edges():
    blocks = render_blocks("---\n\n위\n\n---\n\n---\n\n## 아래\n\n끝\n\n---")
    assert blocks == [Text("위"), Divider(), Text("## 아래\n끝")]


def test_heading_levels_are_mapped_to_what_discord_renders():
    assert texts(render_blocks("# 큰 제목")) == ["## 큰 제목"]
    assert texts(render_blocks("### 셋째")) == ["### 셋째"]
    assert texts(render_blocks("## 제목\n\n#### **넷째**\n\n본문")) == ["## 제목\n**넷째**\n본문"]


def test_paragraphs_are_joined_with_blank_lines():
    assert texts(render_blocks("## 제목\n\n첫 문단\n\n둘째 문단")) == ["## 제목\n첫 문단\n\n둘째 문단"]


def test_lists_quotes_and_inline_markdown_pass_through():
    source = "## 할 일\n\n- **ERD** 정리\n  - 하위 항목\n- `코드` 확인\n\n> 인용 [링크](https://example.com)"
    assert texts(render_blocks(source)) == [
        "## 할 일\n- **ERD** 정리\n  - 하위 항목\n- `코드` 확인\n\n> 인용 [링크](https://example.com)"
    ]


def test_code_fence_is_untouched():
    fence = "```python\n# 12:00~13:00 not a time line\n| a | b |\nprint('x')\n```"
    assert texts(render_blocks(f"## 코드\n\n{fence}")) == [f"## 코드\n{fence}"]


def test_empty_input_gives_no_blocks():
    assert render_blocks("") == []
    assert render_blocks("  \n\n ") == []


# --- time ranges ----------------------------------------------------------


def test_leading_time_ranges_are_put_in_inline_code():
    source = "12:00~13:00 점심\n14:54 ~ 18:30 빈 시간\n19:30~01:00 빈 시간 (다음 날 새벽까지)"
    assert texts(render_blocks(source)) == [
        "`12:00~13:00` 점심\n`14:54~18:30` 빈 시간\n`19:30~01:00` 빈 시간 (다음 날 새벽까지)"
    ]


def test_time_ranges_in_list_items_and_other_dashes():
    source = "- 09:00-10:30 수업\n- 13:00–14:00 회의"
    assert texts(render_blocks(source)) == ["- `09:00~10:30` 수업\n- `13:00~14:00` 회의"]
    assert texts(render_blocks("1. 8:30~9:00 준비\n2. 9:00~9:30 이동")) == [
        "1. `8:30~9:00` 준비\n2. `9:00~9:30` 이동"
    ]


def test_time_range_in_the_middle_of_a_line_is_left_alone():
    source = "회의는 12:00~13:00 입니다.\n`12:00~13:00` 이미 표시됨"
    assert texts(render_blocks(source)) == [source]


# --- tables ---------------------------------------------------------------


def test_short_table_rows_fit_on_one_line():
    source = "| 모델 | 메모리 | 속도 |\n| --- | --- | --- |\n| Qwen 8B | 6 GB | 빠름 |\n| Gemma 4B | 3 GB | 매우 빠름 |"
    assert texts(render_blocks(source)) == [
        "**Qwen 8B**\n메모리 **6 GB** · 속도 **빠름**\n\n**Gemma 4B**\n메모리 **3 GB** · 속도 **매우 빠름**"
    ]


def test_long_table_rows_become_bullets():
    source = (
        "| 항목 | 설명 | 비고 |\n| --- | --- | --- |\n"
        "| 계획 | 내일 할 일을 시간대별로 배치한 초안입니다 | 승인 후 캘린더에 반영됩니다 |"
    )
    assert texts(render_blocks(source)) == [
        "**계획**\n- 설명: 내일 할 일을 시간대별로 배치한 초안입니다\n- 비고: 승인 후 캘린더에 반영됩니다"
    ]


def test_two_column_table_is_a_key_value_list():
    source = "| 항목 | 값 |\n| --- | --- |\n| 수량 | 3개 |\n| 상태 | **완료** |"
    assert texts(render_blocks(source)) == ["- **수량**: 3개\n- **상태**: **완료**"]


def test_table_with_empty_cells_skips_them():
    source = "| 이름 | 수량 | 상태 |\n| --- | --- | --- |\n| A | 3 |  |\n|  | 5 | 대기 |"
    assert texts(render_blocks(source)) == ["**A**\n수량 **3**\n\n**—**\n수량 **5** · 상태 **대기**"]


def test_block_after_a_table_is_not_lost():
    source = "## 비교\n\n| 이름 | 값 |\n| --- | --- |\n| A | 1 |\n\n결론 문장.\n\n### 다음\n\n끝"
    assert render_blocks(source) == [
        Text("## 비교\n- **A**: 1\n\n결론 문장."),
        Divider(),
        Text("### 다음\n끝"),
    ]


# --- limits ---------------------------------------------------------------


def test_fits_checks_text_length_and_component_count():
    assert fits([Text("a" * MAX_TEXT_CHARS)])
    assert not fits([Text("a" * (MAX_TEXT_CHARS + 1))])
    assert not fits([Text("a" * 2500), Divider(), Text("b" * 2500)])
    assert fits([Text("x")] * (MAX_COMPONENTS - 1))
    assert not fits([Text("x")] * MAX_COMPONENTS)
    assert not fits([])
