def test_short_term_context_is_bounded_by_turns_and_characters():
    from app.memory.short_term import build_short_term_context

    messages = [{"role": "user", "content": f"question-{index}"} for index in range(12)]
    result = build_short_term_context(messages)
    assert len(result) == 8
    assert result[0]["content"] == "question-4"
    assert (
        len(
            build_short_term_context([{"role": "user", "content": "x" * 20_000}])[0][
                "content"
            ]
        )
        == 8_000
    )
