from fastapi import APIRouter, Request, status, Path, HTTPException
from fastapi.responses import JSONResponse
import os
import logging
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
from middleware.auth import admin_required
from utils.sendgrid import send_mail

router = APIRouter()

logger = logging.getLogger(__name__)


@router.get("/companies")
@admin_required
async def list_companies_handler(
    request: Request,
    page: int = 1,
    page_size: int = 10,
    sort_field: str = "created_at",
    sort_by: str = "DESC"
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
    
@router.get("/company/{company_id}")
@admin_required
async def get_company_handler(
    request: Request, 
    company_id : str = Path(...)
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
            if user_data:  # Check if user_data is not None
                users_data.append({
                    "id": user.user_id,
                    "email": user_data.email,
                    "first_name": user_data.first_name,
                    "last_name": user_data.last_name,
                    "phone_number": user_data.phone_number or "",  # Handle None phone_number
                    "role": user.role,
                    "created_at": user_data.created_at,
                    "blocked": user_data.blocked
                })
            else:
                logger.warning(f"User {user.user_id} not found in users collection")
                # Optionally add a placeholder entry or skip this user
                users_data.append({
                    "id": user.user_id,
                    "email": "N/A",
                    "first_name": "N/A",
                    "last_name": "N/A", 
                    "phone_number": "",
                    "role": user.role,
                    "created_at": None,
                    "blocked": False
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
    
@router.put("/company/{company_id}")
@admin_required
async def update_company_handler(
    request: Request, 
    updated_company: AdminCompanyUpdate,
    company_id : str = Path(...)
):
    try:
        exisiting_company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not exisiting_company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        updates = {}
        if updated_company.status != exisiting_company.status:
            updates["status"] = updated_company.status
        
        if updated_company.name is not None and updated_company.name != exisiting_company.name:
            updates["name"] = updated_company.name

        success = await update_document(settings.COMPANY_COLLECTION, company_id, updates)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update company"))
            )
        
        if updates["status"] == "approved":
            users = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}], model=CompanyMembership)
            if len(users) == 0:
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content=jsonable_encoder(APIResponse(success=False, message="No users found"))
                )
            for user in users:
                user_data = await get_document_by_id(settings.USER_COLLECTION, user.user_id, User)
                if user_data and user_data.email:  # Check if user_data exists and has email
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
                else:
                    logger.warning(f"User {user.user_id} not found or has no email address")
        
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