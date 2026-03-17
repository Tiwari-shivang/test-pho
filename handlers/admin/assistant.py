import logging
import uuid
from datetime import datetime
from fastapi import APIRouter, status, Request, HTTPException, Path, Query, Security    
from fastapi.responses import JSONResponse
from models.assistant import Assistant
from models.company import Company
from models.response import APIResponse
from models.admin import Admin
from fastapi.encoders import jsonable_encoder
from typing import List, Optional
from middleware.admin_auth import get_current_admin
from services.firestore_service import (
    get_documents,
    get_document,
    get_document_by_id,
    add_document,
    update_document,
    delete_document,
    count_documents
)
from config.config import settings

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("", status_code=status.HTTP_200_OK)
async def admin_list_assistants(
    request: Request,
    company_id: str = Query(..., description="Company ID to filter assistants"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Number of items per page"),
    sort_field: str = Query("created_at", description="Field to sort by"),
    sort_by: str = Query("DESC", description="Sort direction"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to list all assistants for a specific company with pagination"""
    try:
        # Verify company exists
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Get assistants for the specified company
        filter_dict = {"company_id": company_id}
        assistants = await get_documents(
            collection=settings.ASSISTANT_COLLECTION,
            filter=filter_dict,
            model=Assistant,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )

        total_items = await count_documents(
            collection=settings.ASSISTANT_COLLECTION,
            filters=filter_dict
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "assistants": assistants,
                    "company_id": company_id,
                    "page": page,
                    "page_size": page_size,
                    "total_items": total_items
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving assistants for company {company_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistants"))
        )

@router.get("/{assistant_id}", status_code=status.HTTP_200_OK)
async def admin_get_assistant(
    request: Request,
    assistant_id: str = Path(..., description="Assistant ID"),
    company_id: str = Query(..., description="Company ID for verification"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to get specific assistant information"""
    try:
        # Verify company exists
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )

        # Get the assistant
        assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        if not assistant:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "assistant": assistant,
                    "company_id": company_id
                }
            ))
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Admin error retrieving assistant {assistant_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistant"))
        )
