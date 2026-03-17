from fastapi import APIRouter, Request, status, Path, HTTPException, UploadFile, File, Form, BackgroundTasks, Security, Header
from fastapi.responses import JSONResponse
from typing import List, Optional
import uuid
import os
import logging
import pandas as pd
import io
import json
from datetime import datetime, timezone
from models.campaign import Campaign, CampaignUpdate, CampaignContact
from models.user import User
from models.response import APIResponse
from models.company import Company
from models.assistant import Assistant, AssistantType
from models.phone_number import PhoneNumber
from typing import Literal
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    add_document,
    update_document,
    delete_document
)
from config.config import settings
from fastapi.encoders import jsonable_encoder
from middleware.user_auth import get_current_user
from dateutil import parser
from .helper import create_campaign_scheduler_job, update_campaign_scheduler_job, delete_campaign_scheduler_job, process_csv_file

router = APIRouter()
logger = logging.getLogger(__name__)

@router.post("/create", response_model=APIResponse)
async def create_campaign_handler(
    request: Request,
    name: str = Form(...),
    description: Optional[str] = Form(None),
    assistant_id: str = Form(...),
    phone_number_id: str = Form(...),
    file: Optional[UploadFile] = File(None),
    started_at: Optional[str] = Form(None),
    frequency: Optional[str] = Form("10"), # minutes between calls (1-60)
    current_user: User = Security(get_current_user)
):
    try:
        if frequency:
            frequency = int(frequency)
            if frequency < 1 or frequency > 60:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Frequency must be between 1 and 60"))
                )

        # Validate assistant exists and belongs to company
        assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        if not assistant or assistant.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found or not authorized"))
            )
        
        # Validate phone number exists and belongs to company
        phone_number = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, phone_number_id, PhoneNumber)
        if not phone_number or phone_number.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number not found or not authorized"))
            )
        
        # Get company
        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.state.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Process uploaded file if provided
        contacts = []
        uploaded_file_name = None
        
        if file:
            try:
                file_content = await file.read()
                contacts = process_csv_file(file_content, file.filename)
                uploaded_file_name = file.filename
            except Exception as e:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message=f"Error processing file: {str(e)}"))
                )
        
        # Parse datetime strings if provided
        parsed_started_at = parser.parse(started_at) if started_at else None

        # Create campaign
        campaign = Campaign(
            id=str(uuid.uuid4()),
            name=name,
            description=description,
            company_id=request.state.company_id,
            assistant_id=assistant_id,
            phone_number_id=phone_number_id,
            contacts=contacts,
            total_contacts=len(contacts),
            uploaded_file_name=uploaded_file_name,
            started_at=parsed_started_at.isoformat() if parsed_started_at else None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            created_by=request.state.user_id,
            frequency=int(frequency) if frequency else None
        )
        
        # Save to Firestore
        success = await add_document(settings.CAMPAIGN_COLLECTION, campaign.id, campaign.model_dump())
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to save campaign"))
            )
        
        # Create scheduler job if schedule_plan is provided
        success = await create_campaign_scheduler_job(campaign, frequency, company)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to create scheduler job"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data={"campaign": campaign}))
        )
        
    except Exception as e:
        logger.error(f"Error creating campaign: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=f"Failed to create campaign: {str(e)}"))
        )

@router.get("/list")
async def list_campaigns_handler(
    request: Request,
    page: int = 1,
    page_size: int = 10,
    sort_field: str = "created_at",
    sort_by: str = "DESC",
    current_user: User = Security(get_current_user)
):
    try:
        filter_dict = {"company_id": request.state.company_id}
        campaigns = await get_documents(
            collection=settings.CAMPAIGN_COLLECTION,
            filter=filter_dict,
            model=Campaign,
            limit=page_size,
            offset=(page - 1) * page_size,
            sort_field=sort_field,
            sort_by=sort_by,
        )

        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.state.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"campaigns": campaigns}))
        )
        
    except Exception as e:
        logger.error(f"Error listing campaigns: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to list campaigns"))
        )

@router.get("/{campaign_id}")
async def get_campaign_handler(
    request: Request,
    campaign_id: str = Path(...),
    current_user: User = Security(get_current_user)
):
    try:
        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.state.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        campaign = await get_document_by_id(settings.CAMPAIGN_COLLECTION, campaign_id, Campaign)
        if not campaign:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Campaign not found"))
            )
        
        if campaign.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this campaign"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"campaign": campaign}))
        )
        
    except Exception as e:
        logger.error(f"Error getting campaign: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get campaign"))
        )

@router.put("/{campaign_id}")
async def update_campaign_handler(
    request: Request,
    campaign_data: CampaignUpdate,
    campaign_id: str = Path(...),
    current_user: User = Security(get_current_user)
):
    try:
        # Get existing campaign
        existing_campaign = await get_document_by_id(settings.CAMPAIGN_COLLECTION, campaign_id, Campaign)
        if not existing_campaign:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Campaign not found"))
            )
        
        if existing_campaign.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to update this campaign"))
            )
        
        # Get company
        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.state.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Validate assistant if provided
        if campaign_data.assistant_id:
            assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, campaign_data.assistant_id, Assistant)
            if not assistant or assistant.company_id != request.state.company_id:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Assistant not found or not authorized"))
                )
        
        # Validate phone number if provided
        if campaign_data.phone_number_id:
            phone_number = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, campaign_data.phone_number_id, PhoneNumber)
            if not phone_number or phone_number.company_id != request.state.company_id:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Phone number not found or not authorized"))
                )
        # Update campaign fields
        update_data = {}
        if campaign_data.name is not None:
            update_data["name"] = campaign_data.name
        if campaign_data.description is not None:
            update_data["description"] = campaign_data.description
        if campaign_data.assistant_id is not None:
            update_data["assistant_id"] = campaign_data.assistant_id
        if campaign_data.phone_number_id is not None:
            update_data["phone_number_id"] = campaign_data.phone_number_id
        if campaign_data.status is not None:
            update_data["status"] = campaign_data.status
        if campaign_data.started_at is not None:
            update_data["started_at"] = campaign_data.started_at.isoformat()

        update_data["updated_at"] = datetime.now(timezone.utc)
        # Update in Firestore
        success = await update_document(settings.CAMPAIGN_COLLECTION, campaign_id, update_data)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update campaign"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Campaign updated successfully"))
        )
        
    except Exception as e:
        logger.error(f"Error updating campaign: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=f"Failed to update campaign: {str(e)}"))
        )

@router.delete("/{campaign_id}")
async def delete_campaign_handler(
    request: Request,
    campaign_id: str = Path(...),
    current_user: User = Security(get_current_user)
):
    try:
        # Get existing campaign
        existing_campaign = await get_document_by_id(settings.CAMPAIGN_COLLECTION, campaign_id, Campaign)
        if not existing_campaign:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Campaign not found"))
            )
        
        if existing_campaign.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to delete this campaign"))
            )
        
        # Get company
        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.state.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        
        # Delete scheduler job first
        await delete_campaign_scheduler_job(campaign_id, company)
        
        # Delete from Firestore
        success = await delete_document(settings.CAMPAIGN_COLLECTION, campaign_id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to delete campaign"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Campaign deleted successfully"))
        )
        
    except Exception as e:
        logger.error(f"Error deleting campaign: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=f"Failed to delete campaign: {str(e)}"))
        )

@router.get("/{campaign_id}/status")
async def get_campaign_call_status(
    request: Request,
    campaign_id: str = Path(...),
    current_user: User = Security(get_current_user)
):
    """
    Get current status of all calls in a campaign
    """
    try:
        # Get campaign details
        campaign = await get_document_by_id(settings.CAMPAIGN_COLLECTION, campaign_id, Campaign)
        if not campaign:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Campaign not found"))
            )
        
        if campaign.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this campaign"))
            )
        
        # Parse call data from stored JSON
        call_statuses = {}
        if campaign.calls:
            for call_id, call_json in campaign.calls.items():
                try:
                    if isinstance(call_json, str):
                        call_data = json.loads(call_json)
                    else:
                        call_data = call_json
                    
                    call_statuses[call_id] = {
                        "status": call_data.get("status", "unknown"),
                        "created_at": call_data.get("created_at") or call_data.get("createdAt"),
                        "end_reason": call_data.get("end_reason") or call_data.get("endReason"),
                        "contact_name": call_data.get("contact_name") or call_data.get("customer", {}).get("name"),
                        "contact_phone": call_data.get("contact_phone") or call_data.get("customer", {}).get("number")
                    }
                except json.JSONDecodeError:
                    call_statuses[call_id] = {"status": "parse_error", "raw_data": str(call_json)[:100]}
        
        # Calculate current counters from call data
        from handlers.campaign.runner import calculate_campaign_counters
        counters = await calculate_campaign_counters(campaign.calls or {})
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Campaign call statuses retrieved",
                data={
                    "campaign_id": campaign_id,
                    "campaign_name": campaign.name,
                    "total_calls": len(call_statuses),
                    "counters": counters,
                    "calls": call_statuses
                }
            ))
        )
        
    except Exception as e:
        logger.error(f"Error getting campaign call status {campaign_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=f"Failed to get call status: {str(e)}"))
        )

