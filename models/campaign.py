from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal
from datetime import datetime
from enum import Enum

class CampaignStatus(str, Enum):
    ACTIVE = "active"
    ENDED = "ended"
    
class CampaignType(str, Enum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"

class CampaignContact(BaseModel):
    name: str
    phone_number: str
    email: Optional[str] = None
    additional_data: Optional[Dict[str, Any]] = None

class Campaign(BaseModel):
    id: Optional[str] = None
    name: str
    description: Optional[str] = None
    company_id: str
    assistant_id: str
    phone_number_id: str
    frequency: Optional[int] = None
    
    # Campaign configuration
    type: CampaignType = CampaignType.OUTBOUND
    status: CampaignStatus = CampaignStatus.ACTIVE
    
    # Contacts
    contacts: List[CampaignContact] = Field(default_factory=list)
    total_contacts: int = 0
    
    started_at: Optional[datetime] = None
    
    # Progress tracking
    calls_counter_scheduled: int = 0
    calls_counter_queued: int = 0
    calls_counter_in_progress: int = 0
    calls_counter_ended_voicemail: int = 0
    calls_counter_ended: int = 0

    # Ended reason
    ended_reason: Optional[str] = None
    calls: Optional[Dict[str, Any]] = None
    
    # File reference
    uploaded_file_id: Optional[str] = None
    uploaded_file_name: Optional[str] = None
    
    # Metadata
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    created_by: Optional[str] = None
    end_date: Optional[datetime] = None
    
    metadata: Optional[Dict[str, Any]] = None

class CampaignCreate(BaseModel):
    name: str
    description: Optional[str] = None
    assistant_id: str
    phone_number_id: str
    started_at: Optional[datetime] = None
    
class CampaignUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    assistant_id: Optional[str] = None
    phone_number_id: Optional[str] = None
    status: Optional[Literal["ended"]] = None
    started_at: Optional[datetime] = None