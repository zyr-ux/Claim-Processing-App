from email_validator import validate_email


def normalize_email(value: str) -> str:
    return validate_email(
        value.strip(), check_deliverability=False, test_environment=True
    ).normalized.lower()
