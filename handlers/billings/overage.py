from fastapi import APIRouter, HTTPException, Request, Security, BackgroundTasks
from typing import Dict, Any, List
import logging
from datetime import datetime
from services.stripe.invoice import stripe_service
from models.user import User
from models.company import Company
from models.subscription import Subscription
from models.stripe import Plan
from services.firestore_service import get_document_by_id, get_filtered_documents
from config.config import settings
from middleware.user_auth import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter()

@router.post("/check-all")
async def check_all_overages(background_tasks: BackgroundTasks):
    """
    Check all companies for usage overages and create invoices.
    This endpoint should be called periodically (e.g., by a cron job).
    """
    try:
        # Run the overage check in background
        background_tasks.add_task(run_overage_check)
        
        return {
            "success": True,
            "message": "Overage check started in background"
        }
        
    except Exception as e:
        logger.error(f"Error starting overage check: {e}")
        raise HTTPException(status_code=500, detail=str(e))

async def run_overage_check():
    """Background task to run overage checks"""
    try:
        results = await stripe_service.check_and_bill_all_overages()
        logger.info(f"Overage check completed: {results}")
        return results
    except Exception as e:
        logger.error(f"Error in background overage check: {e}")

@router.get("/company/{company_id}/usage-summary")
async def get_company_usage_summary(
    company_id: str,
    current_user: User = Security(get_current_user)
):
    """
    Get usage summary for a specific company showing current usage vs quotas.
    """
    try:
        # Verify user has access to this company
        if current_user.company != company_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        summary = await stripe_service.get_company_usage_summary(company_id)
        
        return {
            "success": True,
            "data": summary
        }
        
    except Exception as e:
        logger.error(f"Error getting usage summary for company {company_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/my-usage")
async def get_my_usage_summary(
    request: Request,
    current_user: User = Security(get_current_user)
):
    """
    Get usage summary for the current user's company.
    """
    try:
        company_id = request.state.company_id
        summary = await stripe_service.get_company_usage_summary(company_id)
        
        return {
            "success": True,
            "data": summary
        }
        
    except Exception as e:
        logger.error(f"Error getting usage summary for user's company: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/company/{company_id}/check-overage")
async def check_company_overage(
    company_id: str,
    current_user: User = Security(get_current_user)
):
    """
    Check overage for a specific company and create invoice if needed.
    """
    try:
        # Verify user has access to this company
        if current_user.company != company_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Get company, subscription, and plan
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        
        # Get active subscription
        subscriptions = await get_filtered_documents(
            settings.SUBSCRIPTION_COLLECTION,
            filters=[
                {"field": "company_id", "operator": "==", "value": company_id},
                {"field": "status", "operator": "==", "value": "active"}
            ],
            model=Subscription
        )
        
        if not subscriptions:
            raise HTTPException(status_code=404, detail="No active subscription found")
        
        subscription = subscriptions[0]
        
        # Get plan
        plan = await get_document_by_id(settings.PLAN_COLLECTION, subscription.plan_id, Plan)
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        
        # Check for overages
        overage_result = await stripe_service._check_and_create_overage_invoice(company, subscription, plan)
        
        return {
            "success": True,
            "data": {
                "company_id": company_id,
                "company_name": company.name,
                "has_overages": overage_result["has_overages"],
                "invoice_created": overage_result["invoice_created"],
                "total_amount": overage_result["total_amount"]
            }
        }
        
    except Exception as e:
        logger.error(f"Error checking overage for company {company_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/stats")
async def get_overage_stats():
    """
    Get statistics about usage and overages across all companies.
    This endpoint is for admin use.
    """
    try:
        # Get all active subscriptions
        active_subscriptions = await get_filtered_documents(
            settings.SUBSCRIPTION_COLLECTION,
            filters=[
                {"field": "status", "operator": "==", "value": "active"}
            ],
            model=Subscription
        )
        
        stats = {
            "total_active_subscriptions": len(active_subscriptions),
            "companies_with_overages": 0,
            "total_overage_amount": 0.0,
            "usage_by_type": {
                "email": {"total_usage": 0, "companies_over_quota": 0},
                "sms": {"total_usage": 0, "companies_over_quota": 0},
                "minute": {"total_usage": 0, "companies_over_quota": 0}
            },
            "companies_checked": 0,
            "errors": []
        }
        
        for subscription in active_subscriptions:
            try:
                stats["companies_checked"] += 1
                
                # Get company and plan
                company = await get_document_by_id(settings.COMPANY_COLLECTION, subscription.company_id, Company)
                if not company:
                    stats["errors"].append(f"Company not found: {subscription.company_id}")
                    continue
                
                plan = await get_document_by_id(settings.PLAN_COLLECTION, subscription.plan_id, Plan)
                if not plan:
                    stats["errors"].append(f"Plan not found: {subscription.plan_id}")
                    continue
                
                # Get usage summary
                usage_summary = await stripe_service.get_company_usage_summary(company.id)
                
                company_has_overages = False
                for usage_type, usage_data in usage_summary["usage_summary"].items():
                    stats["usage_by_type"][usage_type]["total_usage"] += usage_data["usage"]
                    
                    if usage_data["overage_amount"] > 0:
                        stats["usage_by_type"][usage_type]["companies_over_quota"] += 1
                        company_has_overages = True
                        stats["total_overage_amount"] += usage_data["overage_cost"]
                
                if company_has_overages:
                    stats["companies_with_overages"] += 1
                    
            except Exception as e:
                error_msg = f"Error processing company {subscription.company_id}: {str(e)}"
                stats["errors"].append(error_msg)
                logger.error(error_msg)
        
        return {
            "success": True,
            "data": stats
        }
        
    except Exception as e:
        logger.error(f"Error getting overage stats: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/manual-bill/{company_id}")
async def manual_bill_company_overages(
    company_id: str,
    current_user: User = Security(get_current_user)
):
    """
    Manually trigger overage billing for a specific company.
    Useful for testing or handling special cases.
    """
    try:
        # Verify user has access to this company (or is admin)
        if current_user.company != company_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Get company, subscription, and plan
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        
        # Get active subscription
        subscriptions = await get_filtered_documents(
            settings.SUBSCRIPTION_COLLECTION,
            filters=[
                {"field": "company_id", "operator": "==", "value": company_id},
                {"field": "status", "operator": "==", "value": "active"}
            ],
            model=Subscription
        )
        
        if not subscriptions:
            raise HTTPException(status_code=404, detail="No active subscription found")
        
        subscription = subscriptions[0]
        
        # Get plan
        plan = await get_document_by_id(settings.PLAN_COLLECTION, subscription.plan_id, Plan)
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        
        # Force create overage invoice
        overage_result = await stripe_service._check_and_create_overage_invoice(company, subscription, plan)
        
        return {
            "success": True,
            "message": "Manual billing completed",
            "data": {
                "company_id": company_id,
                "company_name": company.name,
                "has_overages": overage_result["has_overages"],
                "invoice_created": overage_result["invoice_created"],
                "total_amount": overage_result["total_amount"]
            }
        }
        
    except Exception as e:
        logger.error(f"Error in manual billing for company {company_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e)) 