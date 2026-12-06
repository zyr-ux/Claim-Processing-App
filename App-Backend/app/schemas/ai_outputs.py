from typing import Literal
from pydantic import BaseModel,Field
class VisualDamageObservation(BaseModel):
 image_id:str; component:str; damage_type:str; severity:Literal["minor","moderate","severe","unclear"]; visible_evidence:str=Field(min_length=5); uncertainty:str; hidden_damage_assessed:Literal[False]=False
class DamageAnalysis(BaseModel):
 observations:list[VisualDamageObservation]; overall_limitations:list[str]; request_more_images:bool; rationale:str
class AssessmentNarrative(BaseModel):
 plain_language_summary:str; facts_used:list[str]; unresolved_questions:list[str]; next_action:Literal["provide_information","adjuster_review","supervisor_review","no_action"]
