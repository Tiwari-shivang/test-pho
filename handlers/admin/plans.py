from fastapi import APIRouter, HTTPException, Depends, Request, Security
from typing import List, Optional, Dict, Any
import logging
from datetime import datetime
from models.stripe import Plan, CreatePlanRequest, UpdatePlanRequest, PlanFeatures, PlanList
from models.subscription import Subscription
from services.stripe.plan_service import stripe_plan_service
from services.firestore_service import get_filtered_documents, get_document_by_id, update_document
from config.config import settings
from pydantic import BaseModel
from middleware.admin_auth import get_current_admin
from models.admin import Admin
from middleware.user_auth import get_current_user
from models.response import APIResponse
from services.stripe.subscription import subscription_service
logger = logging.getLogger(__name__)
router = APIRouter()

class UpdatePlanForCompanyRequest(BaseModel):
    assigned_company_ids: List[str]

@router.post("")
async def create_plan(
    plan_request: CreatePlanRequest,
    request: Request,
    current_admin: Admin = Security(get_current_admin)
):
    """Create a complete billing plan with base product, meters, and add-ons"""
    try:
        result = await stripe_plan_service.create_complete_plan(plan_request)
        return {
            "success": True,
            "message": "Plan created successfully",
            "data": result
        }
    except Exception as e:
        logger.error(f"Error creating plan: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("", response_model=Dict[str, Any])
async def get_plans(
    request: Request,
    company_id: Optional[str] = None,
    current_admin: Admin = Security(get_current_admin)
):
    """Get all plans or plans for a specific company"""
    try:
        filters = []
        if company_id:
            filters.append({
                "field": "assigned_company_ids",
                "operator": "array-contains",
                "value": company_id
            })
        
        filters.append({
            "field": "is_active",
            "operator": "==",
            "value": True
        })
        
        plans = await get_filtered_documents(
            collection=settings.PLAN_COLLECTION,
            model=PlanList,
            filters=filters
        )
        plans = [plan.model_dump() for plan in plans]
        return {
            "success": True,
            "data": plans,
            "count": len(plans)
        }
    except Exception as e:
        logger.error(f"Error retrieving plans: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{plan_id}", response_model=Dict[str, Any])
async def get_plan(plan_id: str, request: Request, current_admin: Admin = Security(get_current_admin)):
    """Get a specific plan by ID"""
    try:
        plan = await stripe_plan_service.get_plan(plan_id)
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        
        return {
            "success": True,
            "data": plan
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrieving plan {plan_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    
@router.put("/{plan_id}")
async def update_plan(plan_id: str, plan: UpdatePlanRequest, request: Request, current_admin: Admin = Security(get_current_admin)):
    """Update a plan"""
    try:
        existing_plan = await get_document_by_id(settings.PLAN_COLLECTION, plan_id, Plan)
        if not existing_plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        
        updates = {}
        if plan.name:
            updates["name"] = plan.name
        if plan.description:
            updates["description"] = plan.description

        if updates:
            await update_document(settings.PLAN_COLLECTION, plan_id, updates)
        return {
            "success": True,
            "message": "Plan updated successfully"
        }
    except Exception as e:
        logger.error(f"Error updating plan {plan_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    
@router.put("/{plan_id}/companies")
async def update_plan_for_company(plan_id: str, data: UpdatePlanForCompanyRequest, request: Request, current_admin: Admin = Security(get_current_admin)):
    """Update a plan for a specific company"""
    try:
        plan = await get_document_by_id(settings.PLAN_COLLECTION, plan_id, Plan)
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        
        if not plan.is_active:
            raise HTTPException(status_code=400, detail="Plan is not active and cannot be assigned to companies")
        
        await update_document(settings.PLAN_COLLECTION, plan_id, {
            "assigned_company_ids": data.assigned_company_ids,
            "updated_at": datetime.now().isoformat()
        })

        return {
            "success": True,
            "message": "Plan updated successfully"
        }
    except Exception as e:
        logger.error(f"Error assigning plan to companies: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/{plan_id}")
async def delete_plan(plan_id: str, request: Request, current_admin: Admin = Security(get_current_admin)):
    """Delete a plan (Note: This only removes from Firestore, not Stripe)"""
    try:
        # Check if plan exists
        existing_plan = await stripe_plan_service.get_plan(plan_id)
        if not existing_plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        
        # Check if plan is active
        if not existing_plan.is_active:
            raise HTTPException(status_code=400, detail="Plan is not active and cannot be deleted")
        
        # Check if plan has any active subscriptions
        get_active_subscriptions = await get_filtered_documents(settings.SUBSCRIPTION_COLLECTION, filters=[
            {"field": "plan_id", "operator": "==", "value": plan_id},
            {"field": "status", "operator": "==", "value": "active"},
            {"field": "cancel_at_period_end", "operator": "==", "value": False}
        ],
        model=Subscription)
        
        for subscription in get_active_subscriptions:
            stripe_subscription = subscription_service.cancel_subscription(subscription.stripe_subscription_id, cancel_at_period_end=True)
            if not stripe_subscription:
                logger.error(f"Failed to cancel subscription {subscription.stripe_subscription_id} for plan {subscription.plan_id}")
        
        success = await stripe_plan_service.update_plan(plan_id, {
            "is_active": False,
            "deleted_at": datetime.now().isoformat()
        })
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete plan")
        
        return {
            "success": True,
            "message": "Plan marked as inactive"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting plan {plan_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    