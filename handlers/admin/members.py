import logging
from datetime import datetime
import uuid
from fastapi import APIRouter, status, Request, Path, Security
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
    update_document,
    delete_document
)
from config.config import settings
from utils.helper import hash_password
    
logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("", status_code=status.HTTP_200_OK)
async def admin_list_members(
    request: Request,
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to list all admins"""
    try:
        admins = await get_documents(collection=settings.ADMIN_COLLECTION, filter={}, model=AdminList)
        if not admins:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="No admins found"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "admins": admins
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving admins: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting admins"))
        )

@router.get("/{admin_id}")
async def admin_get_member(
    request: Request,
    current_admin: Admin = Security(get_current_admin),
    admin_id: str = Path(..., description="Admin ID")
):
    """Admin endpoint to get specific admin information"""
    try:
        # Get the user
        admin = await get_document_by_id(settings.ADMIN_COLLECTION, admin_id, AdminList)
        if not admin:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Admin not found"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "admin": admin
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving admin {admin_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting admin"))
        )

@router.post("", status_code=status.HTTP_200_OK)
async def admin_add_member(
    request: Request,
    admin: AddAdmin,
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to add a new admin"""
    try:
        existing_admin = await get_document(settings.ADMIN_COLLECTION, field="email", comparator="==", search_value=admin.email, model=Admin)
        if existing_admin:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Admin already exists"))
            )
        
        new_admin = Admin(
            id=str(uuid.uuid4()),
            email=admin.email,
            first_name=admin.first_name,
            last_name=admin.last_name,
            phone_number=admin.phone_number,
            password=hash_password(admin.password),
            created_at=datetime.now()
        )
        
        success = await add_document(settings.ADMIN_COLLECTION, doc_id=new_admin.id, data=new_admin.model_dump())    
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed adding admin"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Admin added successfully"))
        )
    except Exception as e:
        logger.error(f"Admin error adding admin: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed adding admin"))
        )
    
@router.put("/{admin_id}", status_code=status.HTTP_200_OK)
async def admin_update_member(
    request: Request,
    admin: UpdateAdmin,
    current_admin: Admin = Security(get_current_admin),
    admin_id: str = Path(..., description="Admin ID"),
):
    """Admin endpoint to update admin information"""
    try:
        existing_admin = await get_document_by_id(settings.ADMIN_COLLECTION, admin_id, Admin)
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
            
        success = await update_document(settings.ADMIN_COLLECTION, admin_id, updates)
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
        logger.error(f"Admin error updating admin {admin_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed updating admin"))
        )
    
@router.delete("/{admin_id}", status_code=status.HTTP_200_OK)
async def admin_delete_member(
    request: Request,
    current_admin: Admin = Security(get_current_admin),
    admin_id: str = Path(..., description="Admin ID")
):
    """Admin endpoint to delete an admin"""
    try:
        admins = await get_documents(collection=settings.ADMIN_COLLECTION, filter={}, model=AdminList)
        if not admins:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="No admins found"))
            )
            
        if admin_id == current_admin.id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Cannot delete yourself"))
            )
        
        if len(admins) == 1:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Cannot delete the last admin"))
            )
            
        success = await delete_document(settings.ADMIN_COLLECTION, admin_id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed deleting admin"))
            )
            
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Admin deleted successfully"))
        )
    except Exception as e:
        logger.error(f"Admin error deleting admin {admin_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed deleting admin"))
        )