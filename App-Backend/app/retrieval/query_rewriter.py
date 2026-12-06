import re


def rewrite_policy_query(question: str, claim_context: dict) -> str:
    if not question.strip() or len(question) > 2000:
        raise ValueError("Question must contain 1 to 2000 characters")
    replacements = {
        r"\bmy claim\b": "this claim",
        r"\bthis accident\b": "the incident",
        r"\bmy car\b": "the scheduled vehicle",
    }
    rewritten = question.strip()
    for pattern, replacement in replacements.items():
        rewritten = re.sub(pattern, replacement, rewritten, flags=re.IGNORECASE)
    return rewritten
