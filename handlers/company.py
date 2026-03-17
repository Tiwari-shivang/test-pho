from datetime import datetime
import uuid
from fastapi import APIRouter, HTTPException, status, Request, Security
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional
import os
import logging
from fastapi.encoders import jsonable_encoder

from models.company import Company, OnboardingUpdateRequest, CompanyList, CompanyUpdate
from models.user import User
from models.response import APIResponse
from services.firestore_service import get_document_by_id, update_document, count_documents, add_document, get_filtered_documents, count_filtered_documents
from models.company_membership import CompanyMembership

from middleware.auth import jwt_required

from config.config import settings
from utils.jwt import generate_jwt_token
from middleware.user_auth import get_current_user

router = APIRouter()
logger = logging.getLogger(__name__)

class VerifyCompanyRequest(BaseModel):
    user_id: str
    status: str
    vapi_public_key: Optional[str] = None
    vapi_private_key: Optional[str] = None

@router.post("/onboarding/complete")
@jwt_required
async def onboarding_complete(data: OnboardingUpdateRequest, request: Request):
    try:
        company_id = request.company_id
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        if company.status_onboarding == 'completed':
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Onboarding is already completed"))
            )
        
        update_data = {}
        
        # Step 1: Update business information
        if data.business_information:

            availability_dict = {}
            if data.business_information.business_hours:
                for day in ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']:
                    slots = getattr(data.business_information.business_hours, day, [])
                    if slots:
                        availability_dict[day] = [slot.model_dump() for slot in slots]
                data.business_information.business_hours = availability_dict
                
            update_data = {
                "name": data.business_information.name,
                "industry": data.business_information.industry,
                "description": data.business_information.description,
                "website_url": data.business_information.website_url,
                "business_hours": availability_dict,
                "timezone": data.business_information.timezone,
                "status_onboarding": "step_1"
            }
        
        # Step 2: Update assistant goals
        if data.assistant_goals:
            update_data = {
                "assistant_goals": data.assistant_goals.model_dump(),
                "status_onboarding": "step_2"
            }
        
        # Step 3: Update assistant information
        if data.assistant_information:
            update_data = {
                "assistant_information": data.assistant_information.model_dump(),
                "status_onboarding": "step_3"
            }
        
        # Step 4: Complete onboarding if requested
        if data.complete_onboarding:
            update_data = {
                "status_onboarding": "completed",
                "complete_onboarding": True
            }
        
        # Update company document with all the collected information
        await update_document(
            collection=settings.COMPANY_COLLECTION,
            doc_id=company_id,
            data=update_data
        )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message=f"Onboarding step completed successfully",
                data={
                    "status_onboarding": update_data.get("status_onboarding", company.status_onboarding)
                }
            ))
        )

    except Exception as e:
        import traceback
        logger.error(f"Error completing onboarding for user {request.user_id}: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(
                success=False,
                message="Failed while completing onboarding",
            ))
        )

@router.get("/stats")
@jwt_required
async def company(request: Request):
    try:
        company_id = request.company_id
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=CompanyList)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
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
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Company retrieved successfully",
                data=jsonable_encoder(company)
            ))
        )
    except Exception as e:
        import traceback
        logger.error(f"Error getting company for user {request.user_id}: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(
                success=False,
                message="Failed while getting company",
            ))
        )
    
class GetCompanyToken(BaseModel):
    company_id: str

@router.post("/credentials")
@jwt_required
async def get_company_token(request: Request, data: GetCompanyToken):
    try:
        company_id = data.company_id
        user_id = request.user_id

        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=request.user_id, model=User)
        
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        if company_id not in user.companies:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="You are not a member of this company"))
            )
        
        role = settings.STAFF_ROLE
        if user.is_admin:
            role = settings.ADMIN_ROLE
        else:
            # Check if user is a member of the company
            company_membership = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}, {"field": "user_id", "operator": "==", "value": user.id}], model=CompanyMembership)
            if len(company_membership) == 0:
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content=jsonable_encoder(APIResponse(success=False, message="You are not a member of this company"))
                )
            role = company_membership[0].role
        
        
        token = generate_jwt_token(user.id, role, company_id)

        if not token:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Company token generated successfully", data={"token": token}))
        )
        
    except Exception as e:
        logger.error(f"Error getting company token for user {user_id} and company {company_id} : {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while getting company token"))
        )

@router.get("")
async def company(request: Request, current_user: User = Security(get_current_user)):
    try:
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=current_user.id, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        if request.state.company_id not in user.companies:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="You are not a member of this company"))
            )

        company_id = request.state.company_id
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Company retrieved successfully",
                data=jsonable_encoder(company)
            ))
        )
    except Exception as e:
        import traceback
        logger.error(f"Error getting company for user {request.user_id}: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(
                success=False,
                message="Failed while getting company",
            ))
        )
    
@router.put("")
async def company_update(
    data: CompanyUpdate, 
    request: Request,
    current_user: User = Security(get_current_user)
):
    try:
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=request.state.company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        update_data = {}        
        if data.name:
            update_data["name"] = data.name
        if data.description:
            update_data["description"] = data.description
        if data.timezone:
            update_data["timezone"] = data.timezone
        if data.website_url:
            update_data["website_url"] = data.website_url
        if data.industry:
            update_data["industry"] = data.industry
        if data.email_enabled is not None:
            update_data['email_enabled'] = data.email_enabled
        if data.sms_enabled is not None:
            update_data['sms_enabled'] = data.sms_enabled
        if data.call_reports:
            update_data['call_reports'] = data.call_reports
        if len(update_data) == 0:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="No data to update"))
            )
        
        await update_document(collection=settings.COMPANY_COLLECTION, doc_id=request.state.company_id, data=update_data)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Company updated successfully"))
        )
    except Exception as e:
        import traceback
        logger.error(f"Error updating company for user {current_user.id}: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while updating company"))
        )

@router.get("/stats")
@jwt_required
async def company_stats(request: Request):
    try:
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=request.company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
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
        bookings = await count_documents(settings.BOOKING_COLLECTION, filters={'company_id': company.id})
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Company retrieved successfully",
                data=jsonable_encoder({
                    "assistant": assistant,
                    "phone_numbers": phone_numbers,
                    "actions": actions,
                    "calls": calls,
                    "bookings": bookings
                })
            ))
        )
    except Exception as e:
        import traceback
        logger.error(f"Error getting company for user {request.user_id}: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(
                success=False,
                message="Failed while getting company",
            ))
        )