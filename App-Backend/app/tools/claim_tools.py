# TODO typed wrappers around services/repositories. Actor comes from authenticated server context.
def get_claim(claim_id,actor): raise NotImplementedError
def validate_claim_completeness(claim_id,actor): raise NotImplementedError
def search_policy_clauses(claim_id,question,actor): raise NotImplementedError
def check_policy_coverage(claim_id,actor): raise NotImplementedError
def calculate_repair_estimate(claim_id,actor): raise NotImplementedError
def request_additional_evidence(claim_id,checklist,due_date,actor,reason): raise NotImplementedError
def update_claim_status(claim_id,target_status,actor,reason,idempotency_key): raise NotImplementedError
def create_review_decision(claim_id,decision,rationale,actor): raise NotImplementedError
