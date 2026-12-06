from pydantic import BaseModel, Field

class ChatJobInput(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ImageObservationJobInput(BaseModel):
    evidence_id: str = Field(min_length=1, max_length=36)


class AIJobRead(BaseModel):
    id: str
    claim_id: str
    kind: str
    status: str
    attempts: int
    result: dict | None
    error_code: str | None

    model_config = {"from_attributes": True}


