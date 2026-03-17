from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime
from config.config import settings


class VapiMessageDetail(BaseModel):
    role: Optional[str] = None
    message: Optional[str] = None
    time: Optional[float] = None
    content: Optional[str] = None
    end_time: Optional[float] = None
    seconds_from_start: Optional[float] = None
    duration: Optional[float] = None
    source: Optional[str] = None


class VapiOpenAIMessage(BaseModel):
    role: Optional[str] = None
    content: Optional[str] = None


class VapiArtifact(BaseModel):
    messages: Optional[List[VapiMessageDetail]] = None
    messages_openai_formatted: Optional[List[VapiOpenAIMessage]] = None


class VapiCustomer(BaseModel):
    number: Optional[str] = None


class VapiPhoneNumber(BaseModel):
    id: Optional[str] = None
    org_id: Optional[str] = None
    assistant_id: Optional[str] = None
    number: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    stripe_subscription_id: Optional[str] = None
    twilio_phone_number: Optional[str] = None
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    stripe_subscription_status: Optional[str] = None
    stripe_subscription_current_period_start: Optional[datetime] = None
    name: Optional[str] = None
    credential_id: Optional[str] = None
    server_url: Optional[str] = None
    server_url_secret: Optional[str] = None
    twilio_outgoing_caller_id: Optional[str] = None
    sip_uri: Optional[str] = None
    provider: Optional[str] = None
    fallback_forwarding_phone_number: Optional[str] = None
    fallback_destination: Optional[str] = None
    squad_id: Optional[str] = None
    credential_ids: Optional[str] = None
    number_e164_check_enabled: Optional[bool] = None


class VapiCall(BaseModel):
    id: Optional[str] = None
    assistant_id: Optional[str] = None
    type: Optional[str] = None
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    transcript: Optional[str] = None
    recording_url: Optional[str] = None
    summary: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    org_id: Optional[str] = None
    cost: Optional[float] = None
    status: Optional[str] = None
    ended_reason: Optional[str] = None
    messages: Optional[List[VapiMessageDetail]] = None
    customer: Optional[VapiCustomer] = None
    phone_number_id: Optional[str] = None
    phone_number: Optional[VapiPhoneNumber] = None


class VapiFunction(BaseModel):
    name: str
    description: str
    parameters: Dict[str, Any]


class VapiServer(BaseModel):
    timeout_seconds: Optional[int] = None
    url: Optional[str] = None
    secret: Optional[str] = None


class VapiDestination(BaseModel):
    id: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    details: Optional[str] = None
    number: Optional[str] = None
    message: Optional[str] = None


class VapiTool(BaseModel):
    async_: Optional[bool] = None  # async is a reserved keyword, hence async_
    messages: Optional[List[VapiMessageDetail]] = None
    type: Optional[str] = None
    id: Optional[str] = None
    org_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    function: Optional[VapiFunction] = None
    server: Optional[VapiServer] = None
    destinations: Optional[List[VapiDestination]] = None


class VapiTranscriber(BaseModel):
    provider: Optional[str] = None
    model: Optional[str] = None
    language: Optional[str] = None
    smart_format: Optional[bool] = None
    keywords: Optional[List[str]] = None
    endpointing: Optional[int] = None


class VapiModel(BaseModel):
    provider: Optional[str] = None
    model: Optional[str] = None
    toolIds: Optional[List[str]] = None
    messages: Optional[List[VapiMessageDetail]] = None
    temperature: Optional[float] = None
    knowledge_base_provider: Optional[str] = None
    max_tokens: Optional[int] = None
    emotion_recognition_enabled: Optional[bool] = None
    num_fast_turns: Optional[int] = None
    prompt: Optional[str] = None
    tools: Optional[List[VapiTool]] = None


class VapiVoice(BaseModel):
    voiceId: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    speed: Optional[float] = None
    stability: Optional[float] = None
    similarity_boost: Optional[float] = None
    style: Optional[float] = None
    use_speaker_boost: Optional[bool] = None
    enable_ssml_parsing: Optional[bool] = None
    auto_mode: Optional[bool] = None
    chunk_plan: Optional[str] = None
    language: Optional[str] = None

class VapiServer(BaseModel):
    url: str = ""

class VapiAssistant(BaseModel):
    id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    name: Optional[str] = None
    transcriber: Optional[VapiTranscriber] = None
    model: Optional[VapiModel] = None
    voice: Optional[VapiVoice] = None
    first_message: Optional[str] = None
    first_message_mode: Optional[str] = None
    voicemail_message: Optional[str] = None
    end_call_message: Optional[str] = None
    # end_call_function_enabled: Optional[bool] = None
    # recording_enabled: Optional[bool] = None
    client_messages: Optional[List[str]] = None
    server_messages: Optional[List[str]] = None
    silence_timeout_seconds: Optional[float] = 10
    max_duration_seconds: Optional[float] = 300
    background_sound: Optional[str] = None
    # backchanneling_enabled: Optional[bool] = None
    background_denoising_enabled: Optional[bool] = None
    server_messages: Optional[List[str]] = ["end-of-call-report"]
    server: Optional[VapiServer] = None
    metadata: Optional[Dict[str, Any]] = None

class VapiRequestBody(BaseModel):
    message: Optional[Dict[str, Any]] = None

from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime


class OpenAIMessage(BaseModel):
    role: str
    content: str


class MessageDetail(BaseModel):
    role: str
    message: str
    time: float
    content: str
    endTime: Optional[float] = None
    secondsFromStart: float
    duration: Optional[float] = None
    source: Optional[str] = None


class Artifact(BaseModel):
    messages: List[MessageDetail]
    messagesOpenAIFormatted: List[OpenAIMessage]


class Customer(BaseModel):
    number: Optional[str] = None


class PhoneNumber(BaseModel):
    id: Optional[str] = None
    orgId: Optional[str] = None
    assistantId: Optional[str] = None
    number: Optional[str] = None
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None
    stripeSubscriptionId: Optional[str] = None
    twilioPhoneNumber: Optional[str] = None
    twilioAccountSid: Optional[str] = None
    twilioAuthToken: Optional[str] = None
    stripeSubscriptionStatus: Optional[str] = None
    stripeSubscriptionCurrentPeriodStart: Optional[datetime] = None
    name: Optional[str] = None
    credentialId: Optional[str] = None
    serverUrl: Optional[str] = None
    serverUrlSecret: Optional[str] = None
    twilioOutgoingCallerID: Optional[str] = None
    sipUri: Optional[str] = None
    provider: Optional[str] = None
    fallbackForwardingPhoneNumber: Optional[str] = None
    fallbackDestination: Optional[str] = None
    squadId: Optional[str] = None
    credentialIds: Optional[str] = None
    numberE164CheckEnabled: Optional[bool] = None


class Call(BaseModel):
    id: Optional[str] = None
    assistantId: Optional[str] = None
    type: Optional[str] = None
    startedAt: Optional[datetime] = None
    endedAt: Optional[datetime] = None
    transcript: Optional[str] = None
    recordingUrl: Optional[str] = None
    summary: Optional[str] = None
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None
    orgId: Optional[str] = None
    cost: Optional[float] = None
    status: Optional[str] = None
    endedReason: Optional[str] = None
    messages: Optional[List[MessageDetail]] = None
    customer: Optional[Customer] = None
    phoneNumberId: Optional[str] = None
    phoneNumber: Optional[PhoneNumber] = None


class Assistant(BaseModel):
    id: Optional[str] = None
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None
    name: str
    firstMessage: Optional[str] = None
    firstMessageMode: Optional[str] = None
    voicemailMessage: Optional[str] = None
    endCallMessage: Optional[str] = None
    endCallFunctionEnabled: Optional[bool] = None
    recordingEnabled: Optional[bool] = None
    clientMessages: Optional[List[str]] = None
    serverMessages: Optional[List[str]] = None
    silenceTimeoutSeconds: Optional[int] = None
    maxDurationSeconds: Optional[int] = None
    backgroundSound: Optional[str] = None
    backchannelingEnabled: Optional[bool] = None
    backgroundDenoisingEnabled: Optional[bool] = None


class Message(BaseModel):
    conversation: List[MessageDetail]
    timestamp: int
    type: str
    status: str
    endedReason: Optional[str] = None
    artifact: Artifact
    call: Call
    assistant: Assistant
    durationMinutes: float
    transcript: str
    role: str


class VapiRequestBody(BaseModel):
    message: Message
