from fastapi import APIRouter, Request, status, Path, HTTPException, Security
from fastapi.responses import JSONResponse
import os
import logging
from models.admin import Admin
from models.user import User
from models.response import APIResponse
from models.company import Company, CompanyList, AdminCompanyUpdate
from models.company_membership import CompanyMembership
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    update_document,
    count_documents,
    get_filtered_documents,
    count_filtered_documents
)
from config.config import settings
from fastapi.encoders import jsonable_encoder
from middleware.admin_auth import get_current_admin
from utils.sendgrid import send_mail
from utils.company_setup import setup_company_defaults

from services.stripe.stripe_service import stripe_service

router = APIRouter()

logger = logging.getLogger(__name__)


@router.get("", status_code=status.HTTP_200_OK)
async def list_companies_handler(
    request: Request,
    page: int = 1,
    page_size: int = 10,
    sort_field: str = "created_at",
    sort_by: str = "DESC",
    current_admin: Admin = Security(get_current_admin)
):
    try:
        companies = await get_documents(
            collection=settings.COMPANY_COLLECTION,
            filter={},
            model=CompanyList,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )

        for company in companies:
            assistant = await count_documents(settings.ASSISTANT_COLLECTION, filters={'company_id': company.id})
            phone_numbers = await count_documents(settings.PHONE_NUMBER_COLLECTION, filters={'company_id': company.id})
            # Exclude booking-related actions from count - handle null function_type as well
            actions = await count_filtered_documents(
                settings.ACTION_COLLECTION, 
                filters=[
                    {"field": "company_id", "operator": "==", "value": company.id}
                ]
            )
            # Manually subtract booking-related actions since not-in doesn't handle null well
            booking_actions = await count_filtered_documents(
                settings.ACTION_COLLECTION,
                filters=[
                    {"field": "company_id", "operator": "==", "value": company.id},
                    {"field": "function_type", "operator": "in", "value": ["booking_appointment", "reschedule_appointment", "cancel_appointment", "booking_lookup", "check_availability"]}
                ]
            )
            actions = actions - booking_actions
            calls = await count_documents(settings.CALLS_COLLECTION, filters={'company_id': company.id})

            company.assistant = assistant
            company.phone_numbers = phone_numbers
            company.actions = actions
            company.calls = calls

        total_companies = await count_documents(settings.COMPANY_COLLECTION, filters={})

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"companies": companies, "total_companies": total_companies}))
        )
    except Exception as e:
        logger.error(f"Error listing actions: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed listing actions"))
        )
    
@router.get("/{company_id}")
async def get_company_handler(
    request: Request, 
    company_id : str = Path(...),
    current_admin: Admin = Security(get_current_admin)
):
    try:
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        users = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}], model=CompanyMembership)
        if len(users) == 0:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="No users found"))
            )
        
        users_data = []
        for user in users:
            user_data = await get_document_by_id(settings.USER_COLLECTION, user.user_id, User)
            users_data.append({
                "id": user.user_id,
                "email": user_data.email,
                "first_name": user_data.first_name,
                "last_name": user_data.last_name,
                "phone_number": user_data.phone_number,
                "role": user.role,
                "created_at": user_data.created_at,
                "blocked": user_data.blocked
            })
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"company" : company, "users": users_data}))
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrieving Company: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting Company"))
        )
    
@router.put("/{company_id}")
async def update_company_handler(
    request: Request, 
    updated_company: AdminCompanyUpdate,
    company_id : str = Path(...),
    current_admin: Admin = Security(get_current_admin)
):
    try:
        exisiting_company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not exisiting_company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        updates = {}
        if updated_company.status:
            updates["status"] = updated_company.status
        
        if updated_company.name is not None and updated_company.name != exisiting_company.name:
            updates["name"] = updated_company.name

        if updated_company.vapi_public_key is not None and updated_company.vapi_public_key != exisiting_company.vapi_public_key:
            updates["vapi_public_key"] = updated_company.vapi_public_key

        if updated_company.vapi_private_key is not None and updated_company.vapi_private_key != exisiting_company.vapi_private_key:
            updates["vapi_private_key"] = updated_company.vapi_private_key

        if updated_company.twilio_account_sid is not None and updated_company.twilio_account_sid != exisiting_company.twilio_account_sid:
            updates["twilio_account_sid"] = updated_company.twilio_account_sid

        if updated_company.twilio_auth_token is not None and updated_company.twilio_auth_token != exisiting_company.twilio_auth_token:
            updates["twilio_auth_token"] = updated_company.twilio_auth_token

        success = await update_document(settings.COMPANY_COLLECTION, company_id, updates)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update company"))
            )
        
        if updates.get("status") == "approved":
            # Create default assistant, folder, and booking tools for approved company
            setup_result = await setup_company_defaults(company_id)
            if not setup_result["success"]:
                logger.error(f"Failed to create defaults for company {company_id}: {setup_result['message']}")
                # Don't fail the approval, just log the error
            else:
                logger.info(f"Successfully created defaults for company {company_id}: Assistant ID: {setup_result.get('assistant_id')}, Folder ID: {setup_result.get('folder_id')}")
            
            users = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}], model=CompanyMembership)
            if len(users) == 0:
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content=jsonable_encoder(APIResponse(success=False, message="No users found"))
                )
            for user in users:
                user_data = await get_document_by_id(settings.USER_COLLECTION, user.user_id, User)
                if os.getenv("ENV") != "dev":
                    if not send_mail(
                            email=user_data.email,
                            subject='Your AI-Receptionist account has been approved!',
                            content='Congratulations! your account has been approved. Please login.',
                            button_text='Login Now',
                            button_url=f"https://{settings.DOMAIN}/login"
                        ):
                            logger.error(f"Failed to send email to {user_data.email}")
                else:
                    logger.info(f"Sending email to {user_data.email}")

            if exisiting_company.billing_email != "" and exisiting_company.stripe_customer_id == "":
                stripe_customer_success = stripe_service.create_customer(
                    email=exisiting_company.billing_email,
                    name=exisiting_company.name
                )
                if not stripe_customer_success:
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=jsonable_encoder(APIResponse(success=False, message="Failed to create stripe customer"))
                    )
                else:
                    await update_document(settings.COMPANY_COLLECTION, company_id, {"stripe_customer_id": stripe_customer_success.id})
                logger.info(f"Stripe customer created for Company: {exisiting_company.name} ID: {exisiting_company.id} Email: {exisiting_company.billing_email}")

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Company Updated Successfully."))
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating Company: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed updating Company"))
        )