import logging
import uuid
import re
from fastapi import APIRouter, status, Request, Depends, HTTPException, Path
from fastapi.responses import JSONResponse
from models.blocked_number import BlockedNumber
from models.company import Company
from models.response import APIResponse
from fastapi.encoders import jsonable_encoder
from typing import List
from middleware.auth import jwt_required, verification_required, check_permission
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
@verification_required
@check_permission("manage_blocked_numbers")
async def create_block_number_handler(request: Request):
    try:
        body = await request.json() 
        phone_number = body.get("phone_number", "").strip()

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
        
        existing_blocked_number = await get_documents(
            collection=settings.BLOCKED_NUMBERS_COLLECTION,
            filter={"company_id": request.company_id, "phone_number": phone_number},
            model=BlockedNumber
        )

        if len(existing_blocked_number) > 0:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,  # 409 Conflict status code
                content=jsonable_encoder(APIResponse(success=False, message="Phone number is already blocked"))
            )

        blocked_number = BlockedNumber(
            id=str(uuid.uuid4()),
            phone_number=phone_number,
            company_id=request.company_id
        )
        
        data = blocked_number.model_dump(exclude={"id"})
        success = await add_document(settings.BLOCKED_NUMBERS_COLLECTION, blocked_number.id, data)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to store blocked number in database"
            )

        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data=blocked_number.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error creating blocked number: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed creating blocked number"
        )

@router.get("/", response_model=List[BlockedNumber])
@jwt_required
@check_permission("manage_blocked_numbers")
async def get_blocked_numbers(request: Request, page: int = 1, page_size: int = 10):
    try:
        filter_dict = {"company_id": request.company_id}
        blocked_numbers = await get_documents(
            collection=settings.BLOCKED_NUMBERS_COLLECTION,
            filter=filter_dict,
            model=BlockedNumber,
            limit=page_size,
            offset=(page - 1) * page_size
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"blocked_numbers": blocked_numbers}))
        )
    except Exception as e:
        logger.error(f"Error retrieving blocked numbers: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting blocked numbers"))
        )

@router.delete("/{blocked_contact_id}", status_code=status.HTTP_204_NO_CONTENT)
@jwt_required
@check_permission("manage_blocked_numbers")
async def delete_blocked_contact(request: Request, blocked_contact_id: str = Path(...)):
    try:
        existing_contact = await get_document_by_id(settings.BLOCKED_NUMBERS_COLLECTION, blocked_contact_id, BlockedNumber)
        if not existing_contact:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Blocked numbers not found"))
            )
            
        if existing_contact.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to delete this numbers"))
            )
        
        success = await delete_document(settings.BLOCKED_NUMBERS_COLLECTION, blocked_contact_id)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to delete blocked numbers"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Successfully removed blocked numbers."))
        )
    except Exception as e:
        logger.error(f"Error deleting blocked numbers: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete blocked numbers: {str(e)}"
        )
