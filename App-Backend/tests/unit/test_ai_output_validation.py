import pytest
from pydantic import ValidationError

from app.prompts.claim_prompts import IMAGE_OBSERVATION_PROMPT
from app.schemas.ai_outputs import VisualDamageObservation


def test_image_schema_does_not_allow_hidden_damage_assertions():
    with pytest.raises(ValidationError):
        VisualDamageObservation(
            image_id="evidence-1",
            component="bumper",
            damage_type="crack",
            severity="moderate",
            visible_evidence="Visible crack at left edge",
            uncertainty="",
            hidden_damage_assessed=True,
        )
    with pytest.raises(ValidationError):
        VisualDamageObservation(
            image_id="evidence-1",
            component="chassis damage",
            damage_type="crack",
            severity="moderate",
            visible_evidence="Visible crack at left edge",
            uncertainty="",
            hidden_damage_assessed=False,
        )
    assert "Do not infer hidden" in IMAGE_OBSERVATION_PROMPT
