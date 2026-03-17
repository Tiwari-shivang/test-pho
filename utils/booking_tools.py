import uuid
import logging
from datetime import datetime
from config.config import settings
from config.default import DEFAULT_FOLDER
from services.firestore_service import add_document
from services.vapi_service import create_tool

logger = logging.getLogger(__name__)


async def create_booking_tools(company_id: str, folder_properties: dict = None, vapi_private_key: str = None) -> list:
    """
    Create default booking tools (actions) for a company and return their IDs.
    This function creates the same booking tools that are added in assistant.py
    
    Args:
        company_id: The company ID
        folder_properties: Properties from the default folder to use as dynamic fields
        vapi_private_key: VAPI private key to create tools in VAPI as well as local DB
    """
    deployed_url = settings.DEPLOYED_URL
    
    # Use folder properties if provided, otherwise fall back to default
    if not folder_properties:
        folder_properties = DEFAULT_FOLDER.get('properties', {})
    
    logger.info(f"Creating booking tools for company {company_id} with {len(folder_properties)} folder properties")
    
    # Build dynamic properties for booking appointment
    booking_properties = {
        "calendar_id": {"type": "string", "description": "Unique identifier for the calendar where the appointment will be scheduled."},
        "start_time": {"type": "string", "description": "Start time in ISO 8601 format including the assistant's local time zone. Do NOT use UTC unless that's the assistant's zone.\n\nExamples:\n- For IST (India Standard Time): 2025-05-26T14:30:00+05:30\n- For Toronto (Eastern Time): 2025-05-26T09:00:00-04:00"},
        "end_time": {"type": "string", "description": "End time in ISO 8601 format including the assistant's local time zone. Do NOT use UTC unless that's the assistant's zone.\n\nExamples:\n- For IST: 2025-05-26T15:00:00+05:30\n- For Toronto: 2025-05-26T09:30:00-04:00"}
    }
    
    # Add folder properties as dynamic fields
    for prop_name, prop_config in folder_properties.items():
        if prop_name not in booking_properties:  # Don't override the required fields
            # Handle both dict and Pydantic model cases
            if hasattr(prop_config, 'model_dump'):
                # It's a Pydantic model, convert to dict
                config_dict = prop_config.model_dump()
            elif isinstance(prop_config, dict):
                # It's already a dict
                config_dict = prop_config
            else:
                # Fallback for other types
                config_dict = {"type": "string", "description": f"User's {prop_name.replace('_', ' ')}"}
            
            booking_properties[prop_name] = {
                "type": config_dict.get("type", "string"),
                "description": config_dict.get("description", f"User's {prop_name.replace('_', ' ')}")
            }
    
    logger.info(f"Booking appointment will have {len(booking_properties)} properties: {list(booking_properties.keys())}")
    
    # Determine required fields - always include the core booking fields
    required_fields = ["calendar_id", "start_time", "end_time"]
    
    # Add email as required if it exists in folder properties (most common requirement)
    if "email" in folder_properties:
        required_fields.append("email")
    
    # Add phone_number as required if it exists in folder properties
    if "phone_number" in folder_properties:
        required_fields.append("phone_number")
        
    logger.info(f"Required fields for booking: {required_fields}")
    
    booking_tools_data = [
        {
            "type": "function",
            "name": "calendar_check_availability",
            "function_type": "check_availability",
            "messages": [
                {"type": "request-start", "content": "Checking calendar availability", "blocking": True},
                {"type": "request-failed", "content": "Sorry, could not check availability.", "end_call_after_spoken_enabled": True}
            ],
            "function": {
                "name": "calendar_check_availability",
                "description": "Check calendar availability for a given time window.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "calendar_id": {"type": "string", "description": "Unique identifier for the calendar where the appointment will be scheduled."},
                        "start_time": {"type": "string", "description": "Start time in ISO 8601 format including the assistant's local time zone. Do NOT use UTC unless that's the assistant's zone.\n\nExamples:\n- For IST (India Standard Time): 2025-05-26T14:30:00+05:30\n- For Toronto (Eastern Time): 2025-05-26T09:00:00-04:00"},
                        "end_time": {"type": "string", "description": "End time in ISO 8601 format including the assistant's local time zone. Do NOT use UTC unless that's the assistant's zone.\n\nExamples:\n- For IST: 2025-05-26T15:00:00+05:30\n- For Toronto: 2025-05-26T09:30:00-04:00"}
                    },
                    "required": ["calendar_id", "start_time", "end_time"]
                },
                "strict": False
            },
            "server": {"url": f"{deployed_url}/actionCall/calendar/availability"}
        },
        {
            "type": "function",
            "name": "calendar_book_appointment",
            "function_type": "booking_appointment",
            "messages": [
                {"type": "request-start", "content": "Alright, I'm booking your appointment", "blocking": True},
                {"type": "request-failed", "content": "Sorry, we couldn't find book your appointment ", "end_call_after_spoken_enabled": True}
            ],
            "function": {
                "name": "calendar_book_appointment",
                "description": "Use this function to book an appointment. Requires user details and time.",
                "parameters": {
                    "type": "object",
                    "properties": booking_properties,
                    "required": required_fields
                },
                "strict": False
            },
            "server": {"url": f"{deployed_url}/actionCall/calendar/booking"}
        },
        {
            "type": "function",
            "name": "calendar_cancel_appointment",
            "function_type": "cancel_appointment",
            "messages": [
                {"type": "request-start", "content": "Cancelling your appointment", "blocking": True},
                {"type": "request-failed", "content": "Sorry, could not cancel your appointment.", "end_call_after_spoken_enabled": True}
            ],
            "function": {
                "name": "calendar_cancel_appointment",
                "description": "Use this function to cancel an existing appointment. Requires booking ID.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "booking_id": {"type": "string", "description": "The unique identifier of the booking to be cancelled."}
                    },
                    "required": ["booking_id"]
                },
                "strict": False
            },
            "server": {"url": f"{deployed_url}/actionCall/calendar/cancel"}
        },
        {
            "type": "function",
            "name": "calendar_reschedule_appointment",
            "function_type": "reschedule_appointment",
            "messages": [
                {"type": "request-start", "content": "Rescheduling your appointment", "blocking": True},
                {"type": "request-failed", "content": "Sorry, could not reschedule your appointment.", "end_call_after_spoken_enabled": True}
            ],
            "function": {
                "name": "calendar_reschedule_appointment",
                "description": "Use this function to reschedule an existing appointment. Requires booking ID and new time.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "booking_id": {"type": "string", "description": "The unique identifier of the booking to be rescheduled."},
                        "requested_time": {"type": "string", "description": "The new requested start time in ISO 8601 format including the assistant's local time zone."}
                    },
                    "required": ["booking_id", "requested_time"]
                },
                "strict": False
            },
            "server": {"url": f"{deployed_url}/actionCall/calendar/reschedule"}
        },
        {
            "type": "function",
            "name": "calendar_booking_lookup",
            "function_type": "booking_lookup",
            "messages": [
                {"type": "request-start", "content": "Alreight i am getting your booking appointment", "blocking": True},
                {"type": "request-failed", "content": "Sorry, I couldn't find your booking appointment. Please check your phone number and try again.", "end_call_after_spoken_enabled": True}
            ],
            "function": {
                "name": "calendar_booking_appointment",
                "description": "use this funtion for getting phone number from user and then get all the booking in a calendar system",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "phone_number": {"type": "string", "description": "Ask user during the call with which number he has done the booking"}
                    },
                    "required": ["phone_number"]
                },
                "strict": False
            },
            "server": {"url": f"{deployed_url}/actionCall/calendar/lookup"}
        }
    ]

    # Create each tool as a separate action in the DB and VAPI, then collect their IDs
    action_ids = []
    for tool_data in booking_tools_data:
        action_id = str(uuid.uuid4())
        tool_data['id'] = action_id
        tool_data['company_id'] = company_id
        tool_data['created_at'] = datetime.now()
        tool_data['updated_at'] = datetime.now()
        
        try:
            # Create tool in VAPI first if vapi_private_key is provided
            vapi_tool_id = None
            if vapi_private_key:
                # Prepare tool data for VAPI (exclude our internal fields)
                vapi_tool_data = {k: v for k, v in tool_data.items() 
                                 if k not in ['id', 'company_id', 'created_at', 'updated_at', 'function_type', 'name']}
                
                vapi_tool_response = await create_tool(vapi_private_key, vapi_tool_data)
                if vapi_tool_response:
                    vapi_tool_id = vapi_tool_response.id
                    # Use VAPI tool ID as our action ID
                    action_id = vapi_tool_id
                    tool_data['id'] = action_id
                    logger.info(f"Created VAPI tool {tool_data['function']['name']} with ID {action_id}")
                else:
                    logger.error(f"Failed to create VAPI tool for {tool_data['function']['name']}")
                    continue
            
            # Create action in our database
            await add_document(settings.ACTION_COLLECTION, action_id, tool_data)
            action_ids.append(action_id)
            logger.info(f"Created booking tool {tool_data['function']['name']} with ID {action_id}")
            
        except Exception as e:
            logger.error(f"Failed to create booking tool {tool_data['function']['name']}: {str(e)}")
            
    logger.info(f"Successfully created {len(action_ids)} booking tools for company {company_id}")
    return action_ids