from pydantic import BaseModel, model_validator
from typing import List, Optional
# from services.storage_service import generate_signed_url  # GCS not in use

class Call(BaseModel):
    id: Optional[str] = None
    company_id: str
    assistant_id: str
    started_at: str
    ended_at: str
    duration_minutes: float
    duration_ms: float
    duration_seconds: float
    summary: str
    transcript: str
    messages: List[dict]
    recording_url: str
    assistant: dict
    call: dict
    caller: str
    metadata: Optional[dict] = None

    # @model_validator(mode="after")
    # def sign_recording_url(cls, values):
    #     if values.recording_url:
    #         values.recording_url = generate_signed_url(values.recording_url)
    #     return values

class CallList(BaseModel):
    id: Optional[str] = None
    company_id: str = ""
    assistant_id: str = ""
    started_at: str = ""
    ended_at: str = ""
    duration_ms: float = 0
    recording_url: str = ""
    caller: str = ""

    # @model_validator(mode="after")
    # def sign_recording_url(cls, values):
    #     if values.recording_url:
    #         values.recording_url = generate_signed_url(values.recording_url)
    #     return values