from fastapi import APIRouter, HTTPException, Request, Security, Path
from typing import List, Optional, Dict, Any
import logging
from datetime import datetime
from pydantic import BaseModel

from models.subscription import Subscription
from models.invoice import Invoice
from models.company import Company
from models.user import User
from models.response import APIResponse
from services.stripe.subscription import subscription_service
from services.firestore_service import get_filtered_documents, get_document_by_id, update_document
from config.config import settings
from middleware.user_auth import get_current_user
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("", response_model=Dict[str, Any])
async def get_invoices(
    request: Request,
    current_user: User = Security(get_current_user)
):
    """Get invoices for the company"""
    try:
        company_id = request.state.company_id
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=404,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        invoices = await get_filtered_documents(settings.INVOICE_COLLECTION, filters=[
            {
                "field": "company_id",
                "operator": "==",
                "value": company_id
            }
        ], model=Invoice)
        
        return JSONResponse(
            status_code=200,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Invoices retrieved successfully",
                data={"invoices": invoices}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error retrieving invoices: {e}")
        return JSONResponse(
            status_code=500,
            content=jsonable_encoder(APIResponse(success=False, message=f"Error retrieving invoices: {str(e)}"))
        )
    
@router.get("/{invoice_id}", response_model=Dict[str, Any])
async def get_invoice(
    invoice_id: str,
    request: Request,
    current_user: User = Security(get_current_user)
):
    """Get an invoice by ID"""
    try:
        invoice = await get_document_by_id(settings.INVOICE_COLLECTION, invoice_id, Invoice)
        if not invoice:
            return JSONResponse(
                status_code=404,
                content=jsonable_encoder(APIResponse(success=False, message="Invoice not found"))
            )
        
        return JSONResponse(
            status_code=200,
            content=jsonable_encoder(APIResponse(success=True, message="Invoice retrieved successfully", data={"invoice": invoice.model_dump()}))
        )
    except Exception as e:
        logger.error(f"Error retrieving invoice: {e}")
        return JSONResponse(
            status_code=500,
            content=jsonable_encoder(APIResponse(success=False, message=f"Error retrieving invoice: {str(e)}"))
        )