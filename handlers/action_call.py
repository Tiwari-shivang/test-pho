import os
import uuid
import aiohttp
import json
import logging
from dateutil import parser
from urllib.parse import urlparse, quote
from datetime import timedelta, datetime
import pytz
import markdown2
from fastapi import APIRouter, status, Request, Response, BackgroundTasks
from fastapi.responses import JSONResponse

from models.call import Call
from models.assistant import Assistant
from models.response import APIResponse
from models.phone_number import PhoneNumber
from models.user import User
from models.company import Company
from models.booking import Booking
from models.blocked_number import BlockedNumber
from models.action import Action
from models.calendar import Calendar, CalendarType
from models.notification import NotificationGroup
from models.smtp_settings import SMTPSettings
from fastapi.encoders import jsonable_encoder
from typing import List
from services.firestore_service import (
    get_document_by_id,
    add_document,
    update_document,
    get_filtered_documents
)
from services.twillio_service import twilio_sent_message
from services.email_service import sendgrid_send_mail, send_email_via_smtp
# from handlers.stripe import report_usage_handler
from handlers.billings.usage import record_email_notification_usage, record_sms_notification_usage
from utils.helper import generate_booking_id
from config.config import settings
import xml.etree.ElementTree as ET
from services.google_calendar_service import GoogleCalendarService
from services.outlook_calendar_service import OutlookCalendarService

logger = logging.getLogger(__name__)

router = APIRouter()

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

def get_calendar_service(access_token, refresh_token):
    GOOGLE_CLIENT_ID=os.getenv('GOOGLE_CLIENT_ID')
    GOOGLE_CLIENT_SECRET=os.getenv('GOOGLE_CLIENT_SECRET')
    creds = Credentials(
        token=access_token,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET
    )
    return build('calendar', 'v3', credentials=creds)

async def update_company_and_record_usage(company_id: str, type: str, quantity: int):
    try:
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return False
        
        updates = {}
        
        if type == "minutes":
            company.minutes_used += quantity
            company.minutes_left -= quantity
            updates["minutes_used"] = company.minutes_used
            updates["minutes_left"] = company.minutes_left

            if company.minutes_left < 0:
                metered_component = f"{company.subscription_plan.lower()}_additional_minutes"
                # await report_usage_handler(company.stripe_customer_id, metered_component, quantity)
        elif type == "email":
            company.emails_sent += quantity
            company.emails_left -= quantity

            if company.emails_left < 0:
                metered_component = f"{company.subscription_plan.lower()}_additional_emails"
                # await report_usage_handler(company.stripe_customer_id, metered_component, quantity)
        elif type == "sms":
            company.sms_sent += quantity
            company.sms_left -= quantity

            if company.sms_left < 0:
                metered_component = f"{company.subscription_plan.lower()}_additional_sms"
                # await report_usage_handler(company.stripe_customer_id, metered_component, quantity)
        else:
            return False
        await update_document(settings.COMPANY_COLLECTION, company_id, updates)
        return True
    except Exception as e:
        logger.error(f"Error in company_notification_handler: {str(e)}")
        return False
    
async def handle_notification_tool(tool_call_id: str, args: dict, message: dict, background_tasks: BackgroundTasks, notification_id: str):
    try:
        # Clean up email address that may contain spaces and text replacements
        tool_email = args.get("email", "").strip().lower()
        
        tool_phone_number = args.get("phone_number", "")
        called = message.get("phoneNumber", {}).get("number", "")
        company_id = message.get("assistant", {}).get("metadata", {}).get("company_id", "")

        template_args = {k: v for k, v in args.items() if v is not None}
        # Convert any time values in template_args to human readable format
        formatted_args = {}
        for key, value in template_args.items():
            try:
                # Try to parse as ISO datetime
                dt = parser.isoparse(str(value))
                # Format to human readable
                formatted_args[key] = dt.strftime("%B %d, %Y at %I:%M %p")
            except:
                # For Email_Address, use the cleaned version
                if key == "email":
                    formatted_args[key] = tool_email
                else:
                    formatted_args[key] = value

        notification = await get_document_by_id(settings.NOTIFICATION_GROUP_COLLECTION, notification_id, NotificationGroup)
        if not notification:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Notification not found"}]}
            )
        
        smtp_settings = None
        if company_id:
            try:
                smtp_settings = await get_document_by_id(settings.SMTP_SETTINGS_COLLECTION, company_id, model=SMTPSettings)
            except Exception as e:
                logger.error(f"Failed getting SMTP details")
            
        
        for notification_group in notification.notification_groups:
            if notification_group.email_notification:
                to_email = notification_group.email
                if notification_group.is_user_group:
                    to_email = tool_email
                try:
                    email_content = notification_group.email_template.format(**formatted_args)
                    email_template = markdown2.markdown(email_content)
                    email_success = False
                    if smtp_settings and smtp_settings.is_enabled:
                        email_success = send_email_via_smtp(
                            email=to_email,
                            subject=notification_group.email_subject,
                            content=email_template,
                            cc_emails=notification_group.email_cc,
                            smtp_host=smtp_settings.smtp_host,
                            smtp_port=smtp_settings.smtp_port,
                            smtp_user=smtp_settings.smtp_user,
                            smtp_pass=smtp_settings.smtp_pass,
                            sender_name=smtp_settings.sender_name,
                            sender_email=smtp_settings.sender_email,
                            html=True
                        )
                    else:
                        email_success = sendgrid_send_mail(to_email, notification_group.email_subject, email_template, notification_group.email_cc)
                    if email_success:
                        background_tasks.add_task(
                            record_email_notification_usage,
                            company_id,
                            to_email,
                            notification_group.email_subject
                        )
                except Exception as e:
                    logger.error(f"Error in email notification tool handler: {str(e)}")
                    continue

            if notification_group.sms_notification:
                to_phone_number = notification_group.phone_number
                if notification_group.is_user_group:
                    to_phone_number = tool_phone_number
                try:
                    sms_success = twilio_sent_message(to_phone_number, called, notification_group.sms_template.format(**formatted_args))
                    if sms_success:
                        background_tasks.add_task(
                            record_sms_notification_usage,
                            company_id,
                            to_phone_number,
                            notification_group.sms_template.format(**formatted_args),
                            called
                        )
                except Exception as e:
                    logger.error(f"Error in sms notification tool handler: {str(e)}")
                    continue

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"results": [{"toolCallId": tool_call_id, "result": "Notification sent successfully"}]}
        )
                
    except Exception as e:
        logger.error(f"Error in notification tool handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": tool_call_id, "result": f"Internal server error: {str(e)}"}]}
        )

async def handle_calendar_availability(tool_call_id: str, args: dict, message: dict):
    """Handle calendar availability check tool calls"""
    try:
        # Required fields
        start_time = args.get('start_time')
        end_time = args.get('end_time')

        if not start_time:
            return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={"results": [{"toolCallId": tool_call_id, "result": "Missing required fields: start_time"}]}
            )

        if not start_time :
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Missing required fields: start_time and end_time"}]}
            )
        
        # Parse and validate datetime values
        try:
            start_time_dt = parser.isoparse(start_time)
            if end_time:
                end_time_dt = parser.isoparse(end_time)
            else:
                # Default to 30 minutes appointment
                end_time_dt = start_time_dt + timedelta(minutes=30)
            
            if end_time_dt <= start_time_dt:
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={"results": [{"toolCallId": tool_call_id, "result": "End time must be after start time"}]}
                )
            
            duration_minutes = 30
            start_time_iso = start_time_dt.isoformat()
            end_time_iso = end_time_dt.isoformat()
        except ValueError:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Invalid datetime format. Please use ISO format (YYYY-MM-DDTHH:MM:SS)"}]}
            )

        company_id = message.get("assistant", {}).get("metadata", {}).get("company_id", "")
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Company not found"}]}
            )
        timezone = company.timezone
        calendar_id = (
            message.get("assistant", {}).get("metadata", {}).get("calendar_id", "")
            or args.get("calendar_id", "")
        )
        assistant_id = message.get("assistant", {}).get("metadata", {}).get("assistant_id", "")
        assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        if not assistant:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Assistant not found"}]}
            )
        
        day_of_week = start_time_dt.strftime('%A').lower()
        booking_time = start_time_dt.strftime('%H:%M')
        # STEP 1: Get calendar by calendar_id
        if calendar_id:
            calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
            if not calendar:
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={"results": [{"toolCallId": tool_call_id, "result": "Calendar not found"}]}
                )

            # STEP 3: Check if provider has availability schedule
        if not assistant.availability:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "results": [
                        {
                            "toolCallId": tool_call_id,
                            "result": {
                                "status": "unavailable",
                                "message": f"No availability schedule set"
                            }
                        }
                    ]
                }
            )
        calendar_service = None
        if calendar.type == CalendarType.GOOGLE.value:
            calendar_service = GoogleCalendarService(
                calendar.metadata["access_token"],
                calendar.metadata["refresh_token"]
            )
        elif calendar.type == CalendarType.OUTLOOK.value:
            calendar_service = OutlookCalendarService(
                calendar.metadata["access_token"],
                calendar.metadata["refresh_token"]
            )
        else:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Invalid calendar type"}]}
            )

        # STEP 4: Check if provider is working on this day
        day_slots = getattr(assistant.availability, day_of_week, [])
        if not day_slots:
            # Provider not working on this day - find next available slots
            assistant_availability = {}
            for day in ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']:
                day_slots_temp = getattr(assistant.availability, day, [])
                if day_slots_temp:
                    assistant_availability[day] = day_slots_temp

            next_slots = calendar_service.find_next_available_slots(
                start_time=start_time_iso,
                duration_minutes=duration_minutes,
                calendar_id=calendar.provider_id,
                timezone=timezone,
                assistant_available_slots=assistant_availability,
                max_slots=5
            )
            
            if next_slots:
                next_slot = next_slots[0]
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={
                        "results": [
                            {
                                "toolCallId": tool_call_id,
                                "result": {
                                    "status": "unavailable",
                                    "message": f"Assistant is not working on {day_of_week.capitalize()}. Earliest available slot is on {next_slot['date']} at {parser.isoparse(next_slot['start']).strftime('%H:%M')}",
                                    "next_slots": next_slots[:5],
                                }
                            }
                        ]
                    }
                )
            else:
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={
                        "results": [
                            {
                                "toolCallId": tool_call_id,
                                "result": {
                                    "status": "unavailable",
                                    "message": f"No availability schedule set for {day_of_week.capitalize()} and no other available slots found in the next 7 days",
                                }
                            }
                        ]
                    }
                )

        # STEP 5: Assistant is working - check if booking time is within any availability window
        time_slot_found = False
        for slot in day_slots:
            if slot.start_time <= booking_time <= slot.end_time:
                time_slot_found = True
                break
        
        if time_slot_found:
            # STEP 6: Booking time is within working hours - check Google Calendar availability
            availability = calendar_service.check_availability(
                start_time_iso, 
                end_time_iso, 
                calendar_ids=[calendar.provider_id],
                timezone=timezone
            )
            
            if availability[calendar.provider_id]["is_available"]:
                # STEP 7: Assistant is available - generate additional slots from availability windows
                assistant_availability = {}
                for day in ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']:
                    day_slots = getattr(assistant.availability, day, [])
                    if day_slots:
                        assistant_availability[day] = day_slots

                all_available_slots = calendar_service.find_next_available_slots(
                    start_time=start_time_iso,
                    duration_minutes=duration_minutes,
                    calendar_id=calendar.provider_id,
                    timezone=timezone,
                    assistant_available_slots=assistant_availability,
                    max_slots=5
                )
                
                # Filter out the current slot from next slots to avoid duplication
                next_available_slots = [slot for slot in all_available_slots if slot["start"] != start_time_iso]

                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={
                        "results": [
                            {
                                "toolCallId": tool_call_id,
                                "result": {
                                    "status": "available",
                                    "message": f"Yes, assistant is available for appointment at this time. Should I proceed with booking?",
                                    "next_slots": next_available_slots
                                    # "availability_windows": [f"{slot['start']}-{slot['end']}" for slot in all_slots]
                                }
                            }
                        ]
                    }
                )
            else:
                # STEP 8: Provider has another appointment - find next available slots
                assistant_availability = {}
                for day in ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']:
                    day_slots = getattr(assistant.availability, day, [])
                    if day_slots:
                        assistant_availability[day] = day_slots

                next_slots = calendar_service.find_next_available_slots(
                    start_time=start_time_iso,
                    duration_minutes=duration_minutes,
                    calendar_id=calendar.provider_id,
                    timezone=timezone,
                    assistant_available_slots=assistant_availability,
                    max_slots=3
                )
                
                if next_slots:
                    next_slot = next_slots[0]
                    return JSONResponse(
                        status_code=status.HTTP_200_OK,
                        content={
                            "results": [
                                {
                                    "toolCallId": tool_call_id,
                                    "result": {
                                        "status": "unavailable",
                                        "message": f"Assistant has earliest available slot on {next_slot['date']} at {parser.isoparse(next_slot['start']).strftime('%H:%M')}",
                                        "next_slots": next_slots[:4],
                                    }
                                }
                            ]
                        }
                    )
                else:
                    return JSONResponse(
                        status_code=status.HTTP_200_OK,
                        content={
                            "results": [
                                {
                                    "toolCallId": tool_call_id,
                                    "result": {
                                        "status": "unavailable",
                                        "message": f"Assistant is not available on this slot and no other available slots found in the next 7 days",
                                    }
                                }
                            ]
                        }
                    )
        else:
            # STEP 9: Booking time is not within working hours - find next available slots
            assistant_availability = {}
            for day in ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']:
                day_slots = getattr(assistant.availability, day, [])
                if day_slots:
                    assistant_availability[day] = day_slots

            next_slots = calendar_service.find_next_available_slots(
                start_time=start_time_iso,
                duration_minutes=duration_minutes,
                calendar_id=calendar.provider_id,
                timezone=timezone,
                assistant_available_slots=assistant_availability,
                max_slots=3
            )
            
            if next_slots:
                next_slot = next_slots[0]
                # available_windows = [f"{slot['start']}-{slot['end']}" for slot in next_slots]
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={
                        "results": [
                            {
                                "toolCallId": tool_call_id,
                                "result": {
                                    "status": "unavailable",
                                    "message": f"Assistant earliest available slot is on {next_slot['date']} at {parser.isoparse(next_slot['start']).strftime('%H:%M')}",
                                    "next_slots": next_slots[:3]
                                }
                            }
                        ]
                    }
                )
            else:
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={
                        "results": [
                            {
                                "toolCallId": tool_call_id,
                                "result": {
                                    "status": "unavailable",
                                    "message": f"Assistant is not working at this time and no other available slots found in the next 7 days",
                                }
                            }
                        ]
                    }
                )

    except Exception as e:
        logger.error(f"Error in calendar availability handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": tool_call_id, "result": str(e)}]}
        )

async def handle_calendar_booking(tool_call_id: str, args: dict, message: dict):
    """Handle calendar booking tool calls"""
    try:
        # Required fields
        start_time = args.get('start_time')
        first_name = args.get('first_name', "")
        last_name = args.get('last_name', "")
        phone_number = args.get('phone_number', "")
        email = args.get('email', "")

        if not all([start_time, phone_number]):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Missing required fields: start_time and phone_number"}]}
            )

        # Parse and validate datetime values
        try:
            start_time_dt = parser.isoparse(start_time)
            
            # Set end time to 30 minutes from start time
            end_time_dt = start_time_dt + timedelta(minutes=30)
            
            # Convert back to ISO format for API consistency
            start_time_iso = start_time_dt.isoformat()
            end_time_iso = end_time_dt.isoformat()
        except ValueError:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Invalid datetime format. Please use ISO format (YYYY-MM-DDTHH:MM:SS)"}]}
            )
        
        calendar_id = (
            message.get("assistant", {}).get("metadata", {}).get("calendar_id", "")
            or args.get("calendar_id", "")
        )
        calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, calendar_id, Calendar)
        if not calendar:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Calendar not found"}]}
            )
        
        calendar_service = None
        if calendar.type == CalendarType.GOOGLE.value:
            calendar_service = GoogleCalendarService(
                calendar.metadata["access_token"],
                calendar.metadata["refresh_token"]
            )
        elif calendar.type == CalendarType.OUTLOOK.value:
            calendar_service = OutlookCalendarService(
                calendar.metadata["access_token"],
                calendar.metadata["refresh_token"]
            )
        else:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Invalid calendar type"}]}
            )

        company_id = message.get("assistant", {}).get("metadata", {}).get("company_id", "")
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Company not found"}]}
            )

        timezone = company.timezone

        # Create event
        exclude_fields = {"start_time", "end_time", "calendar_id"}
        additional_context = {k: v for k, v in args.items() if k not in exclude_fields and v is not None}

        summary = args.get('reason', "Appointment Scheduling")
        if first_name and last_name:
            summary = f"{first_name} {last_name} - {summary}"

        event_result = calendar_service.create_event(
            start_time=start_time_iso,
            end_time=end_time_iso,
            calendar_id=calendar.provider_id,
            summary=summary,
            location=args.get('location', "Online"),
            description=args.get("description", "Scheduled appointment."),
            timezone=timezone,
            additional_context=additional_context
        )

        booking_id = generate_booking_id()
        # Store booking in Firestore
        booking = Booking(
            id=booking_id,
            event_id=event_result['id'],
            calendar_id=calendar_id,
            company_id=calendar.company_id,
            assistant_id=message.get("assistant", {}).get("metadata", {}).get("assistant_id"),
            email=email,
            name=f"{first_name} {last_name}".strip(),
            phone_number=phone_number,
            start_time=start_time_dt,
            end_time=end_time_dt,
            summary=summary,
            location=args.get('location', "In-person"),
            description=args.get("description", "Scheduled appointment."),
            created_at=datetime.now(),
            updated_at=datetime.now(),
            status="booked",
            metadata=additional_context
        )
        await add_document(settings.BOOKING_COLLECTION, booking_id, booking.model_dump())

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "results": [
                    {
                        "toolCallId": tool_call_id,
                        "result": {
                            "status": "booked",
                            "booking_id": booking_id,
                            "message": f"Successfully booked appointment. Your booking ID is {booking_id}.",
                        }
                    }
                ]
            }
        )
    except Exception as e:
        logger.error(f"Error in calendar booking handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": "", "result": "Internal server error"}]}
        )

async def handle_calendar_reschedule(tool_call_id: str, args: dict, message: dict):
    """Handle calendar reschedule tool calls"""

    def tool_response(result):
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "results": [
                    {
                        "toolCallId": tool_call_id,
                        "result": result
                    }
                ]
            }
        )

    try:
        booking_id = args.get("booking_id")
        requested_time = args.get("requested_time")

        # 1️⃣ Validate input
        if not booking_id or not requested_time:
            return tool_response("booking_id and requested_datetime are required.")

        # 2️⃣ Fetch company + timezone
        company_id = message.get("assistant", {}).get("metadata", {}).get("company_id", "")
        company = await get_document_by_id(
            settings.COMPANY_COLLECTION,
            company_id,
            Company
        )
        if not company:
            return tool_response("Company not found")

        timezone = company.timezone

        # 3️⃣ Fetch booking
        booking = await get_document_by_id(
            settings.BOOKING_COLLECTION,
            booking_id.upper(),
            Booking
        )
        if not booking:
            return tool_response(f"Booking not found for ID {booking_id}")

        if booking.status == "cancelled":
            return tool_response("Booking already cancelled")

        # 4️⃣ Fetch calendar
        calendar = await get_document_by_id(
            settings.CALENDAR_COLLECTION,
            booking.calendar_id,
            Calendar
        )
        if not calendar:
            return tool_response("Calendar not found")

        # 5️⃣ Init calendar service
        calendar_service = None
        if calendar.type == CalendarType.GOOGLE.value:
            calendar_service = GoogleCalendarService(
                calendar.metadata["access_token"],
                calendar.metadata["refresh_token"]
            )
        elif calendar.type == CalendarType.OUTLOOK.value:
            calendar_service = OutlookCalendarService(
                calendar.metadata["access_token"],
                calendar.metadata["refresh_token"]
            )
        else:
            return tool_response("Unsupported calendar type")

        # 6️⃣ Calculate new time range
        try:
            original_start = booking.start_time
            original_end = booking.end_time
            duration = original_end - original_start

            new_start = parser.isoparse(requested_time)
            new_end = new_start + duration
        except Exception as e:
            return tool_response(f"Invalid datetime format: {str(e)}")

        # 7️⃣ Check availability
        availability = calendar_service.check_availability(
            new_start.isoformat(),
            new_end.isoformat(),
            calendar_ids=[calendar.provider_id],
            timezone=timezone
        )

        is_available = availability.get(calendar.provider_id, {}).get("is_available", False)

        # 8️⃣ If available → reschedule
        if is_available:
            try:
                calendar_service.update_event(
                    event_id=booking.event_id,
                    calendar_id=calendar.provider_id,
                    start_time=new_start.isoformat(),
                    end_time=new_end.isoformat(),
                    summary=booking.summary,
                    location=booking.location,
                    description=(
                        f"\n\nRescheduled from "
                        f"{booking.start_time.strftime('%d %B %I:%M %p')} "
                        f"to {new_start.strftime('%d %B %I:%M %p')}\n\n"
                        f"{booking.description}\n\n"
                        f"Context: {json.dumps(booking.metadata)}"
                    ),
                    timezone=timezone
                )

                # Update booking document
                booking.start_time = new_start
                booking.end_time = new_end
                booking.updated_at = datetime.now()
                booking.status = "rescheduled"

                if not booking.reschedule_history:
                    booking.reschedule_history = []

                booking.reschedule_history.append({
                    "requested_time": requested_time,
                    "new_start": new_start.isoformat(),
                    "new_end": new_end.isoformat(),
                    "status": "rescheduled"
                })

                await update_document(
                    settings.BOOKING_COLLECTION,
                    booking_id.upper(),
                    booking.model_dump()
                )

                return tool_response({
                    "success": True,
                    "booking_id": booking_id,
                    "new_start": new_start.isoformat(),
                    "new_end": new_end.isoformat(),
                    "message": f"Appointment rescheduled to {new_start.strftime('%Y-%m-%d %H:%M')}"
                })

            except Exception as e:
                return tool_response(f"Failed to reschedule: {str(e)}")

        # 9️⃣ If not available → suggest next slots
        assistant_available_slots = None
        if booking.assistant_id:
            assistant = await get_document_by_id(
                settings.ASSISTANT_COLLECTION,
                booking.assistant_id,
                Assistant
            )
            if assistant and assistant.availability:
                assistant_available_slots = {
                    day: getattr(assistant.availability, day)
                    for day in [
                        "monday", "tuesday", "wednesday",
                        "thursday", "friday", "saturday", "sunday"
                    ]
                    if getattr(assistant.availability, day, None)
                }

        next_slots = calendar_service.find_next_available_slots(
            start_time=new_start.isoformat(),
            duration_minutes=30,
            calendar_id=calendar.provider_id,
            timezone=timezone,
            assistant_available_slots=assistant_available_slots,
            max_slots=3
        )

        return tool_response({
            "success": False,
            "message": "Requested time is not available",
            "next_slots": next_slots
        })

    except Exception as e:
        logger.exception("Calendar reschedule tool failed")
        return tool_response(f"Internal server error: {str(e)}")

async def handle_calendar_cancel_appointment(tool_call_id: str, args: dict, message: dict):
    try:
        booking_id = args.get("booking_id")
        if not booking_id:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "booking_id is required"}]}
            )   
        
        booking = await get_document_by_id(settings.BOOKING_COLLECTION, booking_id, Booking)
        if not booking:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Booking not found"}]}
            )
        
        if booking.status == "cancelled":
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Booking already cancelled"}]}
            )
        
        if booking.status == "booked":
            # Get calendar to access credentials
            calendar = await get_document_by_id(settings.CALENDAR_COLLECTION, booking.calendar_id, Calendar)
            if not calendar:
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={"results": [{"toolCallId": tool_call_id, "result": "Calendar not found"}]}
                )
            
            calendar_service = None
            if calendar.type == CalendarType.GOOGLE.value:
                calendar_service = GoogleCalendarService(
                    calendar.metadata["access_token"],
                    calendar.metadata["refresh_token"]
                )
            elif calendar.type == CalendarType.OUTLOOK.value:   
                calendar_service = OutlookCalendarService(
                    calendar.metadata["access_token"],
                    calendar.metadata["refresh_token"]
                )
            else:
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={"results": [{"toolCallId": tool_call_id, "result": "Invalid calendar type"}]}
                )

            # Delete event from Google Calendar
            try:
                calendar_service.delete_event(booking.event_id, calendar.provider_id)
            except Exception as e:
                logger.error(f"Error deleting calendar event: {str(e)}")
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content={"results": [{"toolCallId": tool_call_id, "result": "Failed to delete calendar event"}]}
                )

            # Update booking status
            booking.status = "cancelled"
            booking.updated_at = datetime.now()
            await update_document(settings.BOOKING_COLLECTION, booking_id, booking.model_dump())
            
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Booking and calendar event cancelled successfully"}]}
            )
        else:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Booking not found"}]}
            )
    except Exception as e:
        logger.error(f"Error in calendar cancel handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": tool_call_id, "result": "Internal server error"}]}
        ) 
    
async def handle_calendar_booking_lookup(tool_call_id: str, args: dict, message: dict):
    try:
        phone_number = args.get("phone_number", "").strip()
        if not phone_number:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "Phone number is required with country code"}]}
            )
        
        if not phone_number.startswith("+1"):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId" : tool_call_id, "result": "Phone NUmber with country code +1 is allowed"}]}
            )
        
        filter = [
            {
                "field": "phone_number",
                "operator": "==",
                "value": phone_number
            },
            {
                "field": "status",
                "operator": "!=",
                "value": "cancelled"
            },
            {
                "field": "company_id",
                "operator": "==",
                "value": message.get("assistant", {}).get("metadata", {}).get("company_id")
            },
            {
                "field": "assistant_id",
                "operator": "==",   
                "value": message.get("assistant", {}).get("metadata", {}).get("assistant_id")
            },
            {
                "field": "start_time",
                "operator": ">=",
                "value": datetime.now()
            }
        ]

        timezone = message.get("assistant", {}).get("metadata", {}).get("timezone", "America/Toronto")
        
        bookings = await get_filtered_documents(settings.BOOKING_COLLECTION, filters=filter, model=Booking)
        if len(bookings) == 0:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": tool_call_id, "result": "No bookings found"}]}
            )       
        bookings_list = []
        for booking in bookings:
            bookings_list.append({
                "id": booking.id,
                "start_time": booking.start_time.astimezone(pytz.timezone(timezone)).isoformat(),
                "description": booking.description,
                "phone_number": booking.phone_number,
            })
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"results": [{"toolCallId": tool_call_id, "result": bookings_list}]}
        )
    except Exception as e:
        logger.error(f"Error in get bookings handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": "", "result": "Internal server error"}]}
        )
    
# Save JSON to file
# def save_json_to_file(data, file_name):
#     import json
#     with open(file_name, 'w') as f:
#         json.dump(data, f, indent=4)

@router.post("/calendar/availability")
async def calendar_availability_handler(request: Request):
    try:
        data = await request.json()
        # save_json_to_file(data, f"logs/{datetime.now()}-calendar_availability_request.json")
        message = data.get("message", {})

        if message.get("type") != "tool-calls":
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Invalid request type"}]}
            )

        try:
            tool_call = message['toolCalls'][0]
            tool_call_id = tool_call.get("id", "")
            args = tool_call['function']['arguments']
        except (KeyError, IndexError):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Missing or invalid tool call arguments"}]}
            )

        return await handle_calendar_availability(tool_call_id, args, message)

    except Exception as e:
        logger.error(f"Error in calendar availability handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": "", "result": "Internal server error"}]}
        )

@router.post("/calendar/booking")
async def calendar_booking_handler(request: Request):
    try:
        data = await request.json()
        # save_json_to_file(data, f"logs/{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}-calendar_booking_request.json")
        message = data.get("message", {})

        if message.get("type") != "tool-calls":
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Invalid request type"}]}
            )

        try:
            tool_call = message['toolCalls'][0]
            tool_call_id = tool_call.get("id", "")
            args = tool_call['function']['arguments']
        except (KeyError, IndexError):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Missing or invalid tool call arguments"}]}
            )

        return await handle_calendar_booking(tool_call_id, args, message)

    except Exception as e:
        logger.error(f"Error in calendar booking handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": "", "result": "Internal server error"}]}
        )
    
@router.post("/calendar/reschedule")
async def calendar_reschedule_handler(request: Request):
    try:
        data = await request.json()
        # save_json_to_file(data, f"logs/{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}-calendar_reschedule_request.json")
        message = data.get("message", {})

        if message.get("type") != "tool-calls":
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Invalid request type"}]}
            )

        try:
            tool_call = message['toolCalls'][0]
            tool_call_id = tool_call.get("id", "")
            args = tool_call['function']['arguments']
        except (KeyError, IndexError):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Missing or invalid tool call arguments"}]}
            )

        return await handle_calendar_reschedule(tool_call_id, args, message)
    except Exception as e:
        logger.error(f"Error in calendar reschedule handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"success": False, "message": f"Internal server error: {str(e)}"}
        )
    
@router.post("/calendar/cancel")
async def calendar_cancel_handler(request: Request):
    try:
        data = await request.json()
        # save_json_to_file(data, f"logs/{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}-calendar_cancel_request.json")
        message = data.get("message", {})

        if message.get("type") != "tool-calls":
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Invalid request type"}]}
            )

        try:
            tool_call = message['toolCalls'][0]
            tool_call_id = tool_call.get("id", "")
            args = tool_call['function']['arguments']
        except (KeyError, IndexError):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Missing or invalid tool call arguments"}]}
            )

        return await handle_calendar_cancel_appointment(tool_call_id, args, message)
    except Exception as e:
        logger.error(f"Error in calendar cancel handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"results": [{"toolCallId": "", "result": "Internal server error"}]}
        )
    
@router.post("/notification/{notification_id}")
async def notification_tool_handler(notification_id: str, request: Request, background_tasks: BackgroundTasks):
    try:
        data = await request.json()
        # save_json_to_file(data, f"logs/{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}-notification_request.json")
        message = data.get("message", {})

        if message.get("type") != "tool-calls":
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Invalid request type"}]}
            )

        try:
            tool_call = message['toolCalls'][0]
            tool_call_id = tool_call.get("id", "")
            args = tool_call['function']['arguments']
        except (KeyError, IndexError):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Missing or invalid tool call arguments"}]}
            )

        return await handle_notification_tool(tool_call_id, args, message, background_tasks, notification_id)
    except Exception as e:
        logger.error(f"Error in notification tool handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"success": False, "message": f"Internal server error: {str(e)}"}
        )

@router.post("/calendar/lookup")
async def calendar_booking_lookup_handler(request: Request):
    try:
        data = await request.json()
        # save_json_to_file(data, f"logs/{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}-calendar_booking_lookup_request.json")
        message = data.get("message", {})

        if message.get("type") != "tool-calls":
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Invalid request type"}]}
            )
        
        try:
            tool_call = message['toolCalls'][0]
            tool_call_id = tool_call.get("id", "")
            args = tool_call['function']['arguments']
        except (KeyError, IndexError):
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"results": [{"toolCallId": "", "result": "Missing or invalid tool call arguments"}]}
            )

        return await handle_calendar_booking_lookup(tool_call_id, args, message)
    except Exception as e:
        logger.error(f"Error in calendar booking lookup handler: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"success": False, "message": f"Internal server error: {str(e)}"}
        )