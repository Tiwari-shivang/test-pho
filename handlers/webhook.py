import os
from starlette.datastructures import UploadFile
import uuid
import aiohttp
import logging
from dateutil import parser
from urllib.parse import urlparse
from fastapi import APIRouter, status, Request, Response, BackgroundTasks
from fastapi.responses import JSONResponse

import phonenumbers
from phonenumbers import PhoneNumberFormat

from models import contact
from models.call import Call
from models.assistant import Assistant
from models.contact import Contact
from models.response import APIResponse
from models.phone_number import PhoneNumber
from models.user import User
from models.company import Company
from models.blocked_number import BlockedNumber
from models.zoho import ConnectedZohoAccount
from services.zoho_service import ZohoCRMService

from fastapi.encoders import jsonable_encoder
from typing import List
from services.firestore_service import (
    get_document_by_id,
    get_documents,
    get_document,
    get_filtered_documents,
    add_document,
    update_document
)
from services.twillio_service import twilio_sent_message
from handlers.billings.usage import record_minutes_notification_usage
from config.config import settings
from utils.helper import normalize_phone_for_dedup, normalize_email_for_dedup
import xml.etree.ElementTree as ET


logger = logging.getLogger(__name__)

router = APIRouter()

ALLOWED_REGIONS = ["US", "CA", "GB", "IN"]


def _ensure_str(val) -> str:
    """Coerce form value to str; Twilio form can yield list/bytes/UploadFile."""
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, (list, tuple)):
        return _ensure_str(val[0]) if val else ""
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="replace")
    return str(val)


def normalize_called_to_e164(called: str) -> str:
    """Normalize Twilio 'Called' to E.164 (+15823026765) for DB lookup."""
    called = _ensure_str(called)
    if not called:
        return ""
    s = (
        called.replace(" ", "")
        .replace("-", "")
        .replace("(", "")
        .replace(")", "")
        .replace("whatsapp:", "")
        .strip()
    )
    try:
        parsed = phonenumbers.parse(s, "US")
        if phonenumbers.is_valid_number(parsed):
            return phonenumbers.format_number(parsed, PhoneNumberFormat.E164)
    except Exception:
        pass
    return s if s.startswith("+") else f"+{s}" if s.isdigit() else called


def normalize_phone_number(number: str):
    if not number:
        return None
    number = (
        number.replace("whatsapp:", "")
        .replace(" ", "")
        .replace("-", "")
        .replace("(", "")
        .replace(")", "")
        .strip()
    )
    try:
        parsed = phonenumbers.parse(number, None)
        if not phonenumbers.is_valid_number(parsed):
            return None
        region = phonenumbers.region_code_for_number(parsed)
        if region not in ALLOWED_REGIONS:
            return None
        return phonenumbers.format_number(parsed, PhoneNumberFormat.E164)
    except:
        return None

async def process_zoho_actions(assistant_id: str, call_data: dict):
    """
    Process Zoho actions for a completed call by creating leads in Zoho CRM.
    
    Args:
        assistant_id: The ID of the assistant
        call_data: The call data from the webhook
    """
    try:
        assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        if not assistant:
            logger.warning(f"Assistant {assistant_id} not found")
            return
            
        zoho_actions = await assistant.get_zoho_actions()
        if not zoho_actions:
            logger.debug(f"No Zoho actions found for assistant {assistant_id}")
            return
        
        caller_phone = call_data.get("call", {}).get("customer", {}).get("number", "")
        if not caller_phone or caller_phone == "":
            logger.info(f"No caller phone number found in call data for assistant {assistant_id}")
            return
        
        contacts =  await get_documents(
            settings.CONTACT_COLLECTION,
            {"company_id": assistant.company_id, "phone": caller_phone},
            model=Contact,
            limit=1
        )
        call_summary = call_data.get("summary", "")
        contact_name = (contacts[0].name if contacts[0].name else "") if contacts else ""
        contact_email = (contacts[0].email if (contacts[0].email and contacts[0].email.strip()) else None) if contacts else None
        if not contact_email:
            logger.info(f"No email provided for caller {caller_phone}, skipping Zoho lead creation")
            return
        if not contact_name and not call_summary:
            logger.info("No useful data (name or call summary) for Zoho lead, skipping")
            return
        company = await get_document_by_id(settings.COMPANY_COLLECTION, assistant.company_id, Company)
        company_name = company.name if company else "Unknown"

        # Split contact name into first/last (reviewer's logic from main)
        name_parts = ((contact_name or "").strip().split(None, 1) + ["", ""])[:2]
        lead_first_name = name_parts[0] or "Caller"
        lead_last_name = name_parts[1] or "Receptionist"

        lead_payload = {
            "First_Name": lead_first_name,
            "Last_Name": lead_last_name,
            "Email": normalize_email_for_dedup(contact_email),
            "Company": company_name,
            "Phone": normalize_phone_for_dedup(caller_phone),
            "Description": f"Call Summary: {call_summary}" if call_summary else "Inbound call."
        }
        for zoho_action in zoho_actions:
            try:
                zoho_account = await get_document_by_id(
                    settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
                    zoho_action.zoho_account_id,
                    ConnectedZohoAccount
                )
                
                if not zoho_account:
                    logger.warning(f"Zoho account {zoho_action.zoho_account_id} not found")
                    continue
                
                # Create Zoho service instance
                zoho_service = ZohoCRMService(
                    access_token=zoho_account.access_token,
                    refresh_token=zoho_account.refresh_token,
                    domain=zoho_account.domain,
                    account_id=zoho_account.id
                )
                
                # Extract caller information
                caller_phone = call_data.get("call", {}).get("customer", {}).get("number", "")
                call_summary = call_data.get("summary", "")

                if contacts[0].name == "" and contacts[0].email == "" and call_summary == "":
                    logger.info(f"No useful data found in call analysis for action {zoho_action.id}")
                    continue
                #code to avoid duplicate leads
                existing_lead = None
                if contacts[0].email:
                    existing_lead = zoho_service.get_lead_by_email(contacts[0].email)
                if not existing_lead and caller_phone:
                    existing_lead = zoho_service.get_lead_by_phone(caller_phone)
                if existing_lead:
                    logger.info(f"Lead already exists for email {contacts[0].email} or phone {caller_phone}, skipping creation")
                    continue
                # Create lead with hardcoded name and call summary
                lead_response = zoho_service.create_lead(
                    first_name=contacts[0].name,
                    last_name="Receptionist",
                    email=contacts[0].email if contacts[0].email != "" else "ai@receptionist.com",  # Default email since it's required
                    company=company.name if (company := await get_document_by_id(settings.COMPANY_COLLECTION, assistant.company_id, Company)) else "Unknown",
                    phone=caller_phone,
                    description=f"Call Summary: {call_summary}"
                )
                
                logger.info(f"Successfully created Zoho lead for action {zoho_action.id}: {lead_response}")
                
            except Exception as e:
                logger.error(f"Error creating Zoho lead for action {zoho_action.id}: {str(e)}")
                # Continue with other actions even if one fails
                continue
                
    except Exception as e:
        logger.error(f"Error processing Zoho actions for assistant {assistant_id}: {str(e)}")

def save_json_to_file(data, file_name):
    import json
    with open(file_name, 'w') as f:
        json.dump(data, f, indent=4)

@router.post("/twilio/handler", status_code=status.HTTP_200_OK)
async def twilio_call_handler(request: Request):
    try:
        raw_body = await request.body()

        # Try parsing as form data
        try:
            form_data = await request.form()
            parsed_data = dict(form_data)
        except Exception:
            parsed_data = None  # Not form-encoded
        
        # Determine content type
        content_type = request.headers.get("Content-Type", "application/x-www-form-urlencoded")
        headers = {
            "Content-Type": content_type,
        }

        called = _ensure_str(parsed_data.get("Called", ""))
        caller = _ensure_str(parsed_data.get("Caller", ""))

        # Normalize to E.164 so lookup matches Firestore (stored as +15823026765)
        called_normalized = normalize_called_to_e164(called)

        # Try lookup: first normalized, then raw
        phone_number = await get_document(
            settings.PHONE_NUMBER_COLLECTION,
            "phone_number",
            "==",
            called_normalized,
            model=PhoneNumber
        )
        if not phone_number and called != called_normalized:
            phone_number = await get_document(
                settings.PHONE_NUMBER_COLLECTION,
                "phone_number",
                "==",
                called,
                model=PhoneNumber
            )
        if not phone_number:
            response = ET.Element("Response")
            reject = ET.SubElement(response, "Reject", reason="rejected")
            xml_str = ET.tostring(response, encoding="utf-8", method="xml")
            
            return Response(content=xml_str, media_type="application/xml")
        
        # company  = await get_document_by_id(
        #     settings.COMPANY_COLLECTION,
        #     phone_number.company_id,
        #     model=Company
        # )
        # if not company or company.status != "approved" or company.subscription_plan == "" or company.subscription_status != "active":
        #     response = ET.Element("Response")
        #     reject = ET.SubElement(response, "Reject", reason="rejected")
        #     xml_str = ET.tostring(response, encoding="utf-8", method="xml")
            
        #     return Response(content=xml_str, media_type="application/xml")
        
        blocked_numbers = await get_documents(
            settings.BLOCKED_NUMBERS_COLLECTION,
            filter={"company_id": phone_number.company_id, "phone_number": caller},
            model=BlockedNumber
        )
        if len(blocked_numbers) > 0 :
            response = ET.Element("Response")
            reject = ET.SubElement(response, "Reject", reason="rejected")
            xml_str = ET.tostring(response, encoding="utf-8", method="xml")
            
            return Response(content=xml_str, media_type="application/xml")

        # Ensure all form values are strings before forwarding (aiohttp expects str)
        if parsed_data:
            parsed_data = {k: _ensure_str(v) for k, v in parsed_data.items()}

        vapi_url = os.getenv("VAPI_INBOUND_CALL_URL") or ""
        if not vapi_url or not isinstance(vapi_url, str):
            logger.error("VAPI_INBOUND_CALL_URL not set; cannot forward call to VAPI")
            response = ET.Element("Response")
            reject = ET.SubElement(response, "Reject", reason="rejected")
            return Response(content=ET.tostring(response, encoding="utf-8", method="xml"), media_type="application/xml")

        async with aiohttp.ClientSession() as session:
            async with session.post(
                vapi_url,
                data=raw_body if parsed_data is None else parsed_data,
                headers=headers,
            ) as response:
                response_content = await response.read()
                response_content_type = response.headers.get("Content-Type", "application/xml")

        # Ensure response content type matches the incoming request
        return Response(content=response_content, media_type=response_content_type)

    except Exception as e:
        logger.error(f"Error creating call: {str(e)}")
        # Return XML reject response
        response = ET.Element("Response")
        reject = ET.SubElement(response, "Reject", reason="rejected")
        xml_str = ET.tostring(response, encoding="utf-8", method="xml")
        
        return Response(content=xml_str, media_type="application/xml")
    

@router.options("/vapi/handler")
async def options_handler():
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Max-Age": "86400"
    }
    return Response(content="", status_code=200, headers=headers)
    
@router.post("/vapi/handler", status_code=status.HTTP_200_OK)
async def vapi_webhook_handler(request: Request, background_tasks: BackgroundTasks  ):
    request_data = await request.json()
    logger.info("VAPI WEBHOOK HIT")
    logger.info(f"Full payload: {request_data}")
    try:
        request_data = await request.json()
        logger.info("VAPI WEBHOOK HIT")
        logger.info(f"Full payload: {request_data}")
        # save_json_to_file(request_data, f"vapi_tool_request_{str(uuid.uuid4())}.json")
        data = request_data.get("message", {})
        
        if not data.get("type"):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid request type"))
            )
        
        message_type = data.get("type")
        if message_type == "assistant-request":
            return await handle_assistant_request(data, request_data)
        elif message_type in ("call-ended", "end-of-call-report"):
            return await handle_call_ended(data, background_tasks)
        else:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid request type"))
            )
    except Exception as e:
        logger.error(f"Error creating call: {str(e)}")
        request_data = await request.json()
        logger.info(f"Full payload: {request_data}")

        response = ET.Element("Response")
        reject = ET.SubElement(response, "Reject", reason="rejected")
        xml_str = ET.tostring(response, encoding="utf-8", method="xml")
        return Response(content=xml_str, media_type="application/xml")
    
def _extract_called_number(data: dict, full_request: dict = None) -> str:
    """Extract called (to) number from VAPI assistant-request payload."""
    def _from_pn(pn):
        if isinstance(pn, dict):
            return _ensure_str(pn.get("number", ""))
        if isinstance(pn, str):
            return _ensure_str(pn)
        return ""

    # Check message.phoneNumber
    num = _from_pn(data.get("phoneNumber"))
    if num:
        return num
    # Check top-level phoneNumber (VAPI sends call, phoneNumber, customer at root)
    if full_request:
        num = _from_pn(full_request.get("phoneNumber"))
        if num:
            return num
    # Fallback: call.phoneNumber, call.to, call.phoneNumberId (lookup in our DB later)
    call = data.get("call", {}) or {}
    num = _from_pn(call.get("phoneNumber") or call.get("to"))
    if num:
        return num
    if full_request:
        call = full_request.get("call", {}) or {}
        num = _from_pn(call.get("phoneNumber") or call.get("to"))
    return num or ""


async def handle_assistant_request(data, full_request: dict = None):
    try:
        called_number = _extract_called_number(data, full_request or {})
        if not called_number:
            logger.warning("assistant-request: no phone number in payload")
            # called_number = "+15823026765"  Fallback for single-number test setup
        if not called_number:
            logger.warning("assistant-request: no phone number in payload")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(
                    APIResponse(success=False, message="Phone number is required.")
                ),
            )
        # Use normalize_called_to_e164 (no region restriction for our number)
        normalized_called_number = normalize_called_to_e164(called_number) or normalize_phone_number(called_number)
        if not normalized_called_number:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Unsupported phone number region"))
            )
        # Use normalize_called_to_e164 (no region restriction for our number)
        normalized_called_number = normalize_called_to_e164(called_number) or normalize_phone_number(called_number)
        if not normalized_called_number:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Unsupported phone number region"))
            )
        phone_number = await get_document(
            settings.PHONE_NUMBER_COLLECTION,
            "phone_number",
            "==",
            normalized_called_number,
            model=PhoneNumber
        )
        if not phone_number:
            # Try raw format
            phone_number = await get_document(
                settings.PHONE_NUMBER_COLLECTION,
                "phone_number",
                "==",
                called_number,
                model=PhoneNumber
            )
        if not phone_number:
            logger.warning(f"assistant-request: phone not found for called={normalized_called_number!r}")
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Phone number not found"))
            )

        assistant_id = getattr(phone_number, "assistant_id", None) or (phone_number.assistant_id if hasattr(phone_number, "assistant_id") else None)
        if not assistant_id:
            # Phone has no assistant assigned: use first inbound assistant for this company
            assistants = await get_filtered_documents(
                settings.ASSISTANT_COLLECTION,
                filters=[
                    {"field": "company_id", "operator": "==", "value": phone_number.company_id},
                    {"field": "type", "operator": "==", "value": "inbound"},
                ],
                model=Assistant,
                limit=1,
            )
            if assistants:
                assistant_id = assistants[0].id
                logger.info(f"assistant-request: phone {normalized_called_number} had no assistant_id, using first inbound assistant {assistant_id}")
            else:
                logger.warning(f"assistant-request: phone {normalized_called_number} has no assistant_id and no inbound assistants for company {phone_number.company_id}")
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content=jsonable_encoder(APIResponse(success=False, message="Assistant not found. Assign an assistant to this phone number."))
                )

        assistant = await get_document_by_id(
            settings.ASSISTANT_COLLECTION,
            assistant_id,
            model=Assistant
        )
        if not assistant:
            logger.warning(f"assistant-request: assistant {assistant_id} not found in DB")
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
            )

        call_obj = data.get("call") or {}
        cust_obj = call_obj.get("customer") or {}
        caller_number = _ensure_str(cust_obj.get("number", ""))
        if not caller_number and full_request:
            cust = (full_request.get("customer") or (full_request.get("call") or {}).get("customer") or {})
            caller_number = _ensure_str(cust.get("number", ""))
        user_information = None
        normalized_caller_number = None
        if caller_number:
            normalized_caller_number = normalize_phone_number(caller_number)
            # Don't fail if caller normalization fails - just skip user context

        if normalized_caller_number:
            # ----------------------------------------------------------------
            # 1. Contact lookup — the primary source of returning-caller data.
            #    Query by phone number across the whole company so that a caller
            #    who was saved from a previous interaction is always recognised,
            #    regardless of which assistant they spoke to.
            # ----------------------------------------------------------------
            contacts = await get_documents(
                settings.CONTACT_COLLECTION,
                {"company_id": phone_number.company_id, "phone": normalized_caller_number},
                model=Contact,
            )

            name = ""
            email = ""
            if contacts:
                contact_record = contacts[0]
                name  = (contact_record.name  or "").strip()
                email = (contact_record.email or "").strip()
                logger.info(
                    f"Contact found for {normalized_caller_number}: "
                    f"name={name!r}, email={email!r}"
                )
            else:
                logger.info(f"No contact found for caller {normalized_caller_number}")

            # ----------------------------------------------------------------
            # 2. Call-history lookup — scoped to this company (not just this
            #    assistant) so returning callers are recognised even when they
            #    reach a different assistant on a second call.
            # ----------------------------------------------------------------
            call_logs = await get_documents(
                collection=settings.CALLS_COLLECTION,
                filter={
                    "company_id": phone_number.company_id,
                    "caller": normalized_caller_number,
                },
                model=Call,
                limit=3,
                sort_by="DESC",
                sort_field="started_at",
            )
            logger.info(
                f"Found {len(call_logs)} recent call(s) for caller {normalized_caller_number}"
            )

            # ----------------------------------------------------------------
            # 3. Build user_information.
            #
            #    KEY FIX: gate on having a known name/email OR prior calls —
            #    NOT exclusively on call_logs being non-empty.  A caller whose
            #    contact record was created from a previous call (but who is
            #    now calling this assistant for the first time) must still be
            #    greeted by name.
            #
            #    Only include keys that have actual values so the prompt stays
            #    clean (no "- name: " lines with empty values).
            # ----------------------------------------------------------------
            if name or email or call_logs:
                info: dict = {}
                if name:
                    info["name"] = name
                if email:
                    info["email"] = email
                if call_logs:
                    call_summaries = [
                        f"Date: {c.started_at}\nSummary: {c.summary}"
                        for c in call_logs
                        if c.summary
                    ]
                    if call_summaries:
                        info["previous_call_summaries"] = (
                            "Summary of recent calls:\n"
                            + "\n---\n".join(call_summaries)
                        )
                user_information = info or None

            logger.info(f"Resolved user_information: {user_information}")

        assistant_data = {
            "assistant": await assistant.get_assistant(normalized_caller_number or "", user_information)
        }

        return JSONResponse(status_code=200, content=jsonable_encoder(assistant_data))
    except Exception as e:
        logger.error(f"Error handling assistant request: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message="Invalid request type"))
        )

async def handle_call_ended(data, background_tasks: BackgroundTasks):
    try:
        raw_caller_number = data.get("call", {}).get("customer", {}).get("number", "")
        normalized_caller_number = ""
        if raw_caller_number:
            normalized_value = normalize_phone_number(raw_caller_number)
            if not normalized_value:
                logger.error("Unsupported caller phone number")
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Unsupported caller phone number"))
                )
            normalized_caller_number = normalized_value

        call_logs = Call(
            id=data.get("call", {}).get("id", str(uuid.uuid4())),
            company_id=data.get("assistant", {}).get("metadata", {}).get("company_id", ""),
            assistant_id=data.get("assistant", {}).get("metadata", {}).get("assistant_id", ""),
            started_at=data.get("startedAt", ""),
            ended_at=data.get("endedAt", ""),
            duration_minutes = data.get("durationMinutes", 0),
            duration_ms=data.get("durationMs", 0),
            duration_seconds=data.get("durationSeconds", 0),
            summary=data.get("summary", ""),
            transcript=data.get("transcript", ""),
            messages=data.get("messages", []),
            recording_url=data.get("recordingUrl", ""),
            assistant=data.get("assistant", {}),
            call=data.get("call", {}),
            caller=normalized_caller_number,
        )
        company_id = data.get("assistant", {}).get("metadata", {}).get("company_id", "")
        assistant_id = data.get("assistant", {}).get("metadata", {}).get("assistant_id", "")

        # don't store information is hipaa complianced
        if data.get("assistant", {}).get("metadata", {}).get("hipaaEnabled", False):
            call_logs.summary = ""
            call_logs.assistant = {}
            call_logs.recording_url = ""
            call_logs.messages = []
            call_logs.transcript = ""
            call_logs.call = {}

        if company_id:
            background_tasks.add_task(record_minutes_notification_usage, company_id, called_from=call_logs.caller, called_to=call_logs.assistant.get("phoneNumber", {}).get("number", ""), duration_minutes=call_logs.duration_minutes, duration_seconds=call_logs.duration_seconds)

        analysis = data.get("analysis")
        if not analysis:
            logger.info("No analysis data found")

        if analysis:
            contacts = await get_documents(
                settings.CONTACT_COLLECTION,
                {"company_id": company_id, "phone": call_logs.caller},
                model=Contact
            )
            if not contacts or len(contacts) == 0:
                logger.info(f"No contact found for caller {call_logs.caller} in company {company_id}")
                if analysis.get("structuredData", {}):
                    structured_data = analysis.get("structuredData", {})
                    if structured_data.get("name", "") != "":
                        new_contact = Contact(
                            id=str(uuid.uuid4()),
                            company_id=company_id,
                            name=structured_data.get("name", ""),
                            email=structured_data.get("email", ""),
                            phone=call_logs.caller
                        )
                        contact_success = await add_document(
                            settings.CONTACT_COLLECTION,
                            new_contact.id,
                            new_contact.model_dump()
                        )
                        if contact_success:
                            logger.info(f"Created new contact {new_contact.id} for caller {call_logs.caller}")
                        else:
                            logger.error(f"Failed to create contact for caller {call_logs.caller}")
            else:
                logger.info(f"Found existing contact(s) for caller {call_logs.caller} in company {company_id}")
                contact = contacts[0]
                if analysis.get("structuredData", {}):
                    structured_data = analysis.get("structuredData", {})
                    updates = {}
                    if structured_data.get("name", "") != "" and contact.name != structured_data.get("name", ""):
                        updates["name"] = structured_data.get("name", "")
                    if structured_data.get("email", "") != "" and contact.email != structured_data.get("email", ""):
                        updates["email"] = structured_data.get("email", "")
                    if updates:
                        contact_success = await update_document(
                            settings.CONTACT_COLLECTION,
                            contact.id,
                            updates
                        )
                        if contact_success:
                            logger.info(f"Updated contact {contact.id} for caller {call_logs.caller}")
                        else:
                            logger.error(f"Failed to update contact {contact.id} for caller {call_logs.caller}")
        # parsed_url = urlparse(call_logs.recording_url)
        # path_parts = parsed_url.path.lstrip('/').split('/', 1)
        # if len(path_parts) == 2:
        #     call_logs.recording_url =  path_parts[1]

        # if company_id is not None:
        #     updates = {}
        #     company = await get_document_by_id(settings.COMPANY_COLLECTION, data.get("assistant", {}).get("metadata", {}).get("company_id", ""), Company)
        #     updates["minutes_used"] = company.minutes_used + call_logs.duration_minutes
        #     updates["minutes_left"] = company.minutes_left - call_logs.duration_minutes

        #     if company.minutes_left < call_logs.duration_minutes :
        #         updates["minutes_left"] = 0
        #         await report_usage_handler(company.metered_components['minutes'], call_logs.duration_minutes)

        #     company_success = await update_document(settings.COMPANY_COLLECTION, company.id, updates)
        #     if not company_success:
        #         return JSONResponse(
        #             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        #             content=jsonable_encoder(APIResponse(success=False, message="Failed to save data"))
        #         )
        
        success = await add_document(
            settings.CALLS_COLLECTION,
            call_logs.id,
            call_logs.model_dump(),
        )

        # Process Zoho actions for the completed call
        if assistant_id:
            background_tasks.add_task(process_zoho_actions, assistant_id, data)
        if success:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(APIResponse(success=True, message="Call logs saved successfully"))
            )
        else:
            logger.error("Failed to save call logs")
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to save call logs"))
            )
    except Exception as e:
        logger.error(f"Error handling call end report : {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message="Invalid request type"))
        )



