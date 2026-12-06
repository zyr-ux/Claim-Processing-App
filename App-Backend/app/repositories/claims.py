class ClaimRepository:
 def __init__(self,session): self.session=session
 def get_for_actor(self,claim_id,actor):
  # TODO: include ownership/assignment scope in the DB query itself.
  raise NotImplementedError
 def create(self,payload,actor):
  # TODO: persist claim and audit event atomically.
  raise NotImplementedError
