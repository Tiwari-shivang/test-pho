from fastapi import APIRouter, Security
from fastapi import Request
from services.stripe.usage import stripe_usage_service
from services.stripe.subscription import subscription_service
from models.company import Company
from models.subscription import Subscription
from models.stripe import Plan
from models.usage import EmailUsage, SMSUsage, PhoneNumberUsage, Usage, UsageType
import logging

from models.response import APIResponse
from services.firestore_service import add_document, get_document_by_id, get_filtered_documents, get_sum_of_documents
from config.config import settings
import uuid
from datetime import datetime, timezone
from fastapi.responses import JSONResponse
from models.user import User

from middleware.user_auth import get_current_user

router = APIRouter()
logger = logging.getLogger(__name__)

async def get_usage_sum_in_period(company_id: str, subscription_id: str, usage_type: UsageType, period_start: datetime, period_end: datetime) -> float:
    """
    Get sum of usage for a specific type in the billing period using aggregation
    """
    try:
        filters=[
            {
                "field": "company_id",
                "operator": "==",
                "value": company_id
            },
            {
                "field": "subscription_id",
                "operator": "==",
                "value": subscription_id
            },
            {
                "field": "type",
                "operator": "==",
                "value": usage_type.value
            },
            {
                "field": "created_at",
                "operator": ">=",
                "value": period_start
            },
            {
                "field": "created_at",
                "operator": "<=",
                "value": period_end
            }
        ]
        # Use aggregation to get sum directly instead of fetching all records
        usage_records = await get_sum_of_documents(
            settings.USAGE_COLLECTION,
            "unit_used",
            filters
        )
        
        return usage_records
        
    except Exception as e:
        logger.error(f"Error getting usage sum: {e}")
        return 0

async def check_usage_against_quota(company: Company, subscription: Subscription, plan: Plan, usage_type: UsageType, new_usage_amount: int):
    """
    Check if usage exceeds quota and return whether to send to Stripe
    Returns: (should_send_to_stripe: bool, total_usage: int, quota: int)
    """
    try:
        # Get current subscription from Stripe to get accurate billing period
        stripe_subscription = subscription_service.get_subscription(subscription.stripe_subscription_id)
        if not stripe_subscription:
            return False, 0, 0
            
        # Get billing period dates from Stripe subscription
        period_start = datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_start'], tz=timezone.utc)
        period_end = datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_end'], tz=timezone.utc)
        
        # Get quota for this usage type
        quota = 0
        if usage_type == UsageType.EMAIL:
            quota = plan.features.emails_included
        elif usage_type == UsageType.SMS:
            quota = plan.features.sms_included
        elif usage_type == UsageType.MINUTE:
            quota = plan.features.minutes_included
        
        quota = quota / 1000
        
        # Get current usage sum in billing period using optimized aggregation
        current_usage = await get_usage_sum_in_period(
            company.id, subscription.id, usage_type, period_start, period_end
        )
        
        # Calculate total usage including new usage
        total_usage = current_usage + new_usage_amount
        
        # Check if usage exceeds quota
        should_send_to_stripe = total_usage > quota
        
        logger.info(f"Usage check for {usage_type.value}: {total_usage}/{quota} (quota), send_to_stripe: {should_send_to_stripe}")
        
        return should_send_to_stripe, total_usage, quota
        
    except Exception as e:
        logger.error(f"Error checking usage against quota: {e}")
        return False, 0, 0

async def get_company_subscription_plan(company_id: str):
    """
    Get company, subscription, and plan in optimized way
    Returns: (company, subscription, plan) or (None, None, None) if error
    """
    try:
        # Get company
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return None, None, None
        
        if not company.stripe_customer_id:
            return None, None, None
        
        # Get active subscription
        subscriptions = await get_filtered_documents(
            settings.SUBSCRIPTION_COLLECTION,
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
            return None, None, None
        
        subscription = subscriptions[0]
        
        # Get plan
        plan = await get_document_by_id(settings.PLAN_COLLECTION, subscription.plan_id, Plan)
        if not plan:
            return None, None, None
            
        return company, subscription, plan
        
    except Exception as e:
        logger.error(f"Error getting company/subscription/plan: {e}")
        return None, None, None

async def create_usage_record(company_id: str, subscription_id: str, usage_type: UsageType, unit_used: float, usage_data: dict):
    """
    Create and save usage record
    """
    usage = Usage(
        id=str(uuid.uuid4()),
        company_id=company_id,
        subscription_id=subscription_id,
        type=usage_type,
        unit_used=unit_used,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        usage_details=usage_data
    )
    
    await add_document(settings.USAGE_COLLECTION, usage.id, usage.model_dump())
    return usage

async def send_to_stripe_if_needed(should_send_to_stripe: bool, company: Company, plan: Plan, usage_type: UsageType, unit_used: float):
    """
    Send usage to Stripe if quota exceeded
    """
    if not should_send_to_stripe:
        return True
    
    # Find appropriate meter
    meter = None
    meter_type = usage_type.value
    if usage_type == UsageType.MINUTE:
        meter_type = "minute"
    
    for m in plan.metered_products:
        if m.type == meter_type:
            meter = m
            break
    
    if not meter:
        logger.error(f"{meter_type.capitalize()} meter not found")
        return False
    
    try:
        success = stripe_usage_service.create_usage(
            customer_id=company.stripe_customer_id,
            event_name=meter.event_name,
            quantity=unit_used
        )
        return success
    except Exception as e:
        logger.error(f"Error sending usage to Stripe: {e}")
        return False

# New notification-based usage tracking functions
async def record_notification_usage(company_id: str, usage_type: str, quantity: float = 1, usage_details: dict = None):
    """
    Record usage from notifications using optimized tracking system
    This function is designed to be called from background tasks
    """
    try:
        # Convert string type to UsageType enum
        if usage_type == "email":
            usage_type_enum = UsageType.EMAIL
        elif usage_type == "sms":
            usage_type_enum = UsageType.SMS
        elif usage_type == "minutes":
            usage_type_enum = UsageType.MINUTE
        else:
            logger.error(f"Unknown usage type: {usage_type}")
            return False
        
        # Get company, subscription, and plan
        company, subscription, plan = await get_company_subscription_plan(company_id)
        
        if not company or not subscription or not plan:
            logger.error(f"Missing company/subscription/plan data for company {company_id}")
            return False
        
        await create_usage_record(company_id, subscription.id, usage_type_enum, quantity, usage_details)
        
        logger.info(f"Notification {usage_type} usage recorded for company {company_id}: {quantity}")
        return True
        
    except Exception as e:
        logger.error(f"Error recording notification usage: {e}")
        return False

async def record_email_notification_usage(company_id: str, to_email: str, subject: str, from_email: str = "system@notification.com"):
    """
    Record email usage from notifications
    """
    usage_details = {
        "from_email": from_email,
        "to_email": to_email,
        "subject": subject,
        "body": "Email notification sent"
    }
    return await record_notification_usage(company_id, "email", 1, usage_details)

async def record_sms_notification_usage(company_id: str, to_number: str, body: str, from_number: str = "system"):
    """
    Record SMS usage from notifications
    """
    usage_details = {
        "from_number": from_number,
        "to_number": to_number,
        "body": body
    }
    return await record_notification_usage(company_id, "sms", 1, usage_details)

async def record_minutes_notification_usage(company_id: str, called_from: str, called_to: str, duration_minutes: float, duration_seconds: float = 0):
    """
    Record minutes usage from call notifications
    """
    usage_details = {
        "called_from": called_from,
        "called_to": called_to,
        "duration": duration_minutes  # PhoneNumberUsage expects duration in seconds
    }
    return await record_notification_usage(company_id, "minutes", duration_minutes, usage_details)

@router.post("/email")
async def create_email_usage(
    request: Request,
    data: EmailUsage,
    current_user: User = Security(get_current_user)
):
    try:
        company_id = request.state.company_id
        
        # Get all required data in single optimized call
        company, subscription, plan = await get_company_subscription_plan(company_id)
        
        if not company:
            return APIResponse(success=False, message="Company not found")
        if not subscription:
            return APIResponse(success=False, message="Company has no subscription")
        if not plan:
            return APIResponse(success=False, message="Plan not found")
        
        # Create usage record
        await create_usage_record(company_id, subscription.id, UsageType.EMAIL, 150, data.model_dump())
        
        return JSONResponse(status_code=200, content={
            "success": True,
            "message": "Usage created successfully"
        })
        
    except Exception as e:
        logger.error(f"Error creating email usage: {e}")
        return JSONResponse(status_code=500, content={"success": False, "message": str(e)})

@router.post("/sms")
async def create_sms_usage(
    request: Request,
    data: SMSUsage,
    current_user: User = Security(get_current_user)
):
    try:
        company_id = request.state.company_id
        
        # Get all required data in single optimized call
        company, subscription, plan = await get_company_subscription_plan(company_id)
        
        if not company:
            return APIResponse(success=False, message="Company not found")
        if not subscription:
            return APIResponse(success=False, message="Company has no subscription")
        if not plan:
            return APIResponse(success=False, message="Plan not found")
        
        # Check usage against quota with pre-fetched data
        # should_send_to_stripe, total_usage, quota = await check_usage_against_quota(
        #     company, subscription, plan, UsageType.SMS, 1
        # )
        
        # Create usage record
        await create_usage_record(company_id, subscription.id, UsageType.SMS, 200, data.model_dump())
        
        # Send to Stripe if needed
        # stripe_success = await send_to_stripe_if_needed(should_send_to_stripe, company, plan, UsageType.SMS, 1)
        
        # if should_send_to_stripe and not stripe_success:
        #     return JSONResponse(status_code=500, content={"success": False, "message": "Failed to create usage"})
        
        return JSONResponse(status_code=200, content={
            "success": True,
            # "message": "Usage created successfully" if should_send_to_stripe else "Usage recorded (within quota)",
            # "quota_exceeded": should_send_to_stripe,
            # "total_usage": total_usage,
            # "quota": quota
        })
        
    except Exception as e:
        logger.error(f"Error creating sms usage: {e}")
        return JSONResponse(status_code=500, content={"success": False, "message": str(e)})

@router.post("/minutes")
async def create_minutes_usage(
    request: Request,
    data: PhoneNumberUsage,
    current_user: User = Security(get_current_user)
):
    try:
        company_id = request.state.company_id
        
        # Calculate minutes from duration (assuming duration is in seconds)
        minutes_used = max(1, data.duration / 60)  # Round up to nearest minute
        
        # Get all required data in single optimized call
        company, subscription, plan = await get_company_subscription_plan(company_id)
        
        if not company:
            return APIResponse(success=False, message="Company not found")
        if not subscription:
            return APIResponse(success=False, message="Company has no subscription")
        if not plan:
            return APIResponse(success=False, message="Plan not found")
        
        # Check usage against quota with pre-fetched data
        # should_send_to_stripe, total_usage, quota = await check_usage_against_quota(
        #     company, subscription, plan, UsageType.MINUTE, minutes_used
        # )
        
        # Create usage record
        await create_usage_record(company_id, subscription.id, UsageType.MINUTE, minutes_used, data.model_dump())
        
        # Send to Stripe if needed
        # stripe_success = await send_to_stripe_if_needed(should_send_to_stripe, company, plan, UsageType.MINUTE, minutes_used)
        
        # if should_send_to_stripe and not stripe_success:
        #     return JSONResponse(status_code=500, content={"success": False, "message": "Failed to create usage"})
        
        return JSONResponse(status_code=200, content={
            "success": True,
            # "message": "Usage created successfully" if should_send_to_stripe else "Usage recorded (within quota)",
            # "quota_exceeded": should_send_to_stripe,
            # "total_usage": total_usage,
            # "quota": quota
        })
        
    except Exception as e:
        logger.error(f"Error creating minutes usage: {e}")
        return JSONResponse(status_code=500, content={"success": False, "message": str(e)})
    
@router.get("")
async def get_usage_summary(
    request: Request,
    current_user: User = Security(get_current_user)
):
    try:
        company_id = request.state.company_id
        
        # # Get all required data in single optimized call
        company, subscription, plan = await get_company_subscription_plan(company_id)       
        
        if not company:
            return APIResponse(success=False, message="Company not found")
        if not subscription:
            return APIResponse(success=False, message="Company has no subscription")
        if not plan:
            return APIResponse(success=False, message="Plan not found")
        
        # Get usage summary 
        email_summary = await get_usage_sum_in_period(company_id, subscription.id, UsageType.EMAIL, subscription.current_period_start, subscription.current_period_end)
        sms_summary = await get_usage_sum_in_period(company_id, subscription.id, UsageType.SMS, subscription.current_period_start, subscription.current_period_end)
        minutes_summary = await get_usage_sum_in_period(company_id, subscription.id, UsageType.MINUTE, subscription.current_period_start, subscription.current_period_end)
        
        return JSONResponse(status_code=200, content={
            "success": True,
            "data": {
                "email": email_summary,
                "sms": sms_summary,
                "minutes": minutes_summary
            }
        })
        
    except Exception as e:
        logger.error(f"Error getting usage summary: {e}")
        return JSONResponse(status_code=500, content={"success": False, "message": str(e)})