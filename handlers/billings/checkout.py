from fastapi import APIRouter, HTTPException, Request, Security, Query
from typing import List, Optional, Dict, Any
import logging
import stripe
from datetime import datetime
from pydantic import BaseModel, EmailStr
from services.firestore_service import get_filtered_documents
from models.stripe import Plan
from models.subscription import Subscription

from services.stripe.plan_service import stripe_plan_service
from services.stripe.stripe_service import stripe_service
from services.firestore_service import get_document_by_id, add_document, update_document
from config.config import settings
from models.company import Company
from models.user import User
from middleware.auth import check_permission, jwt_required
from middleware.user_auth import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter()

# Configure Stripe
stripe.api_key = settings.STRIPE_SECRET_KEY


class CheckoutResponse(BaseModel):
    checkout_url: str
    session_id: str
    customer_id: str

@router.get("/{plan_id}", response_model=CheckoutResponse, tags=["Billing"])
@jwt_required
@check_permission("manage_billing")
async def create_checkout_session(
    plan_id: str,
    request: Request,
    currency: str = Query(default="usd", description="Currency code (e.g. usd, eur)"),
    current_user: User = Security(get_current_user)
):
    """Create a Stripe checkout session for plan subscription"""
    try:
        plan = await stripe_plan_service.get_plan(plan_id)
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        
        if plan.currency_options and currency.lower() not in plan.currency_options.keys():
            raise HTTPException(status_code=400, detail="Currency not supported for this plan")

        company_id = request.state.company_id
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        
        get_active_subscription = await get_filtered_documents(settings.SUBSCRIPTION_COLLECTION, filters=[
            {
                "field": "company_id",
                "operator": "==",
                "value": company_id
            },
            {
                "field": "status",
                "operator": "==",
                "value": "active"
            }
        ], model=Subscription)

        if len(get_active_subscription) > 0:
            raise HTTPException(status_code=400, detail="Company already has an active subscription")
        
        customer_id = company.stripe_customer_id
        if not customer_id:
            customer = stripe.Customer.create(
                email=company.billing_email,
                name=company.name,
            )
            customer_id = customer.id

            await update_document(settings.COMPANY_COLLECTION, company_id, {"stripe_customer_id": customer_id})

        
        # Create checkout session
        checkout_session = stripe.checkout.Session.create(
            customer=customer_id,
            payment_method_types=["card"],
            adaptive_pricing={
                "enabled": True
            },
            automatic_tax={"enabled": True},
            currency=currency.lower(),
            line_items = [{
                "price": plan.stripe_price_id,
                "quantity": 1,
            }],
            mode="subscription",
            success_url=f"https://{settings.DOMAIN}/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"https://{settings.DOMAIN}/billing/cancel",
            allow_promotion_codes=True,
            billing_address_collection="required",
            customer_update={
                "address": "auto",
                "name": "auto"
            },
            metadata={
                "plan_id": plan_id,
                "company_id": company_id,
                "user_id": current_user.id,
            }
        )
        
        return CheckoutResponse(
            checkout_url=checkout_session.url,
            session_id=checkout_session.id,
            customer_id=customer_id,
        )
        
    except stripe.error.StripeError as e:
        logger.error(f"Stripe error creating checkout session: {e}")
        raise HTTPException(status_code=400, detail=f"Payment processing error: {str(e)}")
    except Exception as e:
        logger.error(f"Error creating checkout session: {e}")
        raise HTTPException(status_code=500, detail=str(e))
