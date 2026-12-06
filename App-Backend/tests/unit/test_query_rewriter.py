import pytest

from app.retrieval.query_rewriter import rewrite_policy_query


def test_query_rewrite_preserves_known_claim_facts_and_identifiers():
    question = "Does my claim for policy ABC-123 cover this accident?"
    result = rewrite_policy_query(question, {"policy_id": "policy-1"})
    assert result == "Does this claim for policy ABC-123 cover the incident?"
    assert "policy-1" not in result


def test_query_rewrite_rejects_unbounded_input():
    with pytest.raises(ValueError):
        rewrite_policy_query("x" * 2001, {})
