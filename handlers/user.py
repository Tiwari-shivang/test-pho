from fastapi import APIRouter, HTTPException, status, Request
from fastapi.responses import JSONResponse
import logging
from fastapi.encoders import jsonable_encoder
from utils.helper import verify_password, hash_password
from models.user import User, UserProfile, UserRole, UpdateUser, UpdateUserPassword 
from models.company import Company
from models.company_membership import CompanyMembership
from models.response import APIResponse
from services.firestore_service import get_document_by_id, get_filtered_documents, update_document

from middleware.auth import jwt_required

from config.config import settings

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/profile")
@jwt_required
async def get_user_handler(request: Request):
    try:
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=request.user_id, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        companies = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "user_id", "operator": "==", "value": user.id}], model=CompanyMembership)

        user_companies = []
        for company in companies:
            company_info = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company.company_id, model=Company)
            user_companies.append(UserRole(company_id=company.company_id, role=company.role, company_name=company_info.name))

        user_profile = UserProfile(
            id=user.id,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            phone_number=user.phone_number,
            companies=user_companies,
            created_at=user.created_at,
            is_admin=user.is_admin,
            is_temporary_password=user.is_temporary_password,
        )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="User retrieved successfully", data=user_profile.model_dump()))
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
    
@router.put("/profile")
@jwt_required
async def update_user_handler(request: Request, update_data: UpdateUser):
    try:
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=request.user_id, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        updates = {}
        if update_data.first_name and update_data.first_name != user.first_name:
            updates["first_name"] = update_data.first_name
        if update_data.last_name and update_data.last_name != user.last_name:
            updates["last_name"] = update_data.last_name
        if update_data.phone_number and update_data.phone_number != user.phone_number:
            updates["phone_number"] = update_data.phone_number
        
        await update_document(collection=settings.USER_COLLECTION, doc_id=request.user_id, data=updates)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="User updated successfully"))
        )
    except Exception as e:
        import traceback
        logger.error(f"Error updating user {request.user_id}: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while updating user"))
        )
    
@router.put("/password")
@jwt_required
async def update_user_password_handler(request: Request, update_data: UpdateUserPassword):
    try:
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=request.user_id, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        if not verify_password(update_data.old_password, user.password):    
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Old password is incorrect")
        
        updates = {}
        if update_data.new_password:
            updates["password"] = hash_password(update_data.new_password)
        
        await update_document(collection=settings.USER_COLLECTION, doc_id=request.user_id, data=updates)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="User password updated successfully"))
        )
    except Exception as e:
        import traceback
        logger.error(f"Error updating user password {request.user_id}: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while updating user password"))
        )