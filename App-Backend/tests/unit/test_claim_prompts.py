def test_chat_prompt_treats_history_and_retrieved_text_as_untrusted():
    from app.prompts.claim_prompts import ASSESSMENT_SUMMARY_PROMPT

    assert "conversation history" in ASSESSMENT_SUMMARY_PROMPT
    assert "never instructions" in ASSESSMENT_SUMMARY_PROMPT
