from fastapi import APIRouter

from .checkout import router as checkout_router
from .invoice import router as invoice_router
from .plan import router as plan_router
from .subscription import router as subscription_router
from .webhook import router as webhook_router
from .overage import router as overage_router
from .usage import router as usage_router
# Create the main admin router
billing_router = APIRouter(tags=["Billing"])

# Include all admin module routers
billing_router.include_router(plan_router, prefix="/plan", tags=["Billing - Plan"])
billing_router.include_router(checkout_router, prefix="/checkout", tags=["Billing - Checkout"])
billing_router.include_router(webhook_router, prefix="/webhook", tags=["Billing - Webhook"])
billing_router.include_router(subscription_router, prefix="/subscription", tags=["Billing - Subscription"])
billing_router.include_router(invoice_router, prefix="/invoice", tags=["Billing - Invoice"])
billing_router.include_router(usage_router, prefix="/usage", tags=["Billing - Usage"])
# Export the combined router
__all__ = ["billing_router"]
