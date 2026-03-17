import logging
import uuid
from datetime import datetime
from fastapi import APIRouter, status, Request, HTTPException, Path, Security
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from models.assistant import Assistant, AssistantType, build_system_prompt
from models.vapi import VapiAssistant
from models.company import (
    Company,
    BusinessInformation,
    BussinessAssistantGoals,
    BussinessAssistant,
)
from models.response import APIResponse
from models.user import User
from fastapi.encoders import jsonable_encoder
from typing import List, Optional
from middleware.auth import jwt_required, verification_required, check_permission
from services.firestore_service import (
    get_documents,
    get_document,
    get_document_by_id,
    add_document,
    update_document,
    delete_document,
)
from middleware.user_auth import get_current_user
from services.vapi_service import create_assistant, update_assistant, delete_assistant
from config.config import settings
from config.default import DEFAULT_FOLDER
from utils.booking_tools import create_booking_tools
from services.firestore_service import get_filtered_documents
from models.folder import Folder
from utils.openai_utils import create_default_assistant

logger = logging.getLogger(__name__)

router = APIRouter()


class AgentOnboardingRequest(BaseModel):
    """
    Request payload for agent-specific onboarding flow.
    Mirrors the company onboarding structure but is scoped to a single assistant.
    """

    name: str
    description: str
    business_information: Optional[BusinessInformation] = None
    assistant_goals: Optional[BussinessAssistantGoals] = None
    assistant_information: Optional[BussinessAssistant] = None
    complete_onboarding: bool = False


@router.post("/onboarding/complete", status_code=status.HTTP_200_OK)
@verification_required
async def assistant_onboarding_complete(
    data: AgentOnboardingRequest,
    request: Request,
    user: User = Security(get_current_user),
):
    """
    Complete the agent-specific onboarding flow and create a new assistant.

    This endpoint:
    - Does NOT modify company.status_onboarding (company-level onboarding).
    - When complete_onboarding is False, acts as a no-op step-save and returns 200.
    - When complete_onboarding is True, creates a new assistant using the onboarding data,
      creates booking tools, persists the assistant in Firestore, and mirrors it to VAPI.
    """
    try:
        company = await get_document_by_id(
            collection=settings.COMPANY_COLLECTION,
            doc_id=request.state.company_id,
            model=Company,
        )
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(
                    APIResponse(success=False, message="Company not found")
                ),
            )

        # For intermediate onboarding steps, just acknowledge success without side effects
        if not data.complete_onboarding:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(
                    APIResponse(
                        success=True,
                        message="Assistant onboarding step acknowledged",
                    )
                ),
            )

        # Final step: actually create the assistant
        if not data.assistant_goals or not data.assistant_goals.goals:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(
                    APIResponse(
                        success=False,
                        message="Assistant goals are required to complete onboarding",
                    )
                ),
            )

        # Prefer explicit business information from the request; otherwise, fall back to company data
        if data.business_information:
            business_info = data.business_information
        else:
            business_info = BusinessInformation(
                name=data.name or company.name,
                industry=company.industry,
                description=data.description or company.description,
                website_url=company.website_url,
                timezone=company.timezone,
                business_hours=company.business_hours,
            )

        # Assistant configuration: use provided configuration or a minimal default
        assistant_info = data.assistant_information or BussinessAssistant(
            first_message=f"Hi, this is the AI assistant for {business_info.name}. How can I help you today?",
            communication_style=None,
            support_languages=["English"],
            information_to_collect=[],
            key_questions=[],
            faqs=[],
            keywords=[],
            knowledge_base=None,
        )

        # Build the base Assistant model and system prompt using existing utilities
        assistant = create_default_assistant(
            company_id=company.id,
            business_info=business_info,
            assistant_goals=data.assistant_goals,
            assistant_info=assistant_info,
        )

        # Override name/description with the explicit agent-level values
        assistant.name = data.name
        assistant.description = data.description

        # Ensure company/id metadata is correct for this assistant
        assistant.company_id = request.state.company_id
        assistant.created_by = user.id
        assistant.created_at = datetime.now()
        assistant.updated_at = datetime.now()

        # Get folder properties for this company to use in booking tools,
        # mirroring the logic from the standard assistant creation route.
        folder_properties = {}
        try:
            folders = await get_filtered_documents(
                collection=settings.FOLDER_COLLECTION,
                filters=[
                    {
                        "field": "company_id",
                        "operator": "==",
                        "value": assistant.company_id,
                    },
                    {"field": "is_default", "operator": "==", "value": True},
                ],
                model=Folder,
            )
            if folders and len(folders) > 0:
                folder_properties = folders[0].properties or {}
        except Exception as e:
            logger.warning(
                f"Could not fetch folder properties for company {assistant.company_id}: {str(e)}"
            )
            # Fall back to default folder properties
            folder_properties = DEFAULT_FOLDER.get("properties", {})

        # Create booking tools and attach them to the assistant actions list
        booking_tool_ids = await create_booking_tools(
            assistant.company_id, folder_properties, company.vapi_private_key
        )
        if not assistant.actions:
            assistant.actions = []
        assistant.actions.extend(booking_tool_ids)

        logger.info(
            f"Onboarding assistant {assistant.id} created with {len(assistant.actions)} actions: {assistant.actions}"
        )

        # Persist the assistant in Firestore
        data_to_store = assistant.model_dump()
        success = await add_document(
            settings.ASSISTANT_COLLECTION, assistant.id, data_to_store
        )
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(
                    APIResponse(
                        success=False,
                        message="Failed to store assistant in database",
                    )
                ),
            )

        # Mirror to VAPI so that the voice assistant is ready to use.
        try:
            vapi_assistant = await assistant.get_vapi_assistant()
            await create_assistant(vapi_assistant, company.vapi_private_key)
        except Exception as e:
            logger.error(f"Error creating VAPI assistant for {assistant.id}: {str(e)}")

        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(
                APIResponse(
                    success=True,
                    data={"assistant": {"id": assistant.id}},
                )
            ),
        )
    except Exception as e:
        logger.error(f"Error completing assistant onboarding: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(
                APIResponse(success=False, message="Failed completing assistant onboarding")
            ),
        )


@router.post("/", status_code=status.HTTP_201_CREATED)
@verification_required
async def create_assistant_route(
    assistant: Assistant, 
    request: Request, 
    user: User = Security(get_current_user)
):
    try:
        assistant.company_id = request.state.company_id
        assistant.created_by = user.id
        assistant.id = str(uuid.uuid4())

        # Guarantee BASE_ASSISTANT_RULES are always part of the stored system prompt.
        assistant.system_prompt = build_system_prompt(assistant.system_prompt)

        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=assistant.company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )

        assistant.created_at = datetime.now()
        assistant.updated_at = datetime.now()

        # Get folder properties for this company to use in booking tools
        folder_properties = {}
        try:
            folders = await get_filtered_documents(
                collection=settings.FOLDER_COLLECTION,
                filters=[
                    {"field": "company_id", "operator": "==", "value": assistant.company_id},
                    {"field": "is_default", "operator": "==", "value": True}
                ],
                model=Folder
            )
            if folders and len(folders) > 0:
                folder_properties = folders[0].properties or {}
        except Exception as e:
            logger.warning(f"Could not fetch folder properties for company {assistant.company_id}: {str(e)}")
            # Fall back to default folder properties
            folder_properties = DEFAULT_FOLDER.get('properties', {})

        # Create booking tools using the helper function with folder properties
        booking_tool_ids = await create_booking_tools(assistant.company_id, folder_properties, company.vapi_private_key)
        
        # Add booking tools to assistant actions
        if not assistant.actions:
            assistant.actions = []
        assistant.actions.extend(booking_tool_ids)
        
        logger.info(f"Assistant {assistant.id} created with {len(assistant.actions)} actions: {assistant.actions}")

        data = assistant.model_dump()
        success = await add_document(settings.ASSISTANT_COLLECTION, assistant.id, data)

        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to store assistant in database"))
            )

        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data={"assistant" : assistant}))
        )
    except Exception as e:
        logger.error(f"Error creating assistant: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed creating assistant"))
        )

@router.post("/{assistant_id}/clone", status_code=status.HTTP_201_CREATED)
async def clone_assistant_route(
    request: Request,
    assistant_id: str = Path(...),
    user: User = Security(get_current_user)
):
    try:

        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=request.state.company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        # Get the source assistant
        source_assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        if not source_assistant:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Source assistant not found"))
            )
            
        if source_assistant.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this assistant"))
            )

        # Create new assistant with cloned data
        new_assistant = Assistant(**source_assistant.model_dump())
        new_assistant.id = str(uuid.uuid4())
        new_assistant.name = f"{source_assistant.name} (Copy)"
        new_assistant.created_at = datetime.now()
        new_assistant.created_by = user.id
        new_assistant.updated_at = datetime.now()
        new_assistant.updated_by = user.id

        # Store the cloned assistant
        data = new_assistant.model_dump()
        success = await add_document(settings.ASSISTANT_COLLECTION, new_assistant.id, data)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to store cloned assistant in database"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data={"assistant": new_assistant}))
        )
    except Exception as e:
        logger.error(f"Error cloning assistant: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed cloning assistant"))
        )

@router.get("/list", response_model=List[Assistant])
async def get_assistants_handler(
    request: Request,
    user: User = Security(get_current_user),
    page: int = 1,
    page_size: int = 10,
    sort_field: str = "created_at",
    sort_by: str = "DESC",
    type: Optional[AssistantType] = None
):
    try:
        # Get assistants for the company
        filter_dict = {"company_id": request.state.company_id}
        if type:
            filter_dict["type"] = type
        assistants = await get_documents(
            collection=settings.ASSISTANT_COLLECTION,
            filter=filter_dict,
            model=Assistant,
            limit=page_size,
            sort_field=sort_field,
            sort_by=sort_by,
            offset=(page - 1) * page_size
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"assistants" : assistants}))
        )
    except Exception as e:
        logger.error(f"Error retrieving assistants: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistant"))
        )

@router.get("/{assistant_id}", response_model=Assistant)
async def get_assistant_handler(
    request: Request,
    assistant_id: str = Path(...),
    user: User = Security(get_current_user),
):
    try:
        assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        if not assistant:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
            )
            
        if assistant.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this assistant"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"assistant" : assistant}))
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrieving assistant: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistant"))
        )

@router.put("/{assistant_id}", response_model=Assistant)
async def update_assistant_handler(
    request: Request,
    assistant_data: Assistant,
    assistant_id: str = Path(...),
    user: User = Security(get_current_user),
):
    try:
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=request.state.company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )

        # Check if assistant exists and belongs to company
        existing_assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        
        if not existing_assistant:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
            )
            
        if existing_assistant.company_id!= request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this assistant"))
            )
        
        # Ensure company remains the same and ID stays consistent
        assistant_data.company_id = request.state.company_id
        assistant_data.id = assistant_id
        assistant_data.updated_by = user.id
        assistant_data.updated_at = datetime.now()

        # Guarantee BASE_ASSISTANT_RULES are always part of the stored system prompt.
        assistant_data.system_prompt = build_system_prompt(assistant_data.system_prompt)

        # Update in Firestore
        data = assistant_data.model_dump()
        success = await update_document(settings.ASSISTANT_COLLECTION, assistant_id, data)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update assistant in database"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Assistant updated successfully."))
        )
    except Exception as e:
        logger.error(f"Error updating assistant: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed updating assistant"))
        )

@router.delete("/{assistant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assistant_handler(
    request: Request,
    assistant_id: str = Path(...),
    user: User = Security(get_current_user),
):
    try:
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=request.state.company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        # Check if assistant exists and belongs to company
        existing_assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        
        if not existing_assistant:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
            )
            
        if existing_assistant.company_id != request.state.company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to delete this assistant"
            )

        # Delete from Firestore
        success = await delete_document(settings.ASSISTANT_COLLECTION, assistant_id)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to delete assistant"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=False, message="Successfully removed asssitant."))
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting assistant: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete assistant: {str(e)}"
        )
    
@router.get("/webCall/{assistant_id}", status_code=status.HTTP_200_OK)
async def get_web_assistant_handler(
    request: Request,
    assistant_id: str = Path(...),
    user: User = Security(get_current_user),
):
    try:
        assistant = await get_document_by_id(settings.ASSISTANT_COLLECTION, assistant_id, Assistant)
        if not assistant:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Assistant not found"))
            )
        
        if assistant.company_id != request.state.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this assistant"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"assistant" : await assistant.get_assistant(caller_number="")}))
        )
        
    except Exception as e:
        logger.error(f"Error retrieving assistant: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting assistant"))
        )