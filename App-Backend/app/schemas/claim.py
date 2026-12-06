from datetime import date,datetime
from enum import Enum
from pydantic import BaseModel,Field,ConfigDict,field_validator
class ClaimStatus(str,Enum):
 draft="draft"; submitted="submitted"; validating="validating"; pending_information="pending_information"; under_assessment="under_assessment"; pending_review="pending_review"; approved_for_progression="approved_for_progression"; returned_for_information="returned_for_information"; escalated="escalated"; closed="closed"
class ClaimCreate(BaseModel):
 policy_number:str=Field(min_length=4,max_length=40)
 vehicle_registration:str=Field(min_length=4,max_length=20)
 incident_date:date
 incident_description:str=Field(min_length=20,max_length=4000)
 incident_location:str=Field(min_length=3,max_length=300)
 driver_name:str=Field(min_length=2,max_length=120)
 third_party_involved:bool
class ClaimRead(ClaimCreate):
 model_config=ConfigDict(from_attributes=True)
 id:str; status:ClaimStatus; created_at:datetime
 @field_validator("vehicle_registration")
 @classmethod
 def normalise(cls,v): return v.strip().upper()
