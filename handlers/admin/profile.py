import logging
from datetime import datetime
import uuid
from fastapi import APIRouter, status, Request, Path, Security, Body
from fastapi.responses import JSONResponse
from models.admin import AdminList, Admin, AddAdmin, UpdateAdmin, UpdateAdminPassword
from models.response import APIResponse
from fastapi.encoders import jsonable_encoder
from middleware.admin_auth import get_current_admin
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    add_document,
    get_document,
    update_document
)
from config.config import settings
from utils.helper import hash_password, verify_password
    
logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("", status_code=status.HTTP_200_OK)
async def admin_get_profile(
    request: Request,
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to get admin profile"""
    try:
        admin = await get_document_by_id(settings.ADMIN_COLLECTION, current_admin.id, AdminList)
        if not admin:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Admin not found"))
            )
            
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"admin": admin}))
        )
    except Exception as e:
        logger.error(f"Admin error getting profile: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting profile"))
        )

@router.put("", status_code=status.HTTP_200_OK)
async def admin_update_profile(
    request: Request,
    admin: UpdateAdmin,
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to update admin information"""
    try:
        existing_admin = await get_document_by_id(settings.ADMIN_COLLECTION, current_admin.id, Admin)
        if not existing_admin:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Admin not found"))
            )
            
        updates = {}
        if admin.first_name and admin.first_name != existing_admin.first_name:
            updates["first_name"] = admin.first_name
        if admin.last_name and admin.last_name != existing_admin.last_name:
            updates["last_name"] = admin.last_name
        if admin.phone_number and admin.phone_number != existing_admin.phone_number:
            updates["phone_number"] = admin.phone_number
            
        success = await update_document(settings.ADMIN_COLLECTION, current_admin.id, updates)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed updating admin"))
            )
            
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Admin updated successfully"))
        )
    except Exception as e:
        logger.error(f"Admin error updating admin {current_admin.id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed updating admin"))
        )
    
@router.put("/password", status_code=status.HTTP_200_OK)
async def admin_update_password(
    request: Request,
    password: UpdateAdminPassword,
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to update admin password"""
    try:
        existing_admin = await get_document_by_id(settings.ADMIN_COLLECTION, current_admin.id, Admin)    
        if not existing_admin:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Admin not found"))
            )
            
        if not verify_password(password.old_password, existing_admin.password):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid password"))
            )

        updates = {
            "password": hash_password(password.new_password)
        }
        success = await update_document(settings.ADMIN_COLLECTION, current_admin.id, updates)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed updating admin"))
            )
            
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Admin password updated successfully"))
        )
    except Exception as e:
        logger.error(f"Admin error updating password {current_admin.id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed updating password"))
        )
    
@router.put("/password/reset", status_code=status.HTTP_200_OK)
async def admin_reset_password(
    request: Request,
    password: str = Body(..., embed=True), 
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to reset admin password"""
    try:
        existing_admin = await get_document_by_id(settings.ADMIN_COLLECTION, current_admin.id, Admin)  
        if not existing_admin:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Admin not found"))
            )
            
        updates = {
            "password": hash_password(password)
        }
        success = await update_document(settings.ADMIN_COLLECTION, current_admin.id, updates)
        if not success:
            return JSONResponse( 
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed updating admin"))
            )
            
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Admin password updated successfully"))
        )
    except Exception as e:
        logger.error(f"Admin error resetting password {current_admin.id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed resetting password"))
        )