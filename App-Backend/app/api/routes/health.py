from fastapi import APIRouter
router=APIRouter()
@router.get("/health")
def health(): return {"status":"ok","service":"claim-processing"}
@router.get("/ready")
def ready(): return {"status":"not_configured","checks":{"database":"TODO","vector_store":"TODO"}}
