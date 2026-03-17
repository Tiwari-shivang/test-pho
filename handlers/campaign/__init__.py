from fastapi import APIRouter
from . import crud, runner

# Create the main admin router
campaign_router = APIRouter(tags=["Campaign"])

# Include all admin module routers
campaign_router.include_router(crud.router, prefix="", tags=["Campaign - Crud"])
campaign_router.include_router(runner.router, prefix="/run", tags=["Campaign - Runner"])

# Export the combined router
__all__ = ["campaign_router"]
