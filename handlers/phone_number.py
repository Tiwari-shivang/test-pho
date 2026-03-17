import os
import uuid
import logging
import stripe
from datetime import datetime, timezone
from fastapi import Query, APIRouter, Security, status, Request
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder

from pydantic import BaseModel

from middleware.auth import jwt_required, verification_required, check_permission
from typing import Literal, Optional

from middleware.user_auth import get_current_user
from models.phone_number import PhoneNumber
from models.response import APIResponse
from models.assistant import Assistant
from models.company import Company
from models.user import User
from models.subscription import Subscription

from services.twillio_service import twilio_list_available_numbers, twilio_buy_phone_number, twilio_update_voice_url, twilio_get_phone_number, twilio_delete_phone_number
from services.vapi_service import create_phone_number, vapi_delete_phone_number
from services.firestore_service import add_document, get_documents, get_document_by_id, update_document, delete_document, get_document, get_filtered_documents
from services.stripe.addons import addon_service, PhoneNumberIntermediateRequest
from config.config import settings
# from handlers.stripe import record_phone_number_usage

router = APIRouter()
logger = logging.getLogger(__name__)

# Request model to buy a phone number
class BuyNumberRequest(BaseModel):
    phone_number: str

class ImportPhoneNumber(BaseModel):
    provider: Literal['twilio']
    subscription_id: str
    twilio_sid: str
    twilio_auth_token: str
    phone_number: str
    vapi_private_key: Optional[str] = None

# Stripe initialization is handled by addon_service

@router.get("/available")
@jwt_required
async def list_available_numbers( request: Request, country: str = Query(default="US"), area_code: int = Query(default=None), limit: int = Query(default=5), locality: str = Query(default=None)):
    if limit and limit < 1:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message="Limit must be greater than 0"))
        )
    if area_code and len(str(area_code)) != 3:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message="Area code must be 3 digits"))
        )
    if country and len(country) != 2:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message="Country code must be 2 characters"))
        )
    
    filters = {"limit": limit}
    if area_code:
        filters["area_code"] = area_code
    if locality:
        filters["inLocality"] = locality

    try:
        numbers = twilio_list_available_numbers(country=country, area_code=area_code, locality=locality, limit=limit)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"numbers": numbers}))
        )
    except Exception as e:
        logger.error(f"Error listing available numbers: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to list available numbers"))
        )

@router.post("/buy")
@jwt_required
@verification_required
@check_permission("manage_phone_numbers")
async def buy_phone_number(data: BuyNumberRequest, request: Request):
    """
    Purchase a phone number with Stripe billing integration.
    """
    try:
        if not request.company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company ID is required"))
            )
        
        company_id = request.company_id
        
        # Check if the company exists
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Validate subscription exists and belongs to company
        subscription = await get_filtered_documents(settings.SUBSCRIPTION_COLLECTION, filters=[
            {"field": "company_id", "operator": "==", "value": company_id},
            {"field": "status", "operator": "==", "value": "active"},
        ], model=Subscription, limit=1)

        if len(subscription) == 0:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Subscription does not belong to your company"))
            )
        
        subscription = subscription[0]
        if subscription.cancel_at_period_end:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Subscription is scheduled for cancellation, please wait for the subscription to be cancelled"))
            )
        
        # Check if phone number already exists
        filters = {"phone_number": data.phone_number}
        existing_phone_number = await get_documents(settings.PHONE_NUMBER_COLLECTION, filters, PhoneNumber, 1)
        if len(existing_phone_number) > 0:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number already purchased"))
            )
        
        # Use provided credentials or fall back to environment variables
        twilio_sid = company.twilio_account_sid or os.getenv("TWILIO_ACCOUNT_SID")
        twilio_auth_token = company.twilio_auth_token or os.getenv("TWILIO_AUTH_TOKEN")
        vapi_private_key = company.vapi_private_key or os.getenv("VAPI_PRIVATE_KEY")
        
        if not twilio_sid or not twilio_auth_token:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Twilio credentials are required"))
            )
        
        if not vapi_private_key:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="VAPI private key is required"))
            )
        
        # Create request for addon service
        addon_request = PhoneNumberIntermediateRequest(
            subscription_id=subscription.id,
            phone_number=data.phone_number,
            is_import=False,
            twilio_sid=twilio_sid,
            twilio_auth_token=twilio_auth_token,
            vapi_private_key=vapi_private_key
        )
        
        # Purchase phone number through addon service
        result = await addon_service.purchase_phone_number_with_stripe(addon_request)
        
        if not result.get("success"):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message=result.get("message", "Failed to purchase phone number")))
            )
        
        # Get the created phone number from database
        filters = {"phone_number": data.phone_number, "company_id": company_id}
        phone_number = await get_documents(settings.PHONE_NUMBER_COLLECTION, filters, PhoneNumber, 1)
        
        if not phone_number:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number created but not found in database"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "phone_number": phone_number[0].model_dump(exclude={"vapi_phone_number_id"}),
                    "billing_info": {
                        "first_month_charge": result.get("first_month_charge"),
                        "monthly_recurring_charge": result.get("monthly_recurring_charge"),
                        "currency": result.get("currency"),
                        "invoice_id": result.get("invoice_id"),
                        "note": result.get("note")
                    }
                }
            ))
        )
        
    except ValueError as e:
        logger.error(f"Validation error buying phone number: {e}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        )
    except Exception as e:
        logger.error(f"Error buying phone number: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to buy phone number"))
        )

@router.post("/import")
@jwt_required
async def import_phone_nubers_handler(data: ImportPhoneNumber, request: Request):
    """
    Import an existing phone number with Stripe billing integration.
    """
    try:
        if not request.company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company ID is required"))
            )
        
        company_id = request.company_id
        
        # Check if the company exists
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Validate subscription exists and belongs to company
        subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, data.subscription_id, Subscription)
        if not subscription:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Subscription not found"))
            )
        
        if subscription.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Subscription does not belong to your company"))
            )

        # Check if phone number already exists
        filters = {"phone_number": data.phone_number, "company_id": company_id}
        existing_phone_number = await get_documents(settings.PHONE_NUMBER_COLLECTION, filters, PhoneNumber, 1)
        if len(existing_phone_number) > 0:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number already exists"))
            )
        
        # Use provided VAPI key or fall back to company's key
        vapi_private_key = data.vapi_private_key or company.vapi_private_key
        
        if not vapi_private_key:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="VAPI private key is required"))
            )
        
        # Create request for addon service
        addon_request = PhoneNumberIntermediateRequest(
            subscription_id=data.subscription_id,
            phone_number=data.phone_number,
            is_import=True,
            twilio_sid=data.twilio_sid,
            twilio_auth_token=data.twilio_auth_token,
            vapi_private_key=vapi_private_key
        )
        
        # Import phone number through addon service
        result = await addon_service.purchase_phone_number_with_stripe(addon_request)
        
        if not result.get("success"):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message=result.get("message", "Failed to import phone number")))
            )
        
        # Get the created phone number from database
        filters = {"phone_number": data.phone_number, "company_id": company_id}
        phone_number = await get_documents(settings.PHONE_NUMBER_COLLECTION, filters, PhoneNumber, 1)
        
        if not phone_number:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number imported but not found in database"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "phone_number": phone_number[0].model_dump(exclude={"vapi_phone_number_id"}),
                    "billing_info": {
                        "first_month_charge": result.get("first_month_charge"),
                        "monthly_recurring_charge": result.get("monthly_recurring_charge"),
                        "currency": result.get("currency"),
                        "invoice_id": result.get("invoice_id"),
                        "note": result.get("note")
                    }
                }
            ))
        )

    except ValueError as e:
        logger.error(f"Validation error importing phone number: {e}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        )
    except Exception as e:
        logger.error(f"Error importing phone number: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to import phone number"))
        )

@router.get("/list")
@jwt_required
@check_permission("manage_phone_numbers")
async def get_phone_numbers(
    request: Request, 
    page: int = Query(default=1), 
    page_size: int = Query(default=10), 
    sort_field: str = Query(default="created_at"), 
    sort_by: str = Query(default="DESC"),
    current_user: User = Security(get_current_user)
):
    """
    Get all phone numbers for a company.
    """
    try:
        company_id = request.state.company_id
        filter_dict = {"company_id": company_id}
        phone_numbers = await get_documents(
            collection=settings.PHONE_NUMBER_COLLECTION,
            filter=filter_dict,
            model=PhoneNumber,
            sort_by=sort_by,
            sort_field=sort_field,
            limit=page_size,
            offset=(page - 1) * page_size
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"phone_numbers": phone_numbers}))
        )
    except Exception as e:
        logger.error(f"Error retrieving phone numbers company_id: {company_id}, error: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting phone numbers"))
        )
    
@router.get("/{phone_number_id}")
@jwt_required
async def get_phone_number(request: Request, phone_number_id: str):
    try:
        company_id = request.company_id
        phone_number = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, phone_number_id, PhoneNumber)
        if not phone_number:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number not found"))
            )
        if phone_number.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this phone number"))
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"phone_number": phone_number}))
        )
    except Exception as e:
        logger.error(f"Error retrieving phone number company_id: {company_id}, error: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting phone number"))
        )

@router.put("/{phone_number_id}")
@jwt_required
@check_permission("manage_phone_numbers")
async def update_phone_number(request: Request, phone_number_id: str):
    try:
        data = await request.json()
        if not data:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="No data provided"))
            )
        
        assistant_id = data.get("assistant_id", "")
        company_id = request.company_id
        phone_number = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, phone_number_id, PhoneNumber)
        if not phone_number:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number not found"))
            )
        if phone_number.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this phone number"))
            )
        if phone_number.assistant_id == assistant_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number already assigned to this assistant"))
            )
        
        if assistant_id != "":
            assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
            if not assistant or assistant.company_id != company_id:
                logger.error(f"Assistant not found or does not belong to company_id: {company_id}")
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
                )
        
        phone_number.assistant_id = assistant_id
        phone_number.updated_at = datetime.now(timezone.utc)
        success = await update_document(settings.PHONE_NUMBER_COLLECTION, phone_number_id, phone_number.model_dump())
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update phone number"))
            )
            
        # Record phone number usage after successful assignment
        # await record_phone_number_usage(company_id)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"phone_number": phone_number}))
        )
    except Exception as e:
        logger.error(f"Error updating phone number company_id: {company_id}, error: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed updating phone number"))
        )
    
@router.delete("/{phone_number_id}")
@jwt_required
@check_permission("manage_phone_numbers")
async def delete_phone_number(request: Request, phone_number_id: str):
    """
    Delete a phone number with proper Stripe billing cleanup.
    """
    try:
        if not request.company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company ID is required"))
            )
        
        company_id = request.company_id
        
        # Check if the company exists
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Get the phone number
        phone_number = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, phone_number_id, PhoneNumber)
        if not phone_number:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number not found"))
            )
        
        # Check authorization
        if phone_number.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this phone number"))
            )
        
        # Find the subscription that contains this phone number
        # We need to look through all subscriptions for this company to find the one with this phone number
        filters = {"company_id": company_id}
        subscriptions = await get_documents(settings.SUBSCRIPTION_COLLECTION, filters, Subscription, limit=None)
        
        subscription_id = None
        for sub in subscriptions:
            if sub.addons:
                for addon in sub.addons:
                    if (addon.get("type") == "phone_number" and 
                        addon.get("phone_number") == phone_number.phone_number):
                        subscription_id = sub.id
                        break
            if subscription_id:
                break
        
        if not subscription_id:
            # If no subscription found with this phone number, fall back to direct deletion
            logger.warning(f"Phone number {phone_number_id} not found in any subscription, using direct deletion")
            
            # Delete from Twilio
            twilio_success = twilio_delete_phone_number(phone_number.twilio_phone_sid)
            if not twilio_success.get("success"):
                logger.warning(f"Failed to delete phone number from Twilio: {twilio_success.get('error')}")
            
            # Delete from VAPI
            vapi_success = await vapi_delete_phone_number(company.vapi_private_key, phone_number.vapi_phone_number_id)
            if not vapi_success:
                logger.warning(f"Failed to delete phone number from VAPI")
            
            # Delete from database
            firestore_success = await delete_document(settings.PHONE_NUMBER_COLLECTION, phone_number_id)
            if not firestore_success:
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to delete phone number"))
                )
            
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(APIResponse(success=True, data={"phone_number": phone_number.model_dump()}))
            )
        
        # Use addon service to remove the phone number with proper billing cleanup
        try:
            result = await addon_service.remove_phone_number(subscription_id, phone_number_id)
            
            if not result.get("success"):
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message=result.get("message", "Failed to remove phone number")))
                )
            
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(APIResponse(
                    success=True, 
                    data={
                        "phone_number": phone_number.model_dump(),
                        "message": result.get("message"),
                        "note": result.get("note")
                    }
                ))
            )
            
        except ValueError as e:
            logger.error(f"Validation error removing phone number: {e}")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message=str(e)))
            )
        
    except Exception as e:
        logger.error(f"Error deleting phone number company_id: {company_id}, error: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to delete phone number"))
        )