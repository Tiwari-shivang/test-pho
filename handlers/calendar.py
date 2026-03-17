from fastapi import APIRouter, status, Request
from fastapi.responses import JSONResponse
import json
import base64
import requests
import os
import logging
from datetime import datetime

from models.response import APIResponse
from models.user import User
from models.company import Company
from models.calendar import Calendar, CalendarType, CalendarStatus, CalendarList, UpdateCalendar, ConnectedCalendarAccount    
from services.google_calendar_service import GoogleCalendarService
from services.firestore_service import get_document_by_id, add_document, update_document, get_documents, delete_document
from config.config import settings
from fastapi.encoders import jsonable_encoder
from middleware.auth import jwt_required, check_permission
from services.outlook_calendar_service import OutlookCalendarService

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/config/check")
@jwt_required
async def check_calendar_config(request: Request):
    """Debug endpoint to check if calendar OAuth configuration is properly set."""
    google_client_id = os.getenv('GOOGLE_CLIENT_ID')
    google_client_secret = os.getenv('GOOGLE_CLIENT_SECRET')
    google_redirect_uri = os.getenv('GOOGLE_REDIRECT_URI')
    
    outlook_client_id = os.getenv('OUTLOOK_CLIENT_ID')
    outlook_client_secret = os.getenv('OUTLOOK_CLIENT_SECRET')
    outlook_redirect_uri = os.getenv('OUTLOOK_REDIRECT_URI')
    
    config_status = {
        "google": {
            "client_id_set": bool(google_client_id),
            "client_secret_set": bool(google_client_secret),
            "redirect_uri_set": bool(google_redirect_uri),
            "redirect_uri": google_redirect_uri  # Include actual value for debugging
        },
        "outlook": {
            "client_id_set": bool(outlook_client_id),
            "client_secret_set": bool(outlook_client_secret),
            "redirect_uri_set": bool(outlook_redirect_uri),
            "redirect_uri": outlook_redirect_uri
        }
    }
    
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=jsonable_encoder(APIResponse(success=True, message="Configuration status", data=config_status))
    )

def get_calendar_service(user: User, calendar: Calendar):
    """Get the appropriate calendar service based on calendar type."""
    if calendar.type == CalendarType.GOOGLE.value:
        return GoogleCalendarService(
            access_token=calendar.metadata.get("access_token"),
            refresh_token=calendar.metadata.get("refresh_token")
        )
    elif calendar.type == CalendarType.OUTLOOK.value:
        return OutlookCalendarService(
            access_token=calendar.metadata.get("access_token"),
            refresh_token=calendar.metadata.get("refresh_token")
        )
    # Add other calendar service implementations here
    raise ValueError(f"Unsupported calendar type: {calendar.type}")

@router.post("/connect/google")
@jwt_required
@check_permission("manage_calendars")
async def connect_google_account(request: Request):
    """Authenticate user with Google and store credentials in ConnectedCalendarAccounts."""
    try:
        GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID')
        GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET')
        GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI")
        
        # Validate environment variables
        if not all([GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REDIRECT_URI]):
            logger.error("Missing Google OAuth credentials in environment variables")
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Server configuration error. Please contact support."))
            )
        
        response = await request.json()
        if not response.get('code') or not response.get('state'):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Code and state should be passed not found"))
            )
        payload = {
            "code": response['code'],
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": GOOGLE_REDIRECT_URI,
            "grant_type": "authorization_code",
        }
        
        # Log the payload (excluding sensitive data) for debugging
        logger.info(f"Attempting Google OAuth token exchange - redirect_uri: {GOOGLE_REDIRECT_URI}, code_length: {len(response['code'])}")
        
        try:
            google_provider_response = requests.post(
                "https://oauth2.googleapis.com/token",
                data=payload,
                timeout=10
            )
            google_provider_response.raise_for_status()
        except requests.exceptions.HTTPError as e:
            # HTTP error from Google (4xx or 5xx)
            error_detail = google_provider_response.json() if google_provider_response.text else {}
            logger.error(f"Google OAuth HTTP error: {str(e)} - Response: {error_detail}")
            error_message = error_detail.get('error_description', 'Invalid or expired authorization code')
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message=f"Google authentication failed: {error_message}"))
            )
        except requests.exceptions.RequestException as e:
            # Network/connection error
            logger.error(f"Error connecting to Google OAuth: {str(e)}")
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=jsonable_encoder(APIResponse(success=False, message="Unable to connect to Google authentication service. Please try again later."))
            )
        tokens = google_provider_response.json()
        if tokens is None:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to get user credentials"))
            )
        try:
            id_token_parts = tokens['id_token'].split('.')
            id_token_payload = json.loads(base64.b64decode(id_token_parts[1] + '=' * (-len(id_token_parts[1]) % 4)))
            authenticated_email = id_token_payload.get('email', '').lower()
            expiry = id_token_payload.get('exp')
        except Exception as e:
            logger.error(f"Error decoding ID token: {e}")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to get authenticated email"))
            )
        company_id = request.company_id
        if not company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="User not associated with any company"))
            )
        
        existing_connected_account = await get_document_by_id(
            settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION,
            f"{authenticated_email}_{CalendarType.GOOGLE.value}_{company_id}",
            ConnectedCalendarAccount
        )
        if existing_connected_account:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Google account already connected"))
            )
        # Store credentials in ConnectedCalendarAccounts
        connected_account = ConnectedCalendarAccount(
            id=f"{authenticated_email}_{CalendarType.GOOGLE.value}_{company_id}",
            email=authenticated_email,
            access_token=tokens['access_token'],
            refresh_token=tokens['refresh_token'],
            expiry=expiry,
            provider=CalendarType.GOOGLE.value,
            company_id=company_id
        )
        await add_document(
            collection=settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION,
            doc_id=connected_account.id,
            data=connected_account.model_dump()
        )
        # Return the connected account info to the frontend
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Google account connected", data={
                "connected_account": connected_account.model_dump(exclude={"access_token", "refresh_token", "expiry"})
            }))
        )
    except Exception as e:
        logger.error(f"Error in Google authentication: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while getting google data"))
        )


@router.post("/connect/outlook")
@jwt_required
@check_permission("manage_calendars")
async def connect_outlook_account(request: Request):
    """Authenticate user with Outlook and store credentials in ConnectedCalendarAccounts."""
    try:
        OUTLOOK_CLIENT_ID = os.getenv('OUTLOOK_CLIENT_ID')
        OUTLOOK_CLIENT_SECRET = os.getenv('OUTLOOK_CLIENT_SECRET')
        OUTLOOK_REDIRECT_URI = os.getenv("OUTLOOK_REDIRECT_URI")

        response = await request.json()
        if not response.get('code'):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Missing auth code"))
            )

        # Exchange code for tokens
        try:
            token_response = requests.post(
                "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                data={
                    'client_id': OUTLOOK_CLIENT_ID,
                    'client_secret': OUTLOOK_CLIENT_SECRET,
                    'code': response['code'],
                    'redirect_uri': OUTLOOK_REDIRECT_URI,
                    'grant_type': 'authorization_code'
                },
                headers={'Content-Type': 'application/x-www-form-urlencoded'},
                timeout=10
            )
            
            if token_response.status_code != 200:
                error_detail = token_response.text
                logger.error(f"Microsoft OAuth2 token request failed: {token_response.status_code} - {error_detail}")
                logger.error(f"Request data: client_id={OUTLOOK_CLIENT_ID}, redirect_uri={OUTLOOK_REDIRECT_URI}")
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message=f"OAuth2 token exchange failed: {error_detail}"))
                )
            
            tokens = token_response.json()
        except requests.exceptions.RequestException as e:
            logger.error(f"Request exception during token exchange: {str(e)}")
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to connect to Microsoft OAuth2 service"))
            )
        access_token = tokens.get('access_token')
        refresh_token = tokens.get('refresh_token')

        # Get user email from Graph API
        user_info = requests.get(
            "https://graph.microsoft.com/v1.0/me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10
        )
        user_info.raise_for_status()
        user_json = user_info.json()
        authenticated_email = user_json.get("userPrincipalName", "").lower()

        # Save to database
        company_id = request.company_id
        existing = await get_document_by_id(
            settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION,
            f"{authenticated_email}_{CalendarType.OUTLOOK.value}_{company_id}",
            ConnectedCalendarAccount
        )
        if existing:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Outlook account already connected"))
            )

        connected_account = ConnectedCalendarAccount(
            id=f"{authenticated_email}_{CalendarType.OUTLOOK.value}_{company_id}",
            email=authenticated_email,
            access_token=access_token,
            refresh_token=refresh_token,
            expiry=None,  # MS Graph token does not provide expiry in same way
            provider=CalendarType.OUTLOOK,
            company_id=company_id
        )
        await add_document(
            settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION,
            doc_id=connected_account.id,
            data=connected_account.model_dump()
        )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Outlook account connected", data={
                "connected_account": connected_account.model_dump(exclude={"access_token", "refresh_token"})
            }))
        )

    except requests.exceptions.RequestException as e:
        logger.error(f"Outlook token/user info fetch failed: {e}")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to connect to Outlook"))
        )
    except Exception as e:
        logger.error(f"Unhandled error: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Internal server error"))
        )

@router.get("/fetch")
@jwt_required
@check_permission("manage_calendars")
async def fetch_calendars(request: Request):
    """Fetch all calendars dynamically for a company, grouped by email."""
    try:
        company_id = request.company_id
        # Get all connected accounts for this company
        connected_accounts = await get_documents(
            collection=settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION,
            filter={"company_id": company_id},
            model=ConnectedCalendarAccount
        )

        connected_calendars = await get_documents(
            collection=settings.CALENDAR_COLLECTION,
            filter={"company_id": company_id},
            model=Calendar
        )
        # connected_calendars = [calendar.provider_id for calendar in connected_calendars]
        connected_calendars_dict = {
            calendar.provider_id: calendar.id
            for calendar in connected_calendars
        }
        
        all_calendars = {
            "google": {},
            "outlook": {},
            "others": {}
        }
        for account in connected_accounts :
            try:
                if account.provider == CalendarType.GOOGLE.value:
                    calendar_service = GoogleCalendarService(
                        access_token=account.access_token,
                        refresh_token=account.refresh_token
                    )
                    calendars = calendar_service.list_calendars()
                    for calendar in calendars:
                        if calendar["id"] in connected_calendars_dict:
                            calendar["is_connected"] = True
                            calendar["calendar_id"] = connected_calendars_dict[calendar["id"]]
                        else:
                            calendar["is_connected"] = False
                        calendar["connected_account_id"] = account.id
                    all_calendars["google"][account.email] = calendars
                elif account.provider == CalendarType.OUTLOOK.value:
                    calendar_service = OutlookCalendarService(
                        access_token=account.access_token,
                        refresh_token=account.refresh_token
                    )
                    calendars = calendar_service.list_calendars()
                    for calendar in calendars:
                        if calendar["id"] in connected_calendars_dict:
                            calendar["is_connected"] = True
                            calendar["calendar_id"] = connected_calendars_dict[calendar["id"]]
                        else:
                            calendar["is_connected"] = False
                        calendar["connected_account_id"] = account.id
                    all_calendars["outlook"][account.email] = calendars
                else:
                    all_calendars["others"][account.email] = []
            except Exception as e:
                logger.error(f"Error fetching calendars for {account.email}: {e}")
                all_calendars[account.email] = []
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"calendars": all_calendars}))
        )
    except Exception as e:
        logger.error(f"Error in fetch_calendars: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to fetch calendars"))
        )

@router.post("/connect")
@jwt_required
@check_permission("manage_calendars")
async def connect_selected_calendar(request: Request):
    """Add a selected calendar to the app's database for ongoing use."""
    try:
        data = await request.json()
        calendar_id = data.get("calendar_id")
        connected_account_id = data.get("connected_account_id")
        if not calendar_id or not connected_account_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="calendar_id and connected_account_id are required"))
            )
        # Get the connected account
        account = await get_document_by_id(
            settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION,
            connected_account_id,
            ConnectedCalendarAccount
        )
        if not account:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Connected account not found"))
            )
        
        existing_calendar = await get_documents(
            settings.CALENDAR_COLLECTION,
            filter={"company_id": account.company_id, "provider_id": calendar_id},
            model=Calendar
        )
        if existing_calendar:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar already connected"))
            )
        # Use credentials to fetch the calendar details
        if account.provider == CalendarType.GOOGLE.value:
            calendar_service = GoogleCalendarService(
                access_token=account.access_token,
                refresh_token=account.refresh_token
            )
        elif account.provider == CalendarType.OUTLOOK.value:
            calendar_service = OutlookCalendarService(
                access_token=account.access_token,
                refresh_token=account.refresh_token
            )
        calendar_details = None
        try:
            calendar_details = calendar_service.get_calendar(calendar_id)
        except Exception as e:
            logger.error(f"Error fetching calendar details: {e}")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to fetch calendar details"))
            )
        # Add the selected calendar to our app's database
        new_calendar = Calendar(
            company_id=account.company_id,
            email=account.email,
            type=account.provider,
            status=CalendarStatus.CONNECTED,
            provider_id=calendar_details.get('id'),
            calendar_account_id=connected_account_id,
            name=calendar_details.get('summary') if account.provider == CalendarType.GOOGLE.value else calendar_details.get('name'),
            description=calendar_details.get('description'),
            timezone=calendar_details.get('timeZone', 'America/Toronto'),
            is_primary=calendar_details.get('primary', False),
            is_active=True,
            metadata={
                'access_token': account.access_token,
                'refresh_token': account.refresh_token,
                'calendar_id': calendar_details.get('id'),
                'calendar_summary': calendar_details.get('summary'),
                'calendar_description': calendar_details.get('description'),
                'calendar_timezone': calendar_details.get('timeZone'),
                'calendar_primary': calendar_details.get('primary', False),
                'calendar_email': account.email,
            }
        )
        await add_document(
            collection=settings.CALENDAR_COLLECTION,
            doc_id=new_calendar.id,
            data=new_calendar.model_dump()
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Calendar connected", data={"calendar_id": new_calendar.id}))
        )
    except Exception as e:
        logger.error(f"Error in connect_selected_calendar: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to connect selected calendar"))
        )

@router.get("/list")
@jwt_required
@check_permission("manage_calendars")
async def list_calendars(request: Request):
    """List all calendars for a company."""
    try:
        company_id = request.company_id
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )

        # Get all calendars for the user from the database
        calendars = await get_documents(
            settings.CALENDAR_COLLECTION,
            filter={"company_id": company_id},
            model=CalendarList
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"calendars": calendars}))
        )
    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        )

@router.get("/{calendar_id}")
@jwt_required
@check_permission("manage_calendars")
async def get_calendar(request: Request, calendar_id: str):
    """Get details of a specific calendar."""
    try:
        company_id = request.company_id
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
        if not calendar:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
            )
        
        if calendar.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar does not belong to this company"))
            )
                    
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=calendar.model_dump(exclude={"metadata"})))
        )
    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        )

@router.delete("/{calendar_id}")
@jwt_required   
@check_permission("manage_calendars")
async def delete_calendar(request: Request, calendar_id: str):
    """Delete a calendar."""
    try:
        company_id = request.company_id
        calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
        if not calendar:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
            )
        
        if calendar.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar does not belong to this company"))
            )
        
        removed = await delete_document(settings.CALENDAR_COLLECTION, calendar_id)
        if not removed:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to remove calendar"))
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True))
        )
        
    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        )
    
@router.put("/{calendar_id}")
@jwt_required
@check_permission("manage_calendars")
async def update_calendar(request: Request, calendar_id: str, calendar: UpdateCalendar):
    """Update a calendar."""
    try:
        company_id = request.company_id
        existing_calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
        if not existing_calendar:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
            )
        
        if existing_calendar.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar does not belong to this company"))
            )
        
        existing_calendar.name = calendar.name
        existing_calendar.description = calendar.description
        
        success = await update_document(settings.CALENDAR_COLLECTION, existing_calendar.id, existing_calendar.model_dump())
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=success))
        )
    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        )
    
@router.delete("/accounts/{connected_account_id}")
@jwt_required
@check_permission("manage_calendars")
async def remove_calendar(request: Request, connected_account_id: str):
    """Remove a calendar."""
    try:
        connected_account = await get_document_by_id(settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION, connected_account_id, ConnectedCalendarAccount)
        if not connected_account:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
            )
        
        if connected_account.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Calendar does not belong to this company"))
            )
        
        connected_calendars = await get_documents(
            settings.CALENDAR_COLLECTION,
            filter={"company_id": request.company_id, "calendar_account_id": connected_account.id},
            model=Calendar
        )
        
        for calendar in connected_calendars:
            removed = await delete_document(settings.CALENDAR_COLLECTION, calendar.id)
            if not removed:
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to remove calendar"))
                )
        
        success = await delete_document(settings.CONNECTED_CALENDAR_ACCOUNTS_COLLECTION, connected_account_id)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=success))
        )
        
    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        )
        

# @router.post("/availability")
# @jwt_required
# async def check_availability(request: Request):
#     """Check availability across multiple calendars."""
#     try:
#         data = await request.json()
        
#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, data.get("calendar_id"), Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )
        
#         if calendar.type != CalendarType.GOOGLE:
#             return JSONResponse(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar is not a Google calendar"))
#             )
        
#         if not calendar.metadata.get("access_token") or not calendar.metadata.get("refresh_token"):
#             return JSONResponse(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar is not connected"))
#             )

#         calendar_service = GoogleCalendarService(
#             calendar.metadata.get("access_token"),
#             calendar.metadata.get("refresh_token")
#         )
        
#         availability = calendar_service.check_availability(
#             start_time=data.get("start_time"),
#             end_time=data.get("end_time"),
#             calendar_ids=data.get("calendar_ids"),
#             timezone=data.get("timezone", "America/Toronto")
#         )
#         return JSONResponse(
#             status_code=status.HTTP_200_OK,
#             content=jsonable_encoder(APIResponse(success=True, data=availability))
#         )
#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         )

# @router.post("/{calendar_id}/events")
# @jwt_required
# async def create_event(request: Request, calendar_id: str):
#     """Create a new event in a calendar."""
#     try:
#         data = await request.json()
#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )
        
#         if calendar.type != CalendarType.GOOGLE:
#             return JSONResponse(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar is not a Google calendar"))
#             )
            

#         calendar_service = GoogleCalendarService(
#             calendar.metadata.get("access_token"),
#             calendar.metadata.get("refresh_token")
#         )
        
#         event = calendar_service.create_event(
#             start_time=data.get("start_time"),
#             end_time=data.get("end_time"),
#             calendar_id=calendar.provider_id,
#             summary=data.get("summary", "Appointment Scheduling"),
#             location=data.get("location", "Online"),
#             description=data.get("description", "Booking your appointment."),
#             timezone=data.get("timezone", "America/Toronto"),
#             attendees=data.get("attendees"),
#             additional_context=data.get("additional_context")
#         )
#         return JSONResponse(
#             status_code=status.HTTP_201_CREATED,
#             content=jsonable_encoder(APIResponse(success=True, data=event))
#         )
#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         )

# @router.get("/{calendar_id}/events/{event_id}")
# @jwt_required
# async def get_event(request: Request, calendar_id: str, event_id: str):
#     """Get details of a specific event."""
#     try:
#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )

#         calendar_service = GoogleCalendarService(
#             calendar.metadata.get("access_token"),
#             calendar.metadata.get("refresh_token")
#         )
        
#         event = calendar_service.get_event(event_id, calendar_id)
#         return JSONResponse(
#             status_code=status.HTTP_200_OK,
#             content=jsonable_encoder(APIResponse(success=True, data=event))
#         )
#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         )

# @router.delete("/{calendar_id}/events/{event_id}")
# @jwt_required
# async def delete_event(request: Request, calendar_id: str, event_id: str):
#     """Delete a specific event."""
#     try:
#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )

#         calendar_service = GoogleCalendarService(
#             calendar.metadata.get("access_token"),
#             calendar.metadata.get("refresh_token")
#         )
        
#         success = calendar_service.delete_event(event_id, calendar_id)
#         return JSONResponse(
#             status_code=status.HTTP_200_OK,
#             content=jsonable_encoder(APIResponse(success=success))
#         )
#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         )

# @router.get("/{calendar_id}/events")
# @jwt_required
# async def list_events(request: Request, calendar_id: str):
#     """List events from a specific calendar."""
#     try:
#         data = await request.json()
#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )

#         calendar_service = GoogleCalendarService(
#             calendar.metadata.get("access_token"),
#             calendar.metadata.get("refresh_token")
#         )
        
#         events = calendar_service.list_events(
#             calendar_id=calendar_id,
#             time_min=data.get("time_min"),
#             time_max=data.get("time_max"),
#             max_results=data.get("max_results", 10)
#         )
#         return JSONResponse(
#             status_code=status.HTTP_200_OK,
#             content=jsonable_encoder(APIResponse(success=True, data=events))
#         )
#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         )

# @router.post("/{calendar_id}/events/batch")
# @jwt_required
# async def list_events_across_calendars(request: Request, calendar_id: str):
#     """List events from multiple calendars."""
#     try:
#         data = await request.json()
#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )

#         calendar_service = GoogleCalendarService(
#             calendar.metadata.get("access_token"),
#             calendar.metadata.get("refresh_token")
#         )
        
#         events = calendar_service.list_events_across_calendars(
#             calendar_ids=data.get("calendar_ids", ["primary"]),
#             time_min=data.get("time_min"),
#             time_max=data.get("time_max"),
#             max_results_per_calendar=data.get("max_results_per_calendar", 10)
#         )
#         return JSONResponse(
#             status_code=status.HTTP_200_OK,
#             content=jsonable_encoder(APIResponse(success=True, data=events))
#         )
#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         )

# @router.post("/{calendar_id}/connect")
# @jwt_required
# async def connect_calendar(request: Request, calendar_id: str):
#     """Connect a new calendar for a user."""
#     try:
#         data = await request.json()
        
#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )
        
#         calendar_type = data.get("type")
#         if calendar_type not in [t.value for t in CalendarType]:
#             return JSONResponse(
#                 status_code=status.HTTP_400_BAD_REQUEST,
#                 content=jsonable_encoder(APIResponse(success=False, message="Invalid calendar type"))
#             )
        
#         user = await get_document_by_id(settings.USER_COLLECTION, calendar.user_id, User)
#         if not user:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="User not found"))
#             )

#         # Create calendar record
#         calendar = Calendar(
#             company_id=calendar.company_id,
#             email=data.get("email"),
#             type=calendar_type,
#             status=CalendarStatus.PENDING,
#             metadata=data.get("metadata", {})
#         )

#         # Save calendar record
#         success = await add_document(
#             settings.CALENDAR_COLLECTION,
#             calendar.id,
#             calendar.model_dump()
#         )

#         if not success:
#             return JSONResponse(
#                 status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#                 content=jsonable_encoder(APIResponse(success=False, message="Failed to save calendar"))
#             )

#         # Initialize calendar service and check connection
#         try:
#             service = get_calendar_service(user, calendar)
#             if service.check_connection():
#                 calendar.status = CalendarStatus.CONNECTED
#                 await update_document(settings.CALENDAR_COLLECTION, calendar.id, calendar.model_dump())
#                 return JSONResponse(
#                     status_code=status.HTTP_200_OK,
#                     content=jsonable_encoder(APIResponse(success=True, data=calendar))
#                 )
#             else:
#                 calendar.status = CalendarStatus.ERROR
#                 await update_document(settings.CALENDAR_COLLECTION, calendar.id, calendar.model_dump())
#                 return JSONResponse(
#                     status_code=status.HTTP_400_BAD_REQUEST,
#                     content=jsonable_encoder(APIResponse(success=False, message="Failed to connect calendar"))
#                 )
#         except Exception as e:
#             calendar.status = CalendarStatus.ERROR
#             await update_document(settings.CALENDAR_COLLECTION, calendar.id, calendar.model_dump())
#             raise e

#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         )

# @router.delete("/{user_id}/{calendar_id}")
# @jwt_required
# async def disconnect_calendar(request: Request, user_id: str, calendar_id: str):
#     """Disconnect a calendar."""
#     try:
#         user = await get_document_by_id(settings.USER_COLLECTION, user_id, User)
#         if not user:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="User not found"))
#             )

#         calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
#         if not calendar:
#             return JSONResponse(
#                 status_code=status.HTTP_404_NOT_FOUND,
#                 content=jsonable_encoder(APIResponse(success=False, message="Calendar not found"))
#             )

#         # Update calendar status
#         calendar.status = CalendarStatus.DISCONNECTED
#         success = await update_document(settings.CALENDAR_COLLECTION, calendar.id, calendar.model_dump())

#         return JSONResponse(
#             status_code=status.HTTP_200_OK,
#             content=jsonable_encoder(APIResponse(success=success))
#         )
#     except Exception as e:
#         return JSONResponse(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             content=jsonable_encoder(APIResponse(success=False, message=str(e)))
#         ) 

@router.get("/debug/outlook-config")
@jwt_required  
@check_permission("manage_calendars")
async def debug_outlook_config(request: Request):
    """Debug endpoint to check Outlook OAuth2 configuration."""
    try:
        OUTLOOK_CLIENT_ID = os.getenv('OUTLOOK_CLIENT_ID')
        OUTLOOK_CLIENT_SECRET = os.getenv('OUTLOOK_CLIENT_SECRET')
        OUTLOOK_REDIRECT_URI = os.getenv("OUTLOOK_REDIRECT_URI")
        
        config_status = {
            "client_id_set": bool(OUTLOOK_CLIENT_ID),
            "client_id_length": len(OUTLOOK_CLIENT_ID) if OUTLOOK_CLIENT_ID else 0,
            "client_secret_set": bool(OUTLOOK_CLIENT_SECRET),
            "client_secret_length": len(OUTLOOK_CLIENT_SECRET) if OUTLOOK_CLIENT_SECRET else 0,
            "redirect_uri_set": bool(OUTLOOK_REDIRECT_URI),
            "redirect_uri": OUTLOOK_REDIRECT_URI,  # Safe to show as it's not sensitive
        }
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=config_status))
        )
    except Exception as e:
        logger.error(f"Error in debug config: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=str(e)))
        ) 