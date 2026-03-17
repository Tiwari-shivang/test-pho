from fastapi import APIRouter, status, Request, Security
from fastapi.responses import JSONResponse
import json
import base64
import requests
import os
import logging
from datetime import datetime
from urllib.parse import urlencode
from typing import Optional
from pydantic import BaseModel

from models.response import APIResponse
from models.user import User
from models.company import Company
from models.zoho import ConnectedZohoAccount, ZohoIntegration, ZohoType, ZohoStatus, ZohoIntegrationList, UpdateZohoIntegration
from services.zoho_service import ZohoService, ZohoCRMService
from services.firestore_service import get_document_by_id, add_document, get_documents, delete_document, get_filtered_documents
from config.config import settings
from fastapi.encoders import jsonable_encoder
from middleware.auth import jwt_required, check_permission
from middleware.user_auth import get_current_user
from utils.helper import normalize_phone_for_dedup, normalize_email_for_dedup

logger = logging.getLogger(__name__)

router = APIRouter()

class ZohoLead(BaseModel):
    first_name: Optional[str] = "-"
    last_name: Optional[str] = "-"
    email: Optional[str] = None
    company: Optional[str] = 'AI-Receptionist'
    phone: Optional[str] = None
    description: Optional[str] = None

def get_zoho_service(account: ConnectedZohoAccount):
    """Get the appropriate Zoho service based on account type."""
    if account.provider == ZohoType.CRM.value:
        return ZohoCRMService(
            access_token=account.access_token,
            refresh_token=account.refresh_token,
            domain=account.domain
        )
    # Add other Zoho service implementations here
    raise ValueError(f"Unsupported Zoho service type: {account.provider}")

@router.post("/connect")
async def connect_zoho_account(
    request: Request,
    current_user: User = Security(get_current_user)
):
    """Authenticate user with Zoho and store credentials in ConnectedZohoAccount."""
    try:
        ZOHO_CLIENT_ID = os.getenv('ZOHO_CLIENT_ID')
        ZOHO_CLIENT_SECRET = os.getenv('ZOHO_CLIENT_SECRET')
        ZOHO_REDIRECT_URI = os.getenv("ZOHO_REDIRECT_URI")
        
        response = await request.json()
        
        if not response.get('code') or not response.get('state') or not response.get('accountsServer'):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Code and state are required"))
            )
        
        # Only support US domain (.com)
        account_server = response.get('accountsServer')
        if not account_server:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Accounts server is required"))
            )
        
        domain = account_server.split('.')[2]
        accounts_url = f"https://accounts.zoho.{domain}"
        logger.debug(f"ZOHO_CLIENT_ID: {ZOHO_CLIENT_ID}")
        logger.debug(f"ZOHO_CLIENT_SECRET: {ZOHO_CLIENT_SECRET}")
        logger.debug(f"ZOHO_REDIRECT_URI: {ZOHO_REDIRECT_URI}")
        logger.debug(f"response: {response.get('code')}")
        
        payload = {
            "code": response['code'],
            "client_id": ZOHO_CLIENT_ID,
            "client_secret": ZOHO_CLIENT_SECRET,
            "redirect_uri": ZOHO_REDIRECT_URI,
            "grant_type": "authorization_code"
        }
        
        # Log the request details for debugging
        logger.debug(f"Using Zoho US domain (.com)")
        logger.debug(f"Accounts URL: {accounts_url}")
        logger.debug(f"Authorization code received: {response.get('code')[:20]}...")
        logger.debug(f"Request payload (without secret): {dict(payload, client_secret='[HIDDEN]')}")
        
        
        try:
            logger.info(f"Sending token request to: {accounts_url}/oauth/v2/token")
            
            zoho_response = requests.post(
                 f"{accounts_url}/oauth/v2/token",
                 data=payload
            )
            
            logger.info(f"Zoho response status: {zoho_response.status_code}")
            logger.info(f"Zoho response: {zoho_response.text}")
            
            zoho_response.raise_for_status()
        except requests.exceptions.RequestException as e:
            logger.error(f"Error connecting to Zoho OAuth: {str(e)}")
            if hasattr(e, 'response') and e.response:
                logger.error(f"Response content: {e.response.text}")
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=jsonable_encoder(APIResponse(success=False, message="Unable to connect to Zoho authentication service. Please try again later."))
            )
            logger.info(f"[DEBUG] Zoho raw response: {zoho_response.text}")
        
        tokens = zoho_response.json()
        logger.info(f"Tokens received: {list(tokens.keys())}")
        
        if not tokens.get('access_token'):
            logger.error(f"No access token in response: {tokens}")
            # Check if there's an error in the response
            if 'error' in tokens:
                error_msg = f"Zoho OAuth error: {tokens.get('error')} - {tokens.get('error_description', '')}"
                logger.error(error_msg)
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message=error_msg))
                )
            
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to get access token from Zoho"))
            )
        
        # Get user info from Zoho
        try:
            zoho_service = ZohoService(
                access_token=tokens['access_token'],
                refresh_token=tokens['refresh_token'],
                domain=domain
            )
            user_info = zoho_service.get_current_user()
            org_info = zoho_service.get_organization_info()
            
            authenticated_email = user_info.get('email', '').lower()
            organization_id = org_info.get('org', [{}])[0].get('id') if org_info.get('org') else None
            
        except Exception as e:
            logger.error(f"Error getting user info from Zoho: {e}")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to get user information from Zoho"))
            )
        
        company_id = request.state.company_id
        if not company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="User not associated with any company"))
            )
        
        # Check if account already exists
        account_id = f"{authenticated_email}_{ZohoType.CRM.value}_{company_id}"
        existing_account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if existing_account:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account already connected"))
            )
        
        # Store credentials in ConnectedZohoAccount
        connected_account = ConnectedZohoAccount(
            id=account_id,
            email=authenticated_email,
            access_token=tokens['access_token'],
            refresh_token=tokens['refresh_token'],
            provider=ZohoType.CRM,
            company_id=company_id,
            domain=domain,
            organization_id=organization_id,
            created_at=datetime.now(),
            updated_at=datetime.now()
        )
        
        await add_document(
            collection=settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            doc_id=connected_account.id,
            data=connected_account.model_dump()
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Zoho account connected successfully",
                data={
                    "connected_account": connected_account.model_dump(exclude={"access_token", "refresh_token"})
                }
            ))
        )
        
    except Exception as e:
        logger.error(f"Error in Zoho authentication: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to connect Zoho account"))
        )

@router.get("")
@jwt_required
async def list_zoho_integrations(
    request: Request,
    current_user: User = Security(get_current_user)
):
    """List all Zoho integrations for the company."""
    try:
        company_id = request.state.company_id
        
        integrations = await get_filtered_documents(
            collection=settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            filters=[{"field": "company_id", "operator": "==", "value": company_id}],
            model=ConnectedZohoAccount
        )
        
        integration_list = []
        for integration in integrations:
            integration_list.append(integration.model_dump(exclude={"access_token", "refresh_token"}))
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Zoho integrations retrieved successfully",
                data={"integrations": integration_list}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error listing Zoho integrations: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to retrieve Zoho integrations"))
        )

@router.get("/{account_id}")
@jwt_required
@check_permission("view_integrations")
async def get_zoho_integration(
    request: Request,
    account_id: str,
    current_user: User = Security(get_current_user)
):
    """Get a specific Zoho integration."""
    try:
        company_id = request.state.company_id
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Zoho account retrieved successfully",
                data={"account": account.model_dump()}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error getting Zoho account: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to retrieve Zoho account"))
        )


@router.delete("/{account_id}")
@jwt_required
@check_permission("manage_integrations")
async def delete_zoho_account(
    request: Request,
    account_id: str,
    current_user: User = Security(get_current_user)
):
    """Delete a Zoho account."""
    try:
        company_id = request.state.company_id
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        # Also delete the connected account
        await delete_document(
            collection=settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            doc_id=account.id
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Zoho integration deleted successfully"))
        )
        
    except Exception as e:
        logger.error(f"Error deleting Zoho integration: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to delete Zoho integration"))
        )

@router.get("/{account_id}/contacts")
@jwt_required
@check_permission("view_integrations")
async def get_zoho_contacts(
    request: Request,
    account_id: str,
    current_user: User = Security(get_current_user)
):
    """Get contacts from Zoho CRM."""
    try:
        company_id = request.state.company_id
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        # Get contacts
        zoho_service = get_zoho_service(account)
        contacts_response = zoho_service.get_contacts()
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Contacts retrieved successfully",
                data={"contacts": contacts_response.get("data", [])}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error getting Zoho contacts: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get Zoho contacts"))
        )

@router.post("/{account_id}/contacts")
@jwt_required
@check_permission("manage_integrations")
async def create_zoho_contact(request: Request, account_id: str,
    current_user: User = Security(get_current_user)
):
    """Create a new contact in Zoho CRM."""
    try:
        company_id = request.state.company_id
        request_data = await request.json()
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        zoho_service = get_zoho_service(account)
        # Avoid duplicate contacts: check by email before creating
        email = request_data.get("email")
        if email:
            existing_contact = zoho_service.get_contact_by_email(email)
            if existing_contact:
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content=jsonable_encoder(APIResponse(
                        success=True,
                        message="Contact already exists; returning existing record.",
                        data={"contact": existing_contact, "existing": True}
                    ))
                )
        contact_response = zoho_service.create_contact(**request_data)
        
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Contact created successfully",
                data={"contact": contact_response}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error creating Zoho contact: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to create Zoho contact"))
        )

@router.put("/{account_id}/contacts/{contact_id}")
@jwt_required
@check_permission("manage_integrations")
async def update_zoho_contact(request: Request, account_id: str, contact_id: str,
    current_user: User = Security(get_current_user)
):
    """Update a contact in Zoho CRM."""
    try:
        company_id = request.state.company_id
        request_data = await request.json()
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        # Update contact
        zoho_service = get_zoho_service(account)
        contact_response = zoho_service.update_contact(contact_id, **request_data)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Contact updated successfully",
                data={"contact": contact_response}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error updating Zoho contact: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to update Zoho contact"))
        )

@router.get("/{account_id}/leads")
@jwt_required
@check_permission("view_integrations")
async def get_zoho_leads(request: Request, account_id: str,
    current_user: User = Security(get_current_user)
):
    """Get leads from Zoho CRM."""
    try:
        company_id = request.state.company_id
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        # Get leads
        zoho_service = get_zoho_service(account)
        leads_response = zoho_service.get_leads()
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Leads retrieved successfully",
                data={"leads": leads_response.get("data", [])}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error getting Zoho leads: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get Zoho leads"))
        )
    
    

@router.post("/{account_id}/leads")
@jwt_required
@check_permission("manage_integrations")
async def create_zoho_lead(request: Request, account_id: str, zoho_lead: ZohoLead,
    current_user: User = Security(get_current_user)
):
    """Create a new lead in Zoho CRM."""
    try:
        company_id = request.state.company_id
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        if not zoho_lead.email or not str(zoho_lead.email).strip():
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Email is required to create a lead"))
            )
        zoho_service = get_zoho_service(account)
        email_normalized = normalize_email_for_dedup(zoho_lead.email) if zoho_lead.email else ""
        phone_normalized = normalize_phone_for_dedup(zoho_lead.phone) if zoho_lead.phone else ""

        # Avoid duplicate leads: check for existing lead by normalized email or phone
        existing_lead = None
        if email_normalized:
            existing_lead = zoho_service.get_lead_by_email(email_normalized)
        if not existing_lead and phone_normalized:
            existing_lead = zoho_service.get_lead_by_phone(phone_normalized)
        if existing_lead:
            lead_id = existing_lead.get("id")
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(APIResponse(
                    success=True,
                    message="Lead already exists; returning existing record.",
                    data={"lead": existing_lead, "existing": True}
                ))
            )
        lead_response = zoho_service.create_lead(
            first_name=zoho_lead.first_name,
            last_name=zoho_lead.last_name,
            email=email_normalized or zoho_lead.email,
            company=zoho_lead.company,
            phone=phone_normalized or zoho_lead.phone,
            description=zoho_lead.description
        )
        
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Lead created successfully",
                data={"lead": lead_response}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error creating Zoho lead: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to create Zoho lead"))
        )

@router.put("/{account_id}/leads/{lead_id}")
@jwt_required
@check_permission("manage_integrations")
async def update_zoho_lead(request: Request, account_id: str, lead_id: str):
    """Update a lead in Zoho CRM."""
    try:
        company_id = request.company_id
        request_data = await request.json()
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        # Update lead
        zoho_service = get_zoho_service(account)
        lead_response = zoho_service.update_lead(lead_id, **request_data)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Lead updated successfully",
                data={"lead": lead_response}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error updating Zoho lead: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to update Zoho lead"))
        )

@router.get("/{account_id}/deals")
@jwt_required
@check_permission("view_integrations")
async def get_zoho_deals(request: Request, account_id: str):
    """Get deals from Zoho CRM."""
    try:
        company_id = request.company_id
        
        account = await get_document_by_id(
            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
            account_id,
            ConnectedZohoAccount
        )
        
        if not account or account.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho account not found"))
            )
        
        # Get deals
        zoho_service = get_zoho_service(account)
        deals_response = zoho_service.get_deals()
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Deals retrieved successfully",
                data={"deals": deals_response.get("data", [])}
            ))
        )
        
    except Exception as e:
        logger.error(f"Error getting Zoho deals: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get Zoho deals"))
        )

@router.get("/authorize-url")
@jwt_required
async def get_zoho_authorize_url(request: Request):
    """Get the Zoho OAuth authorization URL with required scopes."""
    try:
        ZOHO_CLIENT_ID = os.getenv('ZOHO_CLIENT_ID')
        ZOHO_REDIRECT_URI = os.getenv('ZOHO_REDIRECT_URI')
        
        if not ZOHO_CLIENT_ID or not ZOHO_REDIRECT_URI:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Zoho OAuth configuration missing"))
            )
        
        # Get domain from query parameter or use default
        domain = request.query_params.get('domain', 'com')
        
        # Validate domain
        valid_domains = ['com', 'eu', 'in', 'com.au', 'ca']
        if domain not in valid_domains:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message=f"Invalid domain. Valid domains: {', '.join(valid_domains)}"))
            )
        
        accounts_url = f"https://accounts.zoho.{domain}"
        
        # Required scopes for Zoho CRM
        scopes = [
            "ZohoCRM.modules.ALL",
            "ZohoCRM.settings.ALL",
            "ZohoCRM.users.ALL",
            "ZohoCRM.org.ALL"
        ]
        
        params = {
            "scope": ",".join(scopes),
            "client_id": ZOHO_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": ZOHO_REDIRECT_URI,
            "access_type": "offline",
            "state": f"zoho_crm_{request.company_id}_{datetime.now().timestamp()}"
        }
        
        auth_url = f"{accounts_url}/oauth/v2/auth?" + urlencode(params)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Authorization URL generated successfully",
                data={
                    "authorization_url": auth_url,
                    "domain": domain,
                    "scopes": scopes
                }
            ))
        )
        
    except Exception as e:
        logger.error(f"Error generating Zoho authorization URL: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to generate authorization URL"))
        )
