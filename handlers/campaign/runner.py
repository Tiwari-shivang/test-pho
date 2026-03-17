import os
import json
import logging
import asyncio
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Request, HTTPException, Path, Header, Security, status
from fastapi.responses import JSONResponse
from typing import Optional, Dict, Any
from fastapi.encoders import jsonable_encoder
from middleware.user_auth import get_current_user
from models.response import APIResponse
from models.campaign import Campaign, CampaignStatus
from models.user import User
from services.firestore_service import get_document_by_id, update_document
from config.config import settings
import asyncio
import json
import logging
import os

router = APIRouter()
logger = logging.getLogger(__name__)



async def monitor_call_status(call_id: str, campaign_id: str, company_vapi_key: str, contact_info: Dict[str, Any]):
    """
    Monitor a call's status and update the campaign data accordingly.
    No automatic retries - just monitoring and data updates.
    """
    from services.vapi_service import vapi_get_call
    from models.company import Company
    from models.assistant import Assistant
    from models.phone_number import PhoneNumber
    
    try:
        # Wait for call to potentially start (give it some time)
        await asyncio.sleep(30)
        
        max_monitoring_time = 600  # 10 minutes
        check_interval = 30  # Check every 30 seconds
        monitoring_start = datetime.now(timezone.utc)
        
        while (datetime.now(timezone.utc) - monitoring_start).seconds < max_monitoring_time:
            try:
                # Get call details from VAPI
                call_data = await vapi_get_call(company_vapi_key, call_id)
                
                if call_data:
                    # Update campaign with latest call data
                    await update_campaign_call_data(campaign_id, call_id, call_data, contact_info)
                    
                    # Check if call has ended
                    call_status = getattr(call_data, 'status', None) or call_data.get('status')
                    
                    if call_status in ['ended', 'completed', 'failed']:
                        # Get the end reason for logging
                        end_reason = getattr(call_data, 'ended_reason', None) or call_data.get('endReason') or call_data.get('end_reason')
                        
                        logger.info(f"Call {call_id} ended with status: {call_status}, reason: {end_reason}")
                        
                        # No automatic retries - just log and end monitoring
                        break
                
                await asyncio.sleep(check_interval)
                
            except Exception as e:
                logger.error(f"Error monitoring call {call_id}: {str(e)}")
                await asyncio.sleep(check_interval)
                
    except Exception as e:
        logger.error(f"Critical error in call monitoring for {call_id}: {str(e)}")

async def calculate_campaign_counters(calls_data: Dict[str, Any]) -> Dict[str, int]:
    """
    Calculate campaign counters based on current call statuses.
    """
    counters = {
        "calls_counter_scheduled": 0,
        "calls_counter_queued": 0,
        "calls_counter_in_progress": 0,
        "calls_counter_ended_voicemail": 0,
        "calls_counter_ended": 0
    }
    
    for call_id, call_json in calls_data.items():
        try:
            if isinstance(call_json, str):
                call_data = json.loads(call_json)
            else:
                call_data = call_json
            
            status = call_data.get("status", "unknown")
            end_reason = call_data.get("end_reason") or call_data.get("endReason")
            
            # Count based on status
            if status == "scheduled":
                counters["calls_counter_scheduled"] += 1
            elif status == "queued":
                counters["calls_counter_queued"] += 1
            elif status in ["in-progress", "ringing"]:
                counters["calls_counter_in_progress"] += 1
            elif status == "ended":
                if end_reason == "voicemail":
                    counters["calls_counter_ended_voicemail"] += 1
                else:
                    counters["calls_counter_ended"] += 1
            elif status in ["completed", "failed"]:
                # Treat completed/failed as ended
                counters["calls_counter_ended"] += 1
                
        except (json.JSONDecodeError, AttributeError) as e:
            logger.warning(f"Could not parse call data for {call_id}: {str(e)}")
            continue
    
    return counters

async def is_campaign_completed(campaign: 'Campaign', counters: Dict[str, int]) -> bool:
    """
    Check if campaign is completed by verifying:
    1. All contacts have been processed (calls made for all contacts)
    2. All calls are in final states (no active/in-progress calls)
    """
    try:
        # Check if all contacts have been processed
        total_contacts = len(campaign.contacts) if campaign.contacts else 0
        total_calls_made = len(campaign.calls) if campaign.calls else 0
        
        # If no contacts or no calls made yet, not completed
        if total_contacts == 0 or total_calls_made == 0:
            return False
        
        # Check if all contacts have been called
        if total_calls_made < total_contacts:
            return False
        
        # Check if all calls are in final states (no active or pending calls)
        active_calls = (
            counters.get("calls_counter_scheduled", 0) +
            counters.get("calls_counter_queued", 0) +
            counters.get("calls_counter_in_progress", 0)
        )
        
        # Campaign is completed if no active calls remain
        return active_calls == 0
        
    except Exception as e:
        logger.error(f"Error checking campaign completion: {str(e)}")
        return False

async def complete_campaign(campaign_id: str, company):
    """
    Mark campaign as completed and clean up scheduler job
    """
    try:
        from handlers.campaign.helper import delete_campaign_scheduler_job
        from services.firestore_service import update_document
        from models.campaign import CampaignStatus
        
        # Delete the scheduler job
        await delete_campaign_scheduler_job(campaign_id, company)
        
        # Mark campaign as ended
        update_data = {
            "status": CampaignStatus.ENDED.value,
            "ended_reason": "completed",
            "end_date": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc)
        }
        
        await update_document(settings.CAMPAIGN_COLLECTION, campaign_id, update_data)
        logger.info(f"Campaign {campaign_id} marked as completed and scheduler job deleted")
        
    except Exception as e:
        logger.error(f"Error completing campaign {campaign_id}: {str(e)}")

async def update_campaign_call_data(campaign_id: str, call_id: str, call_data: Any, contact_info: Dict[str, Any] = None):
    """
    Update the campaign with the latest call data and recalculate counters.
    """
    try:
        # Get current campaign
        campaign = await get_document_by_id(settings.CAMPAIGN_COLLECTION, campaign_id, Campaign)
        if not campaign:
            logger.error(f"Campaign {campaign_id} not found for call update")
            return
        
        # Ensure calls dict exists
        if not campaign.calls:
            campaign.calls = {}
        
        # Generate contact_key for consistent storage
        if contact_info:
            contact_key = f"{contact_info['phone']}_{contact_info['name']}"
        else:
            # Fallback: try to find existing contact_key by searching for call_id in stored data
            contact_key = None
            for key, stored_call_json in campaign.calls.items():
                try:
                    if isinstance(stored_call_json, str):
                        stored_call_data = json.loads(stored_call_json)
                    else:
                        stored_call_data = stored_call_json
                    
                    if stored_call_data.get("call_id") == call_id:
                        contact_key = key
                        break
                except (json.JSONDecodeError, AttributeError):
                    continue
            
            if not contact_key:
                logger.warning(f"Could not find contact_key for call_id {call_id}, using call_id as fallback")
                contact_key = call_id
        
        # Prepare call data with consistent structure
        if isinstance(call_data, dict):
            updated_call_data = call_data.copy()
        else:
            updated_call_data = jsonable_encoder(call_data)
        
        # Ensure required fields are present
        updated_call_data.update({
            "call_id": call_id,
            "updated_at": datetime.now(timezone.utc).isoformat()
        })
        
        if contact_info:
            updated_call_data.update({
                "contact_name": contact_info["name"],
                "contact_phone": contact_info["phone"]
            })
        
        # Convert to JSON format for storage
        call_json = json.dumps(updated_call_data)
        
        # Update with consistent contact_key format
        campaign.calls[contact_key] = call_json
        
        # Calculate updated counters based on all call statuses
        counters = await calculate_campaign_counters(campaign.calls)
        
        # Update campaign in database with new call data and counters
        update_data = {
            "calls": campaign.calls,
            "updated_at": datetime.now(timezone.utc),
            **counters  # Include all counter updates
        }
        
        await update_document(settings.CAMPAIGN_COLLECTION, campaign_id, update_data)
        logger.debug(f"Updated campaign {campaign_id} with call data for {call_id} and counters: {counters}")
        
        # Check if campaign is completed after call status update
        try:
            if await is_campaign_completed(campaign, counters):
                logger.info(f"Campaign {campaign_id} completed after call {call_id} update. Initiating cleanup...")
                
                # Get company details for scheduler cleanup
                from models.company import Company
                company = await get_document_by_id(settings.COMPANY_COLLECTION, campaign.company_id, Company)
                if company:
                    await complete_campaign(campaign_id, company)
                else:
                    logger.error(f"Company {campaign.company_id} not found for campaign completion cleanup")
                    
        except Exception as e:
            logger.error(f"Error checking campaign completion after call update for {campaign_id}: {str(e)}")
        
    except Exception as e:
        logger.error(f"Error updating campaign call data for {call_id}: {str(e)}")


@router.post("/{campaign_id}")
async def run_campaign_handler(
    request: Request,
    campaign_id: str = Path(...),
    x_job_secret: Optional[str] = Header(None, alias="X-JOB-SECRET")
):
    """
    Run a scheduled campaign - called by Cloud Scheduler
    """
    try:
        # Verify the job secret header
        expected_secret = os.getenv('X-JOB-SECRET')
        if not expected_secret:
            logger.error("X-JOB-SECRET environment variable not set")
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Server configuration error"))
            )
        
        if not x_job_secret or x_job_secret != expected_secret:
            logger.warning(f"Unauthorized campaign run attempt for campaign {campaign_id}")
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=jsonable_encoder(APIResponse(success=False, message="Unauthorized"))
            )
        
        # Get campaign details
        campaign = await get_document_by_id(settings.CAMPAIGN_COLLECTION, campaign_id, Campaign)
        if not campaign:
            logger.error(f"Campaign {campaign_id} not found")
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Campaign not found"))
            )
        
        if campaign.status == CampaignStatus.ENDED.value:
            logger.info(f"Campaign {campaign_id} is already ended")
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(APIResponse(success=True, message="Campaign is already ended"))
            )
        
        if campaign.started_at:
            raw_started_at = campaign.started_at
            logger.info(f"Raw started_at value: {raw_started_at} ({type(raw_started_at)})")

            # Normalize started_at into a datetime object
            if isinstance(raw_started_at, datetime):
                started_at = raw_started_at
            elif isinstance(raw_started_at, str):
                if "T" in raw_started_at:  # ISO string
                    started_at = datetime.fromisoformat(raw_started_at.replace("Z", "+00:00"))
                elif raw_started_at.isdigit():  # Unix timestamp string
                    started_at = datetime.fromtimestamp(int(raw_started_at), tz=timezone.utc)
                else:
                    raise ValueError(f"Unrecognized datetime format: {raw_started_at}")
            elif isinstance(raw_started_at, (int, float)):
                started_at = datetime.fromtimestamp(raw_started_at, tz=timezone.utc)
            else:
                raise TypeError(f"Unsupported type for started_at: {type(raw_started_at)}")

            # Compare with current UTC time
            if started_at > datetime.now(timezone.utc):
                logger.info(f"Campaign {campaign_id} is not ready to run yet")
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content=jsonable_encoder(
                        APIResponse(success=True, message="Campaign is not ready to run yet")
                    )
                )

        # Log the campaign run
        logger.info(f"Running campaign: {campaign_id} (Name: {campaign.name}, Company ID: {campaign.company_id})")
        
        # Import here to avoid circular imports
        from services.vapi_service import vapi_create_call
        from models.company import Company
        from models.assistant import Assistant
        from models.phone_number import PhoneNumber
        from services.firestore_service import update_document
        
        # Get company details
        company = await get_document_by_id(settings.COMPANY_COLLECTION, campaign.company_id, Company)
        if not company:
            logger.error(f"Company {campaign.company_id} not found for campaign {campaign_id}")
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Get assistant details
        assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, campaign.assistant_id, Assistant)
        if not assistant:
            logger.error(f"Assistant {campaign.assistant_id} not found for campaign {campaign_id}")
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
            )
        
        # Get phone number details
        phone_number = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, campaign.phone_number_id, PhoneNumber)
        if not phone_number:
            logger.error(f"Phone number {campaign.phone_number_id} not found for campaign {campaign_id}")
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number not found"))
            )
        
        # Filter contacts that haven't been called yet
        all_contacts = campaign.contacts or []
        calls_made = campaign.calls or {}
        
        # Find contacts that haven't been called at all (no retries)
        pending_contacts = []
        for contact in all_contacts:
            contact_key = f"{contact.phone_number}_{contact.name}"
            # Skip if this contact has already been called (regardless of outcome)
            if contact_key not in calls_made:
                pending_contacts.append(contact)
        
        if not pending_contacts:
            logger.info(f"No pending contacts for campaign {campaign_id}")
            await complete_campaign(campaign_id, company)
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(APIResponse(
                    success=True, 
                    message=f"Campaign {campaign_id} has no pending contacts",
                    data={
                        "campaign_id": campaign_id,
                        "calls_made": 0,
                        "total_contacts": len(all_contacts),
                        "pending_contacts": 0
                    }
                ))
            )
        
        # Limit to maximum 10 calls per execution
        MAX_CALLS_PER_RUN = 10
        contacts_to_call = pending_contacts[:MAX_CALLS_PER_RUN]
        
        logger.info(f"Processing {len(contacts_to_call)} contacts for campaign {campaign_id}")
        
        # Track call results
        call_results = []
        successful_calls = 0
        failed_calls = 0
        
        # Create calls for each contact
        for contact in contacts_to_call:
            try:
                # Get transient assistant data
                try:
                    transient_assistant = await assistant.get_assistant(contact.phone_number)
                except Exception as e:
                    logger.error(f"Failed to get transient assistant for campaign {campaign_id}: {str(e)}")
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=jsonable_encoder(APIResponse(success=False, message="Failed to get assistant data"))
                    )
                # Prepare call request
                call_request = {
                    "assistant": transient_assistant,
                    "phone_number_id": phone_number.vapi_phone_number_id,
                    "customer": {
                        "number": contact.phone_number,  # Use actual contact phone number
                        "name": contact.name,
                        "email": contact.email if contact.email else None
                    }
                }
                
                # Create call via VAPI
                call_result = await vapi_create_call(company.vapi_private_key, call_request)
                
                if call_result:
                    successful_calls += 1
                    call_id = call_result.id if hasattr(call_result, 'id') else getattr(call_result, 'id', 'unknown')
                    contact_key = f"{contact.phone_number}_{contact.name}"
                    
                    # Store call data using contact_key for consistent lookup
                    if not campaign.calls:
                        campaign.calls = {}
                        campaign.calls = {}
                    
                    # Store the full VAPI call result with additional metadata
                    call_data = jsonable_encoder(call_result)
                    call_data.update({
                        "status": "success",
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "contact_name": contact.name,
                        "contact_phone": contact.phone_number,
                        "call_id": call_id
                    })
                    campaign.calls[contact_key] = json.dumps(call_data)
                    
                    call_results.append({
                        "contact": contact.name,
                        "phone": contact.phone_number,
                        "status": "success",
                        "call_id": call_id
                    })
                    
                    logger.info(f"Successfully created call for {contact.name} ({contact.phone_number}) - Call ID: {call_id}")
                    
                    # Prepare contact info for monitoring
                    contact_info = {
                        "name": contact.name,
                        "phone": contact.phone_number,
                        "email": contact.email,
                        "retry_count": 0
                    }
                    
                    # Start background monitoring task for this call
                    asyncio.create_task(monitor_call_status(
                        call_id, 
                        campaign_id, 
                        company.vapi_private_key, 
                        contact_info
                    ))
                else:
                    failed_calls += 1
                    contact_key = f"{contact.phone_number}_{contact.name}"
                    
                    failed_call_data = {
                        "status": "failed", 
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "contact_name": contact.name,
                        "contact_phone": contact.phone_number,
                        "error": "Failed to create call - VAPI returned None"
                    }
                    
                    if not campaign.calls:
                        campaign.calls = {}
                    campaign.calls[contact_key] = json.dumps(failed_call_data)
                    
                    call_results.append({
                        "contact": contact.name,
                        "phone": contact.phone_number,
                        "status": "failed",
                        "error": "Failed to create call"
                    })
                    
                    logger.error(f"Failed to create call for {contact.name} ({contact.phone_number}) - VAPI returned None")
                    
            except Exception as e:
                failed_calls += 1
                contact_key = f"{contact.phone_number}_{contact.name}"
                
                error_call_data = {
                    "status": "failed",
                    "created_at": datetime.now(timezone.utc).isoformat(), 
                    "contact_name": contact.name,
                    "contact_phone": contact.phone_number,
                    "error": str(e)
                }
                
                if not campaign.calls:
                    campaign.calls = {}
                campaign.calls[contact_key] = json.dumps(error_call_data)
                
                call_results.append({
                    "contact": contact.name,
                    "phone": contact.phone_number,
                    "status": "failed",
                    "error": str(e)
                })
                
                logger.error(f"Exception creating call for {contact.name} ({contact.phone_number}): {str(e)}")
        
        # Calculate updated counters based on all call statuses
        counters = await calculate_campaign_counters(campaign.calls)
        
        # Update campaign counters and call data
        update_data = {
            "calls": campaign.calls,
            "updated_at": datetime.now(timezone.utc),
            **counters  # Include all calculated counters
        }
        
        # Update campaign in database
        try:
            await update_document(settings.CAMPAIGN_COLLECTION, campaign_id, update_data)
            logger.info(f"Updated campaign {campaign_id} with {successful_calls} new calls")
        except Exception as e:
            logger.error(f"Failed to update campaign {campaign_id}: {str(e)}")
        
        # Check if campaign is completed after processing calls
        try:
            # Update campaign object with latest call data for completion check
            campaign.calls = campaign.calls or {}
            
            if await is_campaign_completed(campaign, counters):
                logger.info(f"Campaign {campaign_id} is completed. Initiating cleanup...")
                await complete_campaign(campaign_id, company)
                
                # Update response message to indicate completion
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content=jsonable_encoder(APIResponse(
                        success=True, 
                        message=f"Campaign {campaign_id} completed successfully - all calls finished",
                        data={
                            "campaign_id": campaign_id,
                            "campaign_name": campaign.name,
                            "company_id": campaign.company_id,
                            "calls_processed": len(contacts_to_call),
                            "successful_calls": successful_calls,
                            "failed_calls": failed_calls,
                            "total_pending": len(pending_contacts),
                            "call_results": call_results,
                            "campaign_completed": True,
                            "scheduler_deletion_scheduled": True,
                            "scheduler_deletion_delay": "30 seconds"
                        }
                    ))
                )
            else:
                logger.info(f"Campaign {campaign_id} still has pending or active calls")
                
        except Exception as e:
            logger.error(f"Error checking campaign completion for {campaign_id}: {str(e)}")
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                message=f"Campaign {campaign_id} executed successfully",
                data={
                    "campaign_id": campaign_id,
                    "campaign_name": campaign.name,
                    "company_id": campaign.company_id,
                    "calls_processed": len(contacts_to_call),
                    "successful_calls": successful_calls,
                    "failed_calls": failed_calls,
                    "total_pending": len(pending_contacts),
                    "call_results": call_results
                }
            ))
        )
        
    except Exception as e:
        logger.error(f"Error running campaign {campaign_id}: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=f"Failed to run campaign: {str(e)}"))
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
