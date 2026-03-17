from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum
import uuid

class ZohoType(str, Enum):
    CRM = "crm"
    CREATOR = "creator"
    BOOKS = "books"
    INVENTORY = "inventory"
    DESK = "desk"
    CAMPAIGNS = "campaigns"
    OTHER = "other"

class ZohoStatus(str, Enum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    PENDING = "pending"
    ERROR = "error"

class ConnectedZohoAccount(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: str
    access_token: str
    refresh_token: str
    expiry: Optional[datetime] = None
    provider: ZohoType
    company_id: str
    domain: Optional[str] = None  # Zoho domain (e.g., com, eu, in)
    organization_id: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat() if v else None
        }

class ZohoIntegration(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    company_id: str
    email: str
    type: ZohoType
    status: ZohoStatus = ZohoStatus.PENDING
    account_id: str  # Reference to ConnectedZohoAccount
    organization_id: Optional[str] = None
    domain: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: bool = True
    last_sync: Optional[datetime] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }

class ZohoIntegrationList(BaseModel):
    id: str
    name: str
    type: ZohoType
    status: ZohoStatus
    organization_id: str
    email: str
    company_id: str
    domain: str
    created_at: datetime

class UpdateZohoIntegration(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None
    metadata: Optional[Dict[str, Any]] = None 