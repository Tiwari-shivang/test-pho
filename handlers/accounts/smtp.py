from fastapi import APIRouter, Request, status, Path, HTTPException, Security
from fastapi.responses import JSONResponse
from typing import List
import uuid
import logging
from datetime import datetime, timezone
from models.smtp_settings import SMTPSettings
from models.response import APIResponse
from pydantic import BaseModel
from services.firestore_service import get_document_by_id, add_document, update_document
from config.config import settings
from fastapi.encoders import jsonable_encoder
import logging
from middleware.user_auth import get_current_user
from models.user import User
from services.email_service import send_email_via_smtp

logger = logging.getLogger(__name__)

router = APIRouter()

class SMTPSettingsRequest(BaseModel):
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_pass: str
    sender_name: str
    sender_email: str
    is_enabled: bool

@router.get("", response_model=SMTPSettings)
async def get_smtp_settings(request: Request, current_user: User = Security(get_current_user)):
    try:
        company_id = request.state.company_id
        if not company_id:
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=jsonable_encoder(APIResponse(success=False, message="Company ID is required")))
        
        smtp_settings = await get_document_by_id(settings.SMTP_SETTINGS_COLLECTION, company_id, model=SMTPSettings)
        if not smtp_settings:
            return JSONResponse(status_code=status.HTTP_200_OK, content=jsonable_encoder(APIResponse(success=True, message="No SMTP settings found", data={})))
        return JSONResponse(status_code=status.HTTP_200_OK, content=jsonable_encoder(APIResponse(success=True, data=smtp_settings.model_dump())))
    except Exception as e:
        logger.error(f"Error getting SMTP settings: {e}")
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=jsonable_encoder(APIResponse(success=False, message="Failed to get SMTP settings")))
    
@router.put("", response_model=SMTPSettings)
async def update_smtp_settings(
    request: Request,
    smtp_settings: SMTPSettingsRequest,
    current_user: User = Security(get_current_user)
):
    try:
        company_id = request.state.company_id
        if not company_id:
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=jsonable_encoder(APIResponse(success=False, message="Company ID is required")))
        
        existing_smtp_settings = await get_document_by_id(settings.SMTP_SETTINGS_COLLECTION, company_id, model=SMTPSettings)
        if not existing_smtp_settings:
            new_smtp_settings = SMTPSettings(
                id=company_id,
                company_id=request.state.company_id,
                is_enabled=smtp_settings.is_enabled,
                smtp_host=smtp_settings.smtp_host,
                smtp_port=smtp_settings.smtp_port,
                smtp_user=smtp_settings.smtp_user,
                smtp_pass=smtp_settings.smtp_pass,
                sender_name=smtp_settings.sender_name,
                sender_email=smtp_settings.sender_email,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc)
            )
            if not await add_document(settings.SMTP_SETTINGS_COLLECTION, company_id, new_smtp_settings.model_dump()):
                return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=jsonable_encoder(APIResponse(success=False, message="Failed to create SMTP settings")))
            return JSONResponse(status_code=status.HTTP_201_CREATED, content=jsonable_encoder(APIResponse(success=True, message="SMTP settings created successfully")))
        
        
        updates = {}
        if existing_smtp_settings.is_enabled != smtp_settings.is_enabled and smtp_settings.is_enabled is not None:
            updates["is_enabled"] = smtp_settings.is_enabled

        if existing_smtp_settings.sender_email != smtp_settings.sender_email and smtp_settings.sender_email is not None:
            updates["sender_email"] = smtp_settings.sender_email

        if existing_smtp_settings.sender_name != smtp_settings.sender_name and smtp_settings.sender_name is not None:
            updates["sender_name"] = smtp_settings.sender_name

        if existing_smtp_settings.smtp_host != smtp_settings.smtp_host and smtp_settings.smtp_host is not None:
            updates["smtp_host"] = smtp_settings.smtp_host

        if existing_smtp_settings.smtp_port != smtp_settings.smtp_port and smtp_settings.smtp_port is not None:
            updates["smtp_port"] = smtp_settings.smtp_port
        
        if existing_smtp_settings.smtp_user != smtp_settings.smtp_user and smtp_settings.smtp_user is not None:
            updates["smtp_user"] = smtp_settings.smtp_user

        if existing_smtp_settings.smtp_pass != smtp_settings.smtp_pass and smtp_settings.smtp_pass is not None:
            updates["smtp_pass"] = smtp_settings.smtp_pass

        if (len(updates) == 0):
            return JSONResponse(status_code=status.HTTP_200_OK, content=jsonable_encoder(APIResponse(success=False, message="No changes to update")))

        if not await update_document(settings.SMTP_SETTINGS_COLLECTION, company_id, updates):
            logger.error(f"Failed to update SMTP settings: {updates}")
            return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=jsonable_encoder(APIResponse(success=False, message="Failed to update SMTP settings")))
        return JSONResponse(status_code=status.HTTP_200_OK, content=jsonable_encoder(APIResponse(success=True, message="SMTP settings updated successfully")))
    except Exception as e:
        logger.error(f"Error updating SMTP settings: {e}")
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=jsonable_encoder(APIResponse(success=False, message="Failed to update SMTP settings")))

class TestSMTPRequest(BaseModel):
    to_email: str
    subject: str
    body: str

@router.post("/test", response_model=APIResponse)
async def test_smtp_settings(request: Request, test_request: TestSMTPRequest, current_user: User = Security(get_current_user)):
    try:
        company_id = request.state.company_id
        if not company_id:
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=jsonable_encoder(APIResponse(success=False, message="Company ID is required")))
        
        smtp_settings = await get_document_by_id(settings.SMTP_SETTINGS_COLLECTION, company_id, model=SMTPSettings)
        success = send_email_via_smtp(
            email=test_request.to_email,
            subject=test_request.subject,
            content=test_request.body,
            smtp_host=smtp_settings.smtp_host,
            smtp_port=smtp_settings.smtp_port,
            smtp_user=smtp_settings.smtp_user,
            smtp_pass=smtp_settings.smtp_pass,
            sender_name=smtp_settings.sender_name,
            sender_email=smtp_settings.sender_email
        )
        if success:
            return JSONResponse(status_code=status.HTTP_200_OK, content=jsonable_encoder(APIResponse(success=True, message="SMTP settings updated successfully")))
        else:
            return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=jsonable_encoder(APIResponse(success=False, message="Failed to test SMTP settings")))
    except Exception as e:
        logger.error(f"Error testing SMTP settings: {e}")
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=jsonable_encoder(APIResponse(success=False, message="Failed to test SMTP settings")))