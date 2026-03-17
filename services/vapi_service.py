from typing import List, Optional, Dict, Any
from vapi import AsyncVapi
from models.action import Action
from config.config import settings
from models.vapi import VapiAssistant
from models.file import File
from fastapi import UploadFile
from io import BytesIO
import logging
import tempfile
import os
import httpx

logger = logging.getLogger(__name__)

async def create_assistant(assistant: VapiAssistant, vapi_private_key: str):
    client = AsyncVapi(token=vapi_private_key)
    return await client.assistants.create(**assistant.model_dump(exclude_none=True, exclude={"id"}))

async def get_assistants(vapi_private_key: str) -> List[VapiAssistant]:
    client = AsyncVapi(token=vapi_private_key)
    return await client.assistants.list()

async def get_assistant(assistant_id: str, vapi_private_key: str) -> VapiAssistant:
    client = AsyncVapi(token=vapi_private_key)
    return await client.assistants.get(id = assistant_id)

async def delete_assistant(assistant_id: str, vapi_private_key: str):
    client = AsyncVapi(token=vapi_private_key)
    return await client.assistants.delete(id=assistant_id)

async def update_assistant(assistant: VapiAssistant, vapi_private_key: str):
    client = AsyncVapi(token=vapi_private_key)
    return await client.assistants.update(**assistant.model_dump(exclude_none=True))

async def create_phone_number(vapi_private_key: str, phone_number: str, twilio_account_sid: str, twilio_auth_token: str ) :
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.phone_numbers.create(request={
            "provider": "twilio",
            "twilio_account_sid": twilio_account_sid,
            "twilio_auth_token": twilio_auth_token,
            "number": phone_number
        })
    except Exception as e:
        logger.error(f"Error creating phone number: {str(e)}")
        return None

async def vapi_delete_phone_number(vapi_private_key: str, phone_number_id: str):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.phone_numbers.delete(id=phone_number_id)
    except Exception as e:
        logger.error(f"Error deleting phone number: {str(e)}")
        return False
    
async def create_tool(vapi_private_key: str, tool: dict):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.tools.create(request = tool)
    except Exception as e:
        logger.error(f"Error creating tool: {str(e)}")
        return None
    
async def update_tool(vapi_private_key: str, tool_id: str, tool: dict) :
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.tools.update(id=tool_id, request=tool)
    except Exception as e:
        logger.error(f"Error updating tool: {str(e)}")
        return None
    
async def delete_tool(vapi_private_key: str, tool_id: str) :
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.tools.delete(id=tool_id)
    except Exception as e:
        logger.error(f"Error while deleting the tool: {str(e)}")
        return False
    
class VapiFileWrapper:
    def __init__(self, content: bytes, filename: str, content_type: str = None):
        self.content = content
        self.name = filename
        self.content_type = content_type or 'application/octet-stream'
        self.position = 0
    
    def read(self, size=-1):
        if size == -1:
            data = self.content[self.position:]
            self.position = len(self.content)
            return data
        else:
            data = self.content[self.position:self.position + size]
            self.position += len(data)
            return data
    
    def seek(self, offset, whence=0):
        if whence == 0:
            self.position = offset
        elif whence == 1:
            self.position += offset
        elif whence == 2:
            self.position = len(self.content) + offset
        return self.position
    
    def tell(self):
        return self.position
    
    def close(self):
        pass

async def vapi_upload_file(vapi_private_key: str, file: UploadFile):
    try:
        client = AsyncVapi(token=vapi_private_key)
        # Reset file position to beginning in case it was already read
        await file.seek(0)
        
        # Read the file content
        file_content = await file.read()
        
        # Try to access the SDK's HTTP client
        # The SDK might store the client in different attributes
        http_client = None
        for attr in ['_client', 'client', 'session', '_session']:
            if hasattr(client, attr):
                http_client = getattr(client, attr)
                break
        
        if http_client is None:
            # Fallback: create our own httpx client with the same base URL
            http_client = httpx.AsyncClient(
                base_url="https://api.vapi.ai",
                headers={"Authorization": f"Bearer {vapi_private_key}"}
            )
        
        # Create multipart form data
        files = {
            'file': (file.filename, file_content, file.content_type or 'application/octet-stream')
        }
        
        # Make the request
        response = await http_client.post('/file', files=files)
        
        if response.status_code == 201:
            return response.json()
        else:
            logger.error(f"Vapi API error: {response.status_code} - {response.text}")
            return None
                
    except Exception as e:
        logger.error(f"Error uploading file: {str(e)}")
        return None

async def vapi_get_file(vapi_private_key: str, file_id: str):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.files.get(id=file_id)
    except Exception as e:
        logger.error(f"Error getting file: {str(e)}")
        return None
    
async def vapi_update_file(vapi_private_key: str, file_id: str, name: str):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.files.update(id=file_id, name=name)
    except Exception as e:
        logger.error(f"Error updating file: {str(e)}")
        return None

async def vapi_delete_file(vapi_private_key: str, file_id: str):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.files.delete(id=file_id)
    except Exception as e:
        logger.error(f"Error deleting file: {str(e)}")
        return False

async def vapi_create_campaign(vapi_private_key: str, campaign: dict):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.campaigns.campaign_controller_create(**campaign)
    except Exception as e:
        logger.error(f"Error creating campaign: {str(e)}")
        return None
    
async def vapi_get_campaign(vapi_private_key: str, campaign_id: str):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.campaigns.campaign_controller_find_one(id=campaign_id)
    except Exception as e:
        logger.error(f"Error getting campaign: {str(e)}")
        return None
    
async def vapi_update_campaign(vapi_private_key: str, campaign_id: str, campaign: dict):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.campaigns.campaign_controller_update(id=campaign_id, **campaign)
    except Exception as e:
        logger.error(f"Error updating campaign: {str(e)}")
        return None
    
async def vapi_delete_campaign(vapi_private_key: str, campaign_id: str):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.campaigns.campaign_controller_remove(id=campaign_id)
    except Exception as e:
        logger.error(f"Error deleting campaign: {str(e)}")
        return False
    
async def vapi_get_campaigns(vapi_private_key: str):
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.campaigns.campaign_controller_find_all()
    except Exception as e:
        logger.error(f"Error getting campaigns: {str(e)}")
        return None

async def vapi_create_call(vapi_private_key: str, call_request: dict):
    """
    Create a call using VAPI SDK
    
    Args:
        vapi_private_key: VAPI private key
        call_request: Call request data containing assistant, phone_number_id, customer details
    
    Returns:
        Call object or None if failed
    """
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.calls.create(**call_request)
    except Exception as e:
        logger.error(f"Error creating call: {str(e)}")
        return None

async def vapi_get_call(vapi_private_key: str, call_id: str):
    """
    Get call details by ID
    
    Args:
        vapi_private_key: VAPI private key
        call_id: Call ID
    
    Returns:
        Call object or None if failed
    """
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.calls.get(id=call_id)
    except Exception as e:
        logger.error(f"Error getting call: {str(e)}")
        return None

async def vapi_list_calls(vapi_private_key: str, limit: int = 100):
    """
    List calls with pagination
    
    Args:
        vapi_private_key: VAPI private key
        limit: Number of calls to retrieve
    
    Returns:
        List of calls or None if failed
    """
    try:
        client = AsyncVapi(token=vapi_private_key)
        return await client.calls.list(limit=limit)
    except Exception as e:
        logger.error(f"Error listing calls: {str(e)}")
        return None
    