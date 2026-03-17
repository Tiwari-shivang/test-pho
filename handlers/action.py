from fastapi import APIRouter, Request, status, Path, HTTPException
from fastapi.responses import JSONResponse
from typing import List
import uuid
import logging
from datetime import datetime, timezone
from models.action import Action, ActionList, OpenAiFunction, OpenAiFunctionParameters
from models.user import User
from models.response import APIResponse
from models.company import Company
from models.assistant import Assistant
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    add_document,
    update_document,
    delete_document,
    get_filtered_documents
)
from config.config import settings
from fastapi.encoders import jsonable_encoder
from middleware.auth import jwt_required, verification_required, check_permission
from services.vapi_service import create_tool, update_tool, delete_tool

router = APIRouter()
logger = logging.getLogger(__name__)

# Canonical description for query (knowledge base) tools so the LLM uses the KB and does not guess.
QUERY_TOOL_DESCRIPTION = (
    "Use this tool only when the caller explicitly asks a question about business information, "
    "services, FAQs, or policies that can be answered from the knowledge base. "
    "Do NOT use this tool for booking, scheduling, availability checks, or any calendar-related actions. "
    "For those, use the calendar tools directly."
)
@router.post("/", status_code=status.HTTP_201_CREATED)
@jwt_required
@verification_required
@check_permission("manage_actions")
async def create_action_handler(action: Action, request: Request):
    try:
        action.id = str(uuid.uuid4())
        action.created_at = datetime.now(timezone.utc)
        action.updated_at = datetime.now(timezone.utc)
        action.company_id = request.company_id

        # Validate action type and function type
        if action.type == "function":
            if not action.function_type:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Function type is required for function actions"))
                )
        elif action.type == "transferCall":
            if not action.destinations:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Destinations are required for transfer actions"))
                )
            action.server = None
            action.function.name = "transfer_call_tool"

        elif action.type == "endCall":
            action.server = None
            action.function.name = "end_call_tool"

        elif action.type == "query":
            if not action.knowledge_bases:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Knowledge bases are required for query actions"))
                )
            action.server = None
            if action.function is None:
                action.function = OpenAiFunction(name="query_tool")
            else:
                action.function.name = (action.name or "query_tool").strip() or "query_tool"
            desc = (action.function.description and str(action.function.description).strip()) or ""
            if not desc or "do not guess" not in desc.lower():
                action.function.description = QUERY_TOOL_DESCRIPTION
        elif action.type == "zoho":
            if not action.zoho_account_id:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Zoho account ID is required for zoho actions"))
                )
            action.server = None
        
        notification_id = None
        if action.function_type == "notification":
            if len(action.notification.notification_groups) == 0:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Notification groups are required"))
                )
            else:
                notification_id = str(uuid.uuid4())
                action.notification.id = notification_id
                notification_success = await add_document(settings.NOTIFICATION_GROUP_COLLECTION, notification_id, action.notification.model_dump(exclude_none=True))
                if not notification_success:
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=jsonable_encoder(APIResponse(success=False, message="Failed to create notification group"))
                    )

        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Set up function and server based on function type
        if action.type == "function":
            if action.function_type == "check_availability":
                action.function.name = "calendar_check_availability"
                action.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/availability"
            elif action.function_type == "booking_appointment":
                action.function.name = "calendar_booking_appointment"
                action.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/booking"
            elif action.function_type == "notification":
                action.function.name = "notification_tool"
                action.server.url = f"{settings.DEPLOYED_URL}/actionCall/notification/{notification_id}"
            elif action.function_type == "reschedule_appointment":
                action.function.name = "calendar_reschedule_appointment"
                action.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/reschedule"
            elif action.function_type == "cancel_appointment":
                action.function.name = "calendar_cancel_appointment"
                action.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/cancel"
            elif action.function_type == "booking_lookup":
                action.function.name = "calendar_booking_lookup"
                action.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/lookup"
            elif action.function_type == "custom":
                action.function.name = action.name
                action.server.url = action.server.url

        # Create tool in VAPI
        tool_success = None
        if action.type != "zoho":
            if action.type != "apiRequest":
                tool_success = await create_tool(company.vapi_private_key, action.model_dump(exclude_none=True, exclude={'id', 'company_id', 'created_at', 'updated_at', 'function_type', 'name', 'notification', 'folder_id'}))
            else:
                tool_success = await create_tool(company.vapi_private_key, action.model_dump(exclude_none=True, exclude={'id', 'company_id', 'created_at', 'updated_at', 'function_type', 'notification', 'folder_id'}))
            if not tool_success:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to create action"))
                )
            action.id = tool_success.id

        data = action.model_dump(by_alias=True)
        success = await add_document(settings.ACTION_COLLECTION, action.id, data)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to create action"))
            )

        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data={"action": action}))
        )

    except Exception as e:
        logger.error(f"Error creating action: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message=f"Failed creating action: {str(e)}"))
        )

@router.get("/list", response_model=List[Action])
@jwt_required
@check_permission("manage_actions")
async def list_actions(
    request: Request,
    page: int = 1,
    page_size: int = 10,
    sort_field: str = "created_at",
    sort_by: str = "DESC"
):
    try:
        filter_dict = {"company_id": request.company_id}
        actions = await get_documents(
            collection=settings.ACTION_COLLECTION,
            filter=filter_dict,
            model=Action,
            limit=page_size,
            offset=(page - 1) * page_size,
            sort_field=sort_field,
            sort_by=sort_by,
        )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"actions": actions}))
        )
    except Exception as e:
        logger.error(f"Error listing actions: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed listing actions"))
        )

@router.get("/{action_id}", response_model=Action)
@jwt_required
@check_permission("manage_actions")
async def get_action_handler(
    request: Request,
    action_id: str = Path(...)
):
    try:
        action = await get_document_by_id(settings.ACTION_COLLECTION, action_id, Action)
        if not action:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Action not found"))
            )
        
        if action.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this action"))
            )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"action": action}))
        )
    except Exception as e:
        logger.error(f"Error getting action: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed retrieving action"))
        )

@router.put("/{action_id}", response_model=Action)
@jwt_required
@check_permission("manage_actions")
async def update_action_handler(
    request: Request,
    action_data: Action,
    action_id: str = Path(...)
):
    try:
        existing_action = await get_document_by_id(settings.ACTION_COLLECTION, action_id, Action)

        if not existing_action:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Action not found"))
            )

        if existing_action.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to update this action"))
            )
        
        company = await get_document_by_id(
            collection=settings.COMPANY_COLLECTION,
            doc_id=request.company_id,
            model=Company
        )
        if not company:
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=jsonable_encoder(APIResponse(success=True, message="Company not found."))
            )

        action_data.id = action_id
        action_data.company_id = request.company_id
        action_data.updated_at = datetime.now(timezone.utc)


        notification_id = None
        if action_data.function_type == "notification":
            action_data.type = "function"
            if action_data.notification.id is not None:
                notification_id = existing_action.notification.id
                notification_success = await update_document(settings.NOTIFICATION_GROUP_COLLECTION, notification_id, action_data.notification.model_dump(exclude_none=True, exclude={'id'}))
                if not notification_success:
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=jsonable_encoder(APIResponse(success=False, message="Failed to update notification group"))
                    )
            else:
                notification_id = str(uuid.uuid4())
                notification_success = await add_document(settings.NOTIFICATION_GROUP_COLLECTION, notification_id, action_data.notification.model_dump(exclude_none=True))
                if not notification_success:
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=jsonable_encoder(APIResponse(success=False, message="Failed to create notification group"))
                    )

        # Update function and server based on function type
        if existing_action.type == "function":
            action_data.type = "function"
            if existing_action.function_type == "check_availability":
                action_data.function.name = "calendar_check_availability"
                action_data.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/availability"
            elif existing_action.function_type == "booking_appointment":
                action_data.function.name = "calendar_booking_appointment"
                action_data.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/booking"
            elif existing_action.function_type == "notification":
                action_data.function.name = "notification_tool"
                action_data.server.url = f"{settings.DEPLOYED_URL}/actionCall/notification/{notification_id}"
            elif existing_action.function_type == "reschedule_appointment":
                action_data.function.name = "calendar_reschedule_appointment"
                action_data.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/reschedule"
            elif existing_action.function_type == "cancel_appointment":
                action_data.function.name = "calendar_cancel_appointment"
                action_data.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/cancel"
            elif existing_action.function_type == "booking_lookup":
                action_data.function.name = "calendar_booking_lookup"
                action_data.server.url = f"{settings.DEPLOYED_URL}/actionCall/calendar/lookup"
            # For custom type, use the provided function name and server URL
        elif existing_action.type == "query":
            action_data.type = "query"
            action_data.server = None
            if action_data.function is None:
                action_data.function = OpenAiFunction(name="query_tool")
            else:
                action_data.function.name = (existing_action.name or "query_tool").strip() or "query_tool"
            desc = (action_data.function.description and str(action_data.function.description).strip()) or ""
            if not desc or "do not guess" not in desc.lower():
                action_data.function.description = QUERY_TOOL_DESCRIPTION

        elif existing_action.type == "transferCall":
            action_data.type = "transferCall"
            action_data.server = None
            action_data.function.name = "transfer_call_tool"

        elif existing_action.type == "endCall":
            action_data.type = "endCall"
            action_data.server = None
            action_data.function.name = "end_call_tool"

        elif existing_action.type == "apiRequest":
            action_data.type = "apiRequest"
            action_data.server = None
            action_data.function.name = "api_request_tool"


        if existing_action.type != "zoho":
            if existing_action.type != "apiRequest":
                vapi_tool_success = await update_tool(company.vapi_private_key, action_id, action_data.model_dump(exclude_none=True, exclude={'id', 'company_id', 'created_at', 'updated_at', 'function_type', 'name', 'notification', 'folder_id'}))
                if vapi_tool_success is None:
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=jsonable_encoder(APIResponse(success=False, message="Failed to update the action"))
                    )
            else:
                vapi_tool_success = await update_tool(company.vapi_private_key, action_id, action_data.model_dump(exclude_none=True, exclude={'id', 'company_id', 'created_at', 'updated_at', 'function_type', 'notification', 'folder_id'}))
                if vapi_tool_success is None:
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=jsonable_encoder(APIResponse(success=False, message="Failed to update the action"))
                    )

        data = action_data.model_dump(exclude={"id"})
        success = await update_document(settings.ACTION_COLLECTION, action_id, data)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update action"))
            )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Action updated successfully"))
        )
    except Exception as e:
        logger.error(f"Error updating action: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed updating action"))
        )

@router.delete("/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
@jwt_required
@check_permission("manage_actions")
async def delete_action_handler(
    request: Request,
    action_id: str = Path(...)
):
    try:
        existing_action = await get_document_by_id(settings.ACTION_COLLECTION, action_id, Action)

        if not existing_action:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Action not found"))
            )

        if existing_action.company_id != request.company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to delete this action"
            )
        
        company = await get_document_by_id(
            collection=settings.COMPANY_COLLECTION,
            doc_id=request.company_id,
            model=Company
        )
        if not company:
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=jsonable_encoder(APIResponse(success=True, message="Company not found."))
            )
        
        if existing_action.type != "zoho":
            vapi_tool_success = await delete_tool(company.vapi_private_key, action_id)
            if vapi_tool_success is None:
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to delete the actioon"))
                )
            
        assistants = await get_filtered_documents(
            collection=settings.ASSISTANT_COLLECTION,
            filters=[
                {
                    "field": "actions",
                    "operator": "array-contains",
                    "value": action_id
                }
            ],
            model=Assistant
        )

        for assistant in assistants:
            assistant_actions = assistant.actions
            assistant_actions.remove(action_id)
            update_assistant_success = await update_document(settings.ASSISTANT_COLLECTION, assistant.id, {"actions": assistant_actions})
            if not update_assistant_success:
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to update assistant. Please remove the action from the assistant and try again."))
                )

        success = await delete_document(settings.ACTION_COLLECTION, action_id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to delete action"))
            )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Action deleted successfully"))
        )
    except Exception as e:
        logger.error(f"Error deleting action: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete action: {str(e)}"
        )
    
@router.get("/assistants/{action_id}", status_code=status.HTTP_200_OK)
@jwt_required
async def get_assistants_handler(
    request: Request,
    action_id: str = Path(...)
):
    try:
        assistants = await get_filtered_documents(
            collection=settings.ASSISTANT_COLLECTION,
            filters=[
                {
                    "field": "actions",
                    "operator": "array-contains",
                    "value": action_id
                }
            ],
            model=Assistant
        )

        assistants_list = []
        for assistant in assistants:
            assistant_data = assistant.model_dump(include={"id", "name", "description", "created_at", "updated_at"})
            assistants_list.append(assistant_data)

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"assistants": assistants_list}))
        )
    except Exception as e:
        logger.error(f"Error getting assistants: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get assistants: {str(e)}"
        )


