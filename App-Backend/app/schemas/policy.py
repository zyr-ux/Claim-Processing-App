from pydantic import BaseModel, Field, model_validator


class PolicySearchInput(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    candidate_limit: int = Field(default=20, ge=1, le=100)
    result_limit: int = Field(default=5, ge=1, le=20)

    @model_validator(mode="after")
    def result_limit_fits_candidate_limit(self) -> "PolicySearchInput":
        if self.result_limit > self.candidate_limit:
            raise ValueError("result_limit must not exceed candidate_limit")
        return self


class PolicyCitation(BaseModel):
    policy_id: str
    version: str
    source_sha256: str
    section: str
    page_number: int = Field(ge=1)
    excerpt: str


class PolicySearchResult(BaseModel):
    chunk_id: str
    content: str
    citation: PolicyCitation
    original_rank: int
    rerank_score: float
