import logging
from fastapi import APIRouter, status, Request, HTTPException, Path, Query, Security
from fastapi.responses import JSONResponse
from models.admin import Admin
from models.phone_number import PhoneNumber
from models.company import Company, CompanyList
from models.response import APIResponse
from fastapi.encoders import jsonable_encoder
from typing import Optional
from middleware.admin_auth import get_current_admin
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    count_documents
)
from config.config import settings

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("", status_code=status.HTTP_200_OK)
async def admin_list_phone_numbers(
    request: Request,
    company_id: str = Query(..., description="Company ID to filter phone numbers"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Number of items per page"),
    sort_field: str = Query("created_at", description="Field to sort by"),
    sort_by: str = Query("DESC", description="Sort direction"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to list all phone numbers for a specific company with filtering and pagination"""
    try:
        # Verify company exists
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Build filter dictionary
        filter_dict = {"company_id": company_id}
        
        # Get phone numbers for the specified company
        phone_numbers = await get_documents(
            collection=settings.PHONE_NUMBER_COLLECTION,
            filter=filter_dict,
            model=PhoneNumber,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )

        total_items = await count_documents(
            collection=settings.PHONE_NUMBER_COLLECTION,
            filters=filter_dict
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "phone_numbers": phone_numbers,
                    "company_id": company_id,
                    "page": page,
                    "page_size": page_size,
                    "total_items": total_items
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving phone numbers for company {company_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting phone numbers"))
        )

@router.get("/{phone_number_id}", status_code=status.HTTP_200_OK)
async def admin_get_phone_number(
    request: Request,
    phone_number_id: str = Path(..., description="Phone Number ID"),
    company_id: str = Query(..., description="Company ID for verification"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to get specific phone number information"""
    try:
        # Verify company exists
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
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
        
        # Verify phone number belongs to the specified company
        if phone_number.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number does not belong to this company"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "phone_number": phone_number,
                    "company_id": company_id
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving phone number {phone_number_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting phone number"))
        )
