from fastapi import APIRouter

from .smtp import router as smtp_router
# Create the main admin router
accounts_router = APIRouter(tags=["Accounts"])

# Include all admin module routers
accounts_router.include_router(smtp_router, prefix="/smtp", tags=["Accounts - Settings"])
# Export the combined router
__all__ = ["accounts_router"]
