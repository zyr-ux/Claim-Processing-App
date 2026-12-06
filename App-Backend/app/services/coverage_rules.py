from dataclasses import dataclass
from typing import Literal
@dataclass
class RuleResult:
 outcome:Literal["covered","excluded","unclear"]; rule_id:str; explanation:str; missing_facts:list[str]
def assess_coverage(claim_facts:dict,policy:dict)->list[RuleResult]:
 # TODO: implement all clauses in POLICY_PACK. Missing/conflicting facts => unclear. Never call LLM.
 raise NotImplementedError
