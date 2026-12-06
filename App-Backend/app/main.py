from fastapi import FastAPI
from app.api.routes.health import router as health_router
app = FastAPI(title="Motor Claim Processing Assistant", version="1.0.0")
app.include_router(health_router, prefix="/api/v1")
# TODO: include authenticated claim/evidence/chat/review/admin routers.
