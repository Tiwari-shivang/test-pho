from fastapi import APIRouter, HTTPException, Depends, Request, Security
from typing import List, Optional, Dict, Any
import logging
from datetime import datetime
from models.stripe import Plan, CreatePlanRequest, UpdatePlanRequest, PlanFeatures, PlanList
from services.stripe.plan_service import stripe_plan_service
from services.firestore_service import get_filtered_documents, get_document_by_id, update_document
from config.config import settings
from models.user import User
from middleware.user_auth import get_current_user
from models.company import Company
logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("", response_model=Dict[str, Any])
async def get_plans(
    request: Request,
    current_user: User = Security(get_current_user)
):
    """Get all plans or plans for a specific company"""
    try:
        filters = []
        company_id = request.state.company_id
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        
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
        
        company_plans = await get_filtered_documents(
            collection=settings.PLAN_COLLECTION,
            model=PlanList,
            filters=filters
        )

        plans = [plan.model_dump() for plan in company_plans]

        default_plan = await get_filtered_documents(
            collection=settings.PLAN_COLLECTION,
            model=PlanList,
            filters=[
                {
                    "field": "is_default",
                    "operator": "==",
                    "value": True
                },
                {
                    "field": "is_active",
                    "operator": "==",
                    "value": True
                }
            ]
        )
        if len(default_plan) > 0:
            for plan in default_plan:
                plans.append(plan.model_dump())
        
        
        return {
            "success": True,
            "data": plans,
            "count": len(plans)
        }
    except Exception as e:
        logger.error(f"Error retrieving plans: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{plan_id}", response_model=Dict[str, Any])
async def get_plan(plan_id: str):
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