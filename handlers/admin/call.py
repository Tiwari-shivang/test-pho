import logging
from fastapi import APIRouter, status, Request, HTTPException, Path, Query, Security    
from fastapi.responses import JSONResponse
from models.call import Call, CallList
from models.company import Company, CompanyList
from models.admin import Admin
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
from datetime import datetime

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("", status_code=status.HTTP_200_OK)
async def admin_list_calls(
    request: Request,
    company_id: str = Query(..., description="Company ID to filter calls"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Number of items per page"),
    assistant_id: Optional[str] = Query(None, description="Filter by assistant ID"),
    phone_number: Optional[str] = Query(None, description="Filter by phone number"),
    call_status: Optional[str] = Query(None, description="Filter by call status"),
    start_date: Optional[datetime] = Query(None, description="Filter by start date"),
    end_date: Optional[datetime] = Query(None, description="Filter by end date"),
    sort_field: str = Query("started_at", description="Field to sort by"),
    sort_by: str = Query("DESC", description="Sort direction"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to list all calls for a specific company with filtering and pagination"""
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
        
        # Add optional filters
        if assistant_id:
            filter_dict["assistant_id"] = assistant_id
        if phone_number:
            filter_dict["phone_number"] = phone_number
        if call_status:
            filter_dict["status"] = call_status
        
        # Get calls for the specified company
        calls = await get_documents(
            collection=settings.CALLS_COLLECTION,
            filter=filter_dict,
            model=CallList,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )
        
        total_items = await count_documents(
            collection=settings.CALLS_COLLECTION,
            filters=filter_dict
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "calls": calls,
                    "company_id": company_id,
                    "page": page,
                    "page_size": page_size,
                    "total_items": total_items
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving calls for company {company_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting calls"))
        )

@router.get("/{call_id}", status_code=status.HTTP_200_OK)
async def admin_get_call(
    request: Request,
    call_id: str = Path(..., description="Call ID"),
    company_id: str = Query(..., description="Company ID for verification"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to get specific call information"""
    try:
        # Verify company exists
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )

        # Get the call
        call = await get_document_by_id(settings.CALLS_COLLECTION, call_id, Call)
        if not call:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Call not found"))
            )
        
        # Verify call belongs to the specified company
        if hasattr(call, 'company_id') and call.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Call does not belong to this company"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "call": call,
                    "company_id": company_id
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving call {call_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting call"))
        )
