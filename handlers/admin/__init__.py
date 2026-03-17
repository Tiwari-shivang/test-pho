from fastapi import APIRouter
from . import assistant, action, call, company, members, phone_number, auth, profile, plans

# Create the main admin router
admin_router = APIRouter(tags=["Admin"])

# Include all admin module routers
admin_router.include_router(assistant.router, prefix="/assistants", tags=["Admin - Assistants"])
admin_router.include_router(action.router, prefix="/actions", tags=["Admin - Actions"])
admin_router.include_router(call.router, prefix="/calls", tags=["Admin - Calls"])
admin_router.include_router(company.router, prefix="/companies", tags=["Admin - Companies"])
admin_router.include_router(members.router, prefix="/members", tags=["Admin - Members"])
admin_router.include_router(phone_number.router, prefix="/phone-numbers", tags=["Admin - Phone Numbers"])
admin_router.include_router(auth.router, prefix="/auth", tags=["Admin - Auth"])
admin_router.include_router(profile.router, prefix="/profile", tags=["Admin - Profile"])
admin_router.include_router(plans.router, prefix="/plans", tags=["Admin - Plans"])

# Export the combined router
__all__ = ["admin_router"]
