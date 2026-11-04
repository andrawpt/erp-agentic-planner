from fastapi import APIRouter
from app.api.v1.endpoints import health, llm, bpmn, rag, plan

api_v1_router = APIRouter()

api_v1_router.include_router(health.router)
api_v1_router.include_router(llm.router)
api_v1_router.include_router(bpmn.router)
api_v1_router.include_router(rag.router)
api_v1_router.include_router(plan.router)
