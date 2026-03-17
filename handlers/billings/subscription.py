from fastapi import APIRouter, HTTPException, Request, Security, Path
from typing import List, Optional, Dict, Any
import logging
from datetime import datetime
from pydantic import BaseModel

from models.subscription import Subscription
from models.company import Company
from models.user import User
from models.response import APIResponse
from services.stripe.subscription import subscription_service
from services.firestore_service import get_filtered_documents, get_document_by_id, update_document
from config.config import settings
from middleware.user_auth import get_current_user
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from services.stripe.subscription_sync_service import subscription_sync_service
from services.stripe.plan_service import stripe_plan_service
from models.stripe import Plan
from middleware.auth import check_permission, jwt_required

logger = logging.getLogger(__name__)
router = APIRouter()

class SubscriptionResponse(BaseModel):
    subscription: Optional[Subscription] = None
    message: str

@router.get("", response_model=Dict[str, Any])
@jwt_required
async def get_company_subscription(
    request: Request,
    current_user: User = Security(get_current_user)
):
    """Get active subscription for the company"""
    try:
        company_id = request.state.company_id
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=404,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Get active subscription for the company
        subscriptions = await get_filtered_documents(
            collection=settings.SUBSCRIPTION_COLLECTION,
            filters=[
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
            ],
            model=Subscription
        )
        
        if not subscriptions:
            return JSONResponse(
                status_code=200,
                content=jsonable_encoder(APIResponse(
                    success=True, 
                    message="No active subscription found",
                    data={"subscription": None}
                ))
            )
        
        # Return the first active subscription
        subscription = subscriptions[0]

        plan = await get_document_by_id(settings.PLAN_COLLECTION, subscription.plan_id, Plan)
        if not plan:
            plan = None
        else:
            plan = plan.model_dump()
        
        # Attempt to sync the subscription with Stripe to ensure data is current
        sync_result = await subscription_sync_service.sync_single_subscription(subscription.stripe_subscription_id)
        
        if sync_result["success"]:
            # Sync succeeded, get the updated subscription data
            updated_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription.id, Subscription)
            if updated_subscription:
                subscription = updated_subscription
                logger.info(f"Subscription {subscription.id} synced successfully")
            else:
                logger.warning(f"Could not retrieve updated subscription {subscription.id} after sync")
        else:
            # Sync failed, but we can still return the existing subscription data
            logger.warning(f"Subscription sync failed for {subscription.id}: {sync_result.get('message', 'Unknown error')}")
        
        subscription.plan = plan
        return JSONResponse(
            status_code=200,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Subscription retrieved successfully",
                data={
                    "subscription": subscription.model_dump(),
                    "sync_status": "success" if sync_result["success"] else "failed",
                    "sync_message": sync_result.get("message") if not sync_result["success"] else None,
                }
            ))
        )
        
    except Exception as e:
        logger.error(f"Error retrieving subscription: {e}")
        return JSONResponse(
            status_code=500,
            content=jsonable_encoder(APIResponse(success=False, message=f"Error retrieving subscription: {str(e)}"))
        )

@router.post("/{subscription_id}/cancel", response_model=Dict[str, Any])
@jwt_required
@check_permission("manage_billing")
async def cancel_subscription(
    subscription_id: str = Path(..., description="The subscription ID to cancel"),
    request: Request = None,
    current_user: User = Security(get_current_user)
):
    """Cancel a subscription"""
    try:
        # Check if Stripe service is enabled
        if not subscription_service.enabled:
            return JSONResponse(
                status_code=503,
                content=jsonable_encoder(APIResponse(success=False, message="Stripe service is not enabled"))
            )
        
        company_id = request.state.company_id
        
        # Verify the subscription belongs to the company
        db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
        if not db_subscription:
            return JSONResponse(
                status_code=404,
                content=jsonable_encoder(APIResponse(success=False, message="Subscription not found"))
            )
        
        if db_subscription.company_id != company_id:
            return JSONResponse(
                status_code=403,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to modify this subscription"))
            )
        
        # Cancel the subscription in Stripe
        stripe_subscription = subscription_service.cancel_subscription(subscription_id, cancel_at_period_end=True)
        if not stripe_subscription:
            return JSONResponse(
                status_code=500,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to cancel subscription"))
            )
        
        return JSONResponse(
            status_code=200,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Subscription cancelled successfully",
                data={"subscription_id": subscription_id}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error cancelling subscription {subscription_id}: {e}")
        return JSONResponse(
            status_code=500,
            content=jsonable_encoder(APIResponse(success=False, message=f"Error cancelling subscription: {str(e)}"))
        )

class UpgradeSubscriptionRequest(BaseModel):
    new_plan_id: str

class ChangePlanRequest(BaseModel):
    new_plan_id: str

@router.post("/{subscription_id}/upgrade", response_model=Dict[str, Any])
@jwt_required
@check_permission("manage_billing")
async def upgrade_subscription(
    subscription_id: str = Path(..., description="The subscription ID to upgrade/downgrade"),
    upgrade_request: UpgradeSubscriptionRequest = None,
    request: Request = None,
    current_user: User = Security(get_current_user)
):
    """Upgrade or downgrade a subscription to a new plan with proration"""
    try:
        # Check if Stripe service is enabled
        if not subscription_service.enabled:
            return JSONResponse(
                status_code=503,
                content=jsonable_encoder(APIResponse(success=False, message="Stripe service is not enabled"))
            )
        
        company_id = request.state.company_id
        
        # Verify the subscription belongs to the company
        db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
        if not db_subscription:
            return JSONResponse(
                status_code=404,
                content=jsonable_encoder(APIResponse(success=False, message="Subscription not found"))
            )
        
        if db_subscription.company_id != company_id:
            return JSONResponse(
                status_code=403,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to modify this subscription"))
            )
        
        if db_subscription.status != "active":
            return JSONResponse(
                status_code=400,
                content=jsonable_encoder(APIResponse(success=False, message="Can only upgrade active subscriptions"))
            )
        
        # Check if subscription is set to cancel - if so, upgrading will reactivate it
        if db_subscription.cancel_at_period_end:
            logger.info(f"Subscription {subscription_id} is set to cancel at period end - upgrade will reactivate it")
            
            # Reactivate the subscription first by removing the cancellation
            stripe_subscription = subscription_service.get_subscription(subscription_id)
            if stripe_subscription:
                try:
                    # Remove the cancellation by setting cancel_at_period_end to False
                    updated_stripe_subscription = subscription_service.update_subscription(
                        subscription_id, 
                        {"cancel_at_period_end": False}
                    )
                    
                    # Update our database record
                    await update_document(
                        settings.SUBSCRIPTION_COLLECTION,
                        subscription_id,
                        {
                            "cancel_at_period_end": False,
                            "cancel_at": None,
                            "updated_at": datetime.now().isoformat()
                        }
                    )
                    
                    logger.info(f"Reactivated subscription {subscription_id} before upgrade")
                    
                    # Refresh the subscription data for the upgrade process
                    db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
                    
                except Exception as e:
                    logger.error(f"Error reactivating subscription {subscription_id}: {e}")
                    return JSONResponse(
                        status_code=500,
                        content=jsonable_encoder(APIResponse(success=False, message=f"Error reactivating subscription: {str(e)}"))
                    )
        
        # Get current plan
        from services.stripe.plan_service import stripe_plan_service
        current_plan = await stripe_plan_service.get_plan(db_subscription.plan_id)
        if not current_plan:
            return JSONResponse(
                status_code=404,
                content=jsonable_encoder(APIResponse(success=False, message="Current plan not found"))
            )
        
        # Get new plan
        new_plan = await stripe_plan_service.get_plan(upgrade_request.new_plan_id)
        if not new_plan:
            return JSONResponse(
                status_code=404,
                content=jsonable_encoder(APIResponse(success=False, message="New plan not found"))
            )
        
        # Prevent same plan
        if current_plan.price == new_plan.price:
            return JSONResponse(
                status_code=400,
                content=jsonable_encoder(APIResponse(success=False, message="Cannot change to the same plan"))
            )
        
        # Process the plan change (upgrade or downgrade)
        from services.stripe.subscription_upgrade_service import SubscriptionUpgradeService
        upgrade_service = SubscriptionUpgradeService()
        
        # Determine if it's an upgrade or downgrade
        is_upgrade = new_plan.price > current_plan.price
        change_type = "upgrade" if is_upgrade else "downgrade"
        
        upgrade_result = await upgrade_service.change_subscription_plan(
            subscription_id=subscription_id,
            current_plan=current_plan,
            new_plan=new_plan,
            db_subscription=db_subscription,
            is_upgrade=is_upgrade
        )
        
        if not upgrade_result["success"]:
            return JSONResponse(
                status_code=500,
                content=jsonable_encoder(APIResponse(success=False, message=upgrade_result["message"]))
            )
        
        return JSONResponse(
            status_code=200,
            content=jsonable_encoder(APIResponse(
                success=True,
                message=f"Subscription {change_type}d successfully",
                data=upgrade_result["data"]
            ))
        )
        
    except Exception as e:
        logger.error(f"Error upgrading subscription {subscription_id}: {e}")
        return JSONResponse(
            status_code=500,
            content=jsonable_encoder(APIResponse(success=False, message=f"Error upgrading subscription: {str(e)}"))
        )