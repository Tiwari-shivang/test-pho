import logging
import uuid
from fastapi import APIRouter, status, Request, Depends, HTTPException, Path, Response
from fastapi.responses import JSONResponse
from models.call import Call, CallList
from models.company import Company
from models.response import APIResponse
from fastapi.encoders import jsonable_encoder
from typing import List
from middleware.auth import jwt_required, check_permission
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    count_documents
)
from config.config import settings
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/list")
@jwt_required
@check_permission("manage_calls_logs")
async def get_calls_handler(
    request: Request,
    page: int = 1,
    page_size: int = 10,
    sort_field: str = "started_at",
    sort_by: str = "DESC"
):
    try:
        # Get assistants for the company
        filter_dict = {"company_id": request.company_id}
        calls = await get_documents(
            collection=settings.CALLS_COLLECTION,
            filter=filter_dict,
            model=CallList,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )

        total_number_of_calls = await count_documents(
            collection=settings.CALLS_COLLECTION,
            filters=filter_dict
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"calls": calls, "total_number_of_calls": total_number_of_calls}))
        )
    except Exception as e:
        logger.error(f"Error retrieving assistants: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistant"))
        )
    
@router.get("/{call_id}")
@jwt_required
@check_permission("manage_calls_logs")
async def get_call_handler(
    request: Request,
    call_id: str = Path(...)
):
    try:
        company_id = request.company_id
        call = await get_document_by_id(
            collection=settings.CALLS_COLLECTION,
            doc_id=call_id,
            model=Call
        )
        if not call:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Call not found"))
            )
        
        if call.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Unauthorized access"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=call.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error retrieving call: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistant"))
        )
    
@router.get("/assistant/{assistant_id}")
@jwt_required
@check_permission("manage_calls_logs")
async def get_assistant_calls_handler(
    request: Request,
    assistant_id: str = Path(...),
    page: int = 1,
    page_size: int = 10,
    sort_field: str = "started_at",
    sort_by: str = "DESC"
):
    try:
        # Get assistants for the company
        filter_dict = {
            "company_id": request.company_id,
            "assistant_id": assistant_id
        }
        calls = await get_documents(
            collection=settings.CALLS_COLLECTION,
            filter=filter_dict,
            model=CallList,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"calls": calls}))
        )
    except Exception as e:
        logger.error(f"Error retrieving assistants: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistant"))
        )