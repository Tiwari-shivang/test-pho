from pydantic import BaseModel
from typing import Optional, Dict, Literal, List
from datetime import datetime
from config.config import settings

SYSTEM_ROLES = {
    "admin": {
        "name": "Admin",
        "description": "Full access to all company features and settings",
        "permissions": ["*"]
    },
    "owner": {
        "name": "Owner",
        "description": "Can manage company settings and users",
        "permissions": [
            "manage_users",
            "manage_roles",
            "manage_settings",
            "manage_phone_numbers",
            "manage_assistants",
            "manage_calendars",
            "manage_bookings",
            "manage_files",
            "manage_actions",
            "manage_calls_logs",
            "manage_analytics",
            "manage_webhooks",
            "manage_billing",
            "manage_blocked_numbers"
        ]
    },
    "staff": {
        "name": "Staff",
        "description": "Basic access to company features",
        "permissions": [
            "manage_users",
            "manage_roles",
            "manage_settings",
            "manage_phone_numbers",
            "manage_assistants",
            "manage_calendars",
            "manage_bookings",
            "manage_files",
            "manage_actions",
            "manage_calls_logs",
            "manage_analytics",
            "manage_webhooks",
            "manage_blocked_numbers"
        ]
    }
}

class User(BaseModel):
    id: str
    email: str
    password: str
    created_at: datetime
    is_temporary_password: bool = False
    first_name: str = ""
    last_name: str = ""
    phone_number: Optional[str] = ""
    blocked: bool = False
    verified: bool = False
    is_admin: bool = False
    companies: List[str] = []

class UserRole(BaseModel):
    company_name: str
    company_id: str
    role: str

class UserProfile(BaseModel):
    id: str
    email: str
    first_name: str = ""
    last_name: str = ""
    phone_number: Optional[str] = ""
    companies: List[UserRole] = []
    is_admin: bool = False
    created_at: datetime
    is_temporary_password: bool = False

class AddUser(BaseModel):
    email: str
    first_name: str = ""
    last_name: str = ""
    phone_number: Optional[str] = ""
    password: str = ""
    companies: List[str] = []

class UpdateUser(BaseModel):
    first_name: str = ""
    last_name: str = ""
    phone_number: Optional[str] = ""

class UpdateUserPassword(BaseModel):
    old_password: str = ""
    new_password: str = ""
