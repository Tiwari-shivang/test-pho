import logging
import uuid
from datetime import datetime
from fastapi import APIRouter, status, Request, Depends, HTTPException, Path
from fastapi.responses import JSONResponse
from models.department import Department, AddUpdateDepartment
from models.company import Company
from models.response import APIResponse
from fastapi.encoders import jsonable_encoder
from typing import List
from middleware.auth import jwt_required
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    add_document,
    update_document,
    delete_document
)
from config.config import settings

logger = logging.getLogger(__name__)

router = APIRouter()

@router.post("/", status_code=status.HTTP_201_CREATED)
@jwt_required
async def create_department_handler(request: Request, department_data: AddUpdateDepartment):
    try:
        if not request.company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company ID is required."))
            )

        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        existing_department = await get_documents(
            collection=settings.DEPARTMENT_COLLECTION,
            filter={"company_id": request.company_id, "name": department_data.name},
            model=Department
        )

        if len(existing_department) > 0:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(success=False, message="Department with this name already exists"))
            )

        current_time = datetime.now()
        department = Department(
            id=str(uuid.uuid4()),
            name=department_data.name,
            company_id=request.company_id,
            created_at=current_time,
            updated_at=current_time
        )
        
        data = department.model_dump()
        success = await add_document(settings.DEPARTMENT_COLLECTION, department.id, data)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to store department in database"
            )

        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data=department.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error creating department: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed creating department"
        )

@router.get("/", response_model=List[Department])
@jwt_required
async def get_departments(request: Request, page: int = 1, page_size: int = 10):
    try:
        filter_dict = {"company_id": request.company_id}
        departments = await get_documents(
            collection=settings.DEPARTMENT_COLLECTION,
            filter=filter_dict,
            model=Department,
            limit=page_size,
            offset=(page - 1) * page_size
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"departments": departments}))
        )
    except Exception as e:
        logger.error(f"Error retrieving departments: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting departments"))
        )

@router.put("/{department_id}", status_code=status.HTTP_200_OK)
@jwt_required
async def update_department(request: Request, department_data: AddUpdateDepartment, department_id: str = Path(...)):
    try:
        existing_department = await get_document_by_id(settings.DEPARTMENT_COLLECTION, department_id, Department)
        if not existing_department:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Department not found"))
            )
            
        if existing_department.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to update this department"))
            )

        # Check if name already exists for another department
        existing_with_name = await get_documents(
            collection=settings.DEPARTMENT_COLLECTION,
            filter={"company_id": request.company_id, "name": department_data.name},
            model=Department
        )
        
        if len(existing_with_name) > 0 and existing_with_name[0].id != department_id:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(success=False, message="Department with this name already exists"))
            )

        update_data = {
            "name": department_data.name,
            "updated_at": datetime.now()
        }
        
        success = await update_document(settings.DEPARTMENT_COLLECTION, department_id, update_data)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update department"))
            )
        
        updated_department = await get_document_by_id(settings.DEPARTMENT_COLLECTION, department_id, Department)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=updated_department.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error updating department: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update department: {str(e)}"
        )

@router.delete("/{department_id}", status_code=status.HTTP_204_NO_CONTENT)
@jwt_required
async def delete_department(request: Request, department_id: str = Path(...)):
    try:
        existing_department = await get_document_by_id(settings.DEPARTMENT_COLLECTION, department_id, Department)
        if not existing_department:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Department not found"))
            )
            
        if existing_department.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to delete this department"))
            )
        
        success = await delete_document(settings.DEPARTMENT_COLLECTION, department_id)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to delete department"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Successfully removed department."))
        )
    except Exception as e:
        logger.error(f"Error deleting department: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete department: {str(e)}"
        )
