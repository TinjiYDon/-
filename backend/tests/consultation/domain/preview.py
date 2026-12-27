"""Optional local harness. Does not mutate the team's application or router."""
from fastapi import FastAPI

from app.api.v1.endpoints.learning import router
from app.api.v1.router import api_router
from app.main import lifespan

app = FastAPI(lifespan=lifespan)
app.include_router(api_router, prefix="/api/v1")
app.include_router(router, prefix="/api/v1")
