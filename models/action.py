from pydantic import BaseModel, Field
from typing import Optional, Dict, List, Literal, Union, Any
from datetime import datetime
from models.notification import NotificationGroup


class CustomMessage(BaseModel):
    contents: List[Dict[str, str]]

class ToolMessageBase(BaseModel):
    contents: Optional[List[Dict[str, str]]] = None
    content: Optional[str] = None
    conditions: Optional[List[Dict[str, Any]]] = None

class ToolMessageStart(ToolMessageBase):
    type: Literal["request-start"] = "request-start"
    blocking: Optional[bool] = None

class ToolMessageComplete(ToolMessageBase):
    type: Literal["request-complete"] = "request-complete"
    role: Optional[Literal["assistant", "system"]] = None
    end_call_after_spoken_enabled: Optional[bool] = None

class ToolMessageFailed(ToolMessageBase):
    type: Literal["request-failed"] = "request-failed"
    end_call_after_spoken_enabled: Optional[bool] = None

class ToolMessageDelayed(ToolMessageBase):
    type: Literal["request-response-delayed"] = "request-response-delayed"
    timing_milliseconds: Optional[float] = None

ToolMessagesItem = Union[
    ToolMessageStart,
    ToolMessageComplete,
    ToolMessageFailed,
    ToolMessageDelayed
]

class JsonSchema(BaseModel):
    type: str
    description: Optional[str] = None

class OpenAiFunctionParameters(BaseModel):
    type: Literal["object"] = "object"
    properties: Dict[str, JsonSchema]
    required: Optional[List[str]] = None

class OpenAiFunction(BaseModel):
    name: str
    description: Optional[str] = None
    parameters: Optional[OpenAiFunctionParameters] = None
    strict: Optional[bool] = None

class Server(BaseModel):
    url: Optional[str] = None
    timeout_seconds: Optional[float] = None
    secret: Optional[str] = None
    headers: Optional[Dict[str, Optional[str]]] = None
    backoff_plan: Optional[Dict[str, Union[str, int]]] = None

class TransferPlan(BaseModel):
    mode: Literal["blind-transfer"] = "blind-transfer"
    message: Optional[Union[str, CustomMessage]] = None

class TransferDestinationBase(BaseModel):
    message: Optional[Union[str, CustomMessage]] = None
    description: Optional[str] = None

class TransferDestinationAssistant(TransferDestinationBase):
    type: Literal["assistant"] = "assistant"
    assistant_name: str
    transfer_mode: Optional[Literal["rolling-history", "swap-system-message-in-history"]] = None

class TransferDestinationNumber(TransferDestinationBase):
    type: Literal["number"] = "number"
    number: str
    extension: Optional[str] = None
    caller_id: Optional[str] = None
    transfer_plan: Optional[TransferPlan] = None

class TransferDestinationSip(TransferDestinationBase):
    type: Literal["sip"] = "sip"
    sip_uri: str
    transfer_plan: Optional[TransferPlan] = None
    sip_headers: Optional[Dict[str, Any]] = None

class TransferDestinationStep(TransferDestinationBase):
    type: Literal["step"] = "step"
    step_name: str

TransferDestination = Union[
    TransferDestinationAssistant,
    TransferDestinationNumber,
    TransferDestinationSip,
    TransferDestinationStep
]

class KnowledgeBase(BaseModel):
    name: Optional[str] = "new_knowledge_base"
    file_ids: List[str]
    provider: Optional[Literal["google"]] = "google"
    model: Optional[Literal["gemini-1.5-flash"]] = "gemini-1.5-flash"
    description: str = ""

class ApiHeaderJsonSchema(BaseModel):
    type: Literal["string"] = "string"
    value: Optional[str] = None

class ApiRequestHeader(BaseModel):
    type: Literal["object"] = "object"
    properties: Dict[str, ApiHeaderJsonSchema]

class ApiRequestBodyJsonSchema(BaseModel):
    type: Literal["string", "number", "boolean", "array", "object"] = "string"
    value: Optional[str] = None
    description: Optional[str] = None
    enum: Optional[List[str]] = None

class ApiRequestBody(BaseModel):
    type: Literal["object"] = "object"
    properties: Dict[str, ApiRequestBodyJsonSchema]
    required: Optional[List[str]] = None

class Action(BaseModel):
    id: Optional[str] = None
    company_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    type: Literal["function", "transferCall", "query", "endCall", "apiRequest", "zoho"]
    name: Optional[str] = None
    async_: Optional[bool] = None
    messages: Optional[List[ToolMessagesItem]] = None
    function: Optional[OpenAiFunction] = None
    server: Optional[Server] = Server(url="")
    folder_id: Optional[str] = None
    
    # For transfer type
    destinations: Optional[List[TransferDestination]] = None
    
    # For query type
    knowledge_bases: Optional[List[KnowledgeBase]] = None
    
    # For function type actions (custom field for our implementation)
    function_type: Optional[Literal["custom", "check_availability", "booking_appointment", "notification", "reschedule_appointment", "cancel_appointment", "booking_lookup"]] = None

    notification: Optional[NotificationGroup] = None
    zoho_account_id: Optional[str] = None

    # For apiRequest type
    url: Optional[str] = None
    method: Optional[Literal["GET", "POST"]] = None
    body: Optional[ApiRequestBody] = None
    headers: Optional[ApiRequestHeader] = None
    timeout_seconds: Optional[int] = None
    class Config:
        extra = "allow"

class ActionList(BaseModel):
    id: str
    company_id: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    type: Literal["function", "transferCall", "query", "endCall", "apiRequest", "zoho"]
    name: Optional[str] = None
    function_type: Optional[Literal["custom", "check_availability", "booking_appointment", "notification", "reschedule_appointment", "cancel_appointment", "booking_lookup"]] = None