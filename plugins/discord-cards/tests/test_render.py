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


# --- timelines -----------------------------------------------------------


def test_run_of_time_range_lines_becomes_an_aligned_table():
    source = "12:00~13:00 점심  \n14:54 ~ 18:30 **빈 시간**\n19:30~01:00 빈 시간 (다음 날 새벽까지)"
    assert texts(render_blocks(source)) == [
        "```\n12:00~13:00  점심\n14:54~18:30  빈 시간\n19:30~01:00  빈 시간 (다음 날 새벽까지)\n```"
    ]


def test_timeline_is_divided_from_the_text_that_introduces_it():
    source = "## 오늘 일정\n\n등록된 일정은 없어요.\n\n12:00~13:00 점심\n18:30~19:30 저녁\n\n-# 01:00은 다음 날 새벽"
    assert render_blocks(source) == [
        Text("## 오늘 일정\n등록된 일정은 없어요."),
        Divider(),
        Text("```\n12:00~13:00  점심\n18:30~19:30  저녁\n```\n\n-# 01:00은 다음 날 새벽"),
    ]


def test_timeline_right_after_a_heading_gets_no_divider():
    assert render_blocks("## 오늘\n\n9:00~9:30 준비\n9:30~10:00 이동") == [
        Text("## 오늘\n```\n9:00~9:30   준비\n9:30~10:00  이동\n```")
    ]


def test_timeline_in_list_items_and_other_dashes():
    source = "- 09:00-10:30 수업\n- 13:00–14:00 회의"
    assert texts(render_blocks(source)) == ["```\n09:00~10:30  수업\n13:00~14:00  회의\n```"]


def test_lines_around_a_timeline_run_stay_text():
    source = "오전:\n09:00~10:00 수업\n10:00~11:00 과제\n그 뒤는 비어 있어요."
    assert render_blocks(source) == [
        Text("오전:"),
        Divider(),
        Text("```\n09:00~10:00  수업\n10:00~11:00  과제\n```\n\n그 뒤는 비어 있어요."),
    ]


def test_single_time_range_line_is_marked_inline():
    assert texts(render_blocks("## 다음 일정\n\n12:00~13:00 점심")) == ["## 다음 일정\n`12:00~13:00` 점심"]


def test_time_range_in_the_middle_of_a_line_is_left_alone():
    source = "회의는 12:00~13:00 입니다.\n`12:00~13:00` 이미 표시됨"
    assert texts(render_blocks(source)) == [source]


def test_too_wide_timeline_stays_text():
    source = "12:00~13:00 " + "가" * 20 + "\n13:00~14:00 회의"
    assert texts(render_blocks(source)) == ["`12:00~13:00` " + "가" * 20 + "\n`13:00~14:00` 회의"]


# --- tables ---------------------------------------------------------------


def test_narrow_table_is_aligned_in_a_code_block():
    source = "|  | 수량 | 상태 |\n| --- | --- | --- |\n| 샘플 A | 3개 | 완료 |\n| 샘플 B | 5개 | 대기 |"
    assert texts(render_blocks(source)) == [
        "```\n        수량  상태\n샘플 A  3개   완료\n샘플 B  5개   대기\n```"
    ]


def test_aligned_table_cells_are_plain_text():
    source = "| 시간 | 일정 |\n| --- | --- |\n| 12:00~13:00 | **점심** |\n| 15:00~16:00 | [회의](https://example.com) `B1` |"
    assert texts(render_blocks(source)) == [
        "```\n시간         일정\n12:00~13:00  점심\n15:00~16:00  회의 B1\n```"
    ]


def test_aligned_table_pads_short_rows_and_wide_characters():
    source = "| a | 한글 | c |\n| --- | --- | --- |\n| 1 | x |\n| 22 | 가나다 | z |"
    assert texts(render_blocks(source)) == ["```\na   한글    c\n1   x\n22  가나다  z\n```"]


def test_table_is_divided_from_the_text_that_introduces_it():
    source = "## 비교\n\n요약.\n\n| 이름 | 값 |\n| --- | --- |\n| A | 1 |\n\n결론 문장.\n\n### 다음\n\n끝"
    assert render_blocks(source) == [
        Text("## 비교\n요약."),
        Divider(),
        Text("```\n이름  값\nA     1\n```\n\n결론 문장."),
        Divider(),
        Text("### 다음\n끝"),
    ]


def test_wide_table_rows_become_labelled_groups():
    source = "| 모델 | 메모리 | 속도 | 용도 |\n| --- | --- | --- | --- |\n| Qwen 8B | 6 GB | 빠름 | 코딩과 범용 작업 |\n| Gemma 4B | 3 GB | 매우 빠름 | 요약과 분류 |"
    assert texts(render_blocks(source)) == [
        "**Qwen 8B**\n- 메모리: 6 GB\n- 속도: 빠름\n- 용도: 코딩과 범용 작업\n\n"
        "**Gemma 4B**\n- 메모리: 3 GB\n- 속도: 매우 빠름\n- 용도: 요약과 분류"
    ]


def test_wide_table_with_long_values_becomes_bullets():
    source = (
        "| 항목 | 설명 | 비고 |\n| --- | --- | --- |\n"
        "| 계획 | 내일 할 일을 시간대별로 배치한 초안입니다 | 승인 후 캘린더에 반영됩니다 |"
    )
    assert texts(render_blocks(source)) == [
        "**계획**\n- 설명: 내일 할 일을 시간대별로 배치한 초안입니다\n- 비고: 승인 후 캘린더에 반영됩니다"
    ]


def test_wide_two_column_table_is_a_key_value_list():
    source = "| 항목 | 값 |\n| --- | --- |\n| 상태 | **완료**했고 내일 다시 확인할 예정입니다. 변경 사항은 없습니다 |"
    assert texts(render_blocks(source)) == ["- **상태**: **완료**했고 내일 다시 확인할 예정입니다. 변경 사항은 없습니다"]


def test_wide_table_with_empty_cells_skips_them():
    source = "| 이름 | 수량 | 상태 | 메모 |\n| --- | --- | --- | --- |\n| A | 3 |  | 이번 주 안에 다시 주문해야 합니다 |\n|  | 5 | 대기 |  |"
    assert texts(render_blocks(source)) == [
        "**A**\n- 수량: 3\n- 메모: 이번 주 안에 다시 주문해야 합니다\n\n**—**\n수량 **5** · 상태 **대기**"
    ]


# --- limits ---------------------------------------------------------------


def test_fits_checks_text_length_and_component_count():
    assert fits([Text("a" * MAX_TEXT_CHARS)])
    assert not fits([Text("a" * (MAX_TEXT_CHARS + 1))])
    assert not fits([Text("a" * 2500), Divider(), Text("b" * 2500)])
    assert fits([Text("x")] * (MAX_COMPONENTS - 1))
    assert not fits([Text("x")] * MAX_COMPONENTS)
    assert not fits([])
