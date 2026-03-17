import uuid
import logging
from datetime import datetime
from typing import Optional
from config.config import settings
from config.default import DEFAULT_FOLDER
from services.firestore_service import add_document, get_document_by_id
from models.folder import Folder
from models.assistant import Assistant
from models.company import Company
from utils.openai_utils import create_default_assistant
from utils.booking_tools import create_booking_tools

logger = logging.getLogger(__name__)


async def setup_company_defaults(company_id: str) -> dict:
    """
    Set up default assistant, folder, and booking tools for an approved company.
    This function creates the same defaults that were previously created during onboarding.
    
    Returns:
        dict: Status of the setup process with created IDs
    """
    try:
        # Get the company information
        company = await get_document_by_id(
            collection=settings.COMPANY_COLLECTION, 
            doc_id=company_id, 
            model=Company
        )
        
        if not company:
            raise ValueError(f"Company {company_id} not found")
        
        # Check if the company has completed onboarding OR is approved by admin
        if company.status_onboarding != "completed" and company.status != "approved":
            raise ValueError(f"Company {company_id} has not completed onboarding and is not approved by admin")
        
        # Create default folder
        folder_id = None
        folder_properties = {}
        if hasattr(company, 'assistant_information') and company.assistant_information:
            raw_information_to_collect = company.assistant_information.information_to_collect
            if raw_information_to_collect is None:
                raw_information_to_collect = []
            
            processed_information = [info.lower().replace(" ", "_") for info in raw_information_to_collect]

            for prop in processed_information:
                if prop in DEFAULT_FOLDER['properties']:
                    folder_properties[prop] = DEFAULT_FOLDER['properties'][prop]
                else:
                    # Generic fallback for custom properties
                    folder_properties[prop] = {
                        "type": "string",
                        "description": f"{prop.replace('_', ' ').title()} of the user"
                    }

            folder_id = str(uuid.uuid4())
            folder = Folder(
                id=folder_id,
                name=DEFAULT_FOLDER['name'],
                company_id=company_id,
                is_default=True,
                properties=folder_properties,
                created_at=datetime.now(),
                updated_at=datetime.now()
            )

            await add_document(
                collection=settings.FOLDER_COLLECTION,
                data=folder.model_dump(),
                doc_id=folder_id
            )

        # Create booking tools with folder properties and VAPI integration
        booking_tool_ids = await create_booking_tools(company_id, folder_properties, company.vapi_private_key)
        logger.info(f"Created {len(booking_tool_ids)} booking tools for company {company_id}: {booking_tool_ids}")
        
        # Create default assistant with booking tools
        assistant = None
        assistant_id = None
        if (hasattr(company, 'assistant_goals') and company.assistant_goals and
            hasattr(company, 'assistant_information') and company.assistant_information and
            company.name):  # Ensure we have the basic company info
            
            # Create a business_info object from the company fields
            from models.company import BusinessInformation

            # Ensure goals, support_languages, and key_questions are lists
            if company.assistant_goals and company.assistant_goals.goals is None:
                company.assistant_goals.goals = []
            if company.assistant_information:
                if company.assistant_information.support_languages is None:
                    company.assistant_information.support_languages = []
                if company.assistant_information.key_questions is None:
                    company.assistant_information.key_questions = []

            business_info = BusinessInformation(
                name=company.name,
                industry=company.industry,
                description=company.description,
                website_url=company.website_url,
                timezone=company.timezone or "Asia/Kolkata",
                business_hours=company.business_hours
            )
            
            assistant = create_default_assistant(
                company_id=company_id,
                business_info=business_info,
                assistant_goals=company.assistant_goals,
                assistant_info=company.assistant_information
            )
            
            # Add booking tools to the assistant
            if not assistant.actions:
                assistant.actions = []
            assistant.actions.extend(booking_tool_ids)
            logger.info(f"Assistant created with {len(assistant.actions)} actions: {assistant.actions}")
            
            assistant_id = assistant.id
            await add_document(
                collection=settings.ASSISTANT_COLLECTION,
                data=assistant.model_dump(),
                doc_id=assistant.id
            )
            logger.info(f"Assistant {assistant_id} saved to database with actions")

        return {
            "success": True,
            "folder_id": folder_id,
            "assistant_id": assistant_id,
            "booking_tool_ids": booking_tool_ids,
            "message": "Company defaults created successfully"
        }
        
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "message": f"Failed to create company defaults: {str(e)}"
        }