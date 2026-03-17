from fastapi import APIRouter
from . import zoho

# Create the main integrations router
integrations_router = APIRouter()

# Include Zoho routes
integrations_router.include_router(zoho.router, prefix="/zoho", tags=["Zoho"])

# Export the router
__all__ = ["integrations_router"]
