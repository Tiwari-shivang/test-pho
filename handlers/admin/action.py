import logging
from fastapi import APIRouter, status, Request, HTTPException, Path, Query, Security
from fastapi.responses import JSONResponse
from models.admin import Admin
from models.action import Action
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
async def admin_list_actions(
    request: Request,
    company_id: str = Query(..., description="Company ID to filter actions"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Number of items per page"),
    action_type: Optional[str] = Query(None, description="Filter by action type"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    sort_field: str = Query("created_at", description="Field to sort by"),
    sort_by: str = Query("DESC", description="Sort direction"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to list all actions for a specific company with filtering and pagination"""
    try:
        # Verify company exists
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=CompanyList)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Build filter dictionary
        filter_dict = {"company_id": company_id}
        
        # Add optional filters
        if action_type:
            filter_dict["type"] = action_type
        if is_active is not None:
            filter_dict["is_active"] = is_active
        
        # Get actions for the specified company
        actions = await get_documents(
            collection=settings.ACTION_COLLECTION,
            filter=filter_dict,
            model=Action,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )

        total_items = await count_documents(
            collection=settings.ACTION_COLLECTION,
            filters={"company_id": company_id}
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "actions": actions,
                    "company_id": company_id,
                    "page": page,
                    "page_size": page_size,
                    "total_items": total_items
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving actions for company {company_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting actions"))
        )

@router.get("/{action_id}")
async def admin_get_action(
    request: Request,
    action_id: str = Path(..., description="Action ID"),
    company_id: str = Query(..., description="Company ID for verification"),
    current_admin: Admin = Security(get_current_admin)
):
    """Admin endpoint to get specific action information"""
    try:
        # Verify company exists
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )

        # Get the action
        action = await get_document_by_id(settings.ACTION_COLLECTION, action_id, Action)
        if not action:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Action not found"))
            )
        
        # Verify action belongs to the specified company
        if hasattr(action, 'company_id') and action.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Action does not belong to this company"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "action": action,
                    "company_id": company_id
                }
            ))
        )
    except Exception as e:
        logger.error(f"Admin error retrieving action {action_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting action"))
        )
