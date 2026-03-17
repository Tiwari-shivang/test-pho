import pytz
from pydantic import BaseModel, Field, field_validator
from typing import Optional, List, Literal
from datetime import datetime
from models.schedule import AvailabilitySchedule

class Address(BaseModel):
    street: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = "United States"
    country_code: Optional[str] = "US"
    latitude: Optional[float] = 0
    longitude: Optional[float] = 0
    postal_code: Optional[str] = None
    timezone: Optional[str] = "America/New_York"

class FAQ(BaseModel):
    question: str
    answer: str

class BussinessAssistant(BaseModel):
    first_message: Optional[str] = None
    communication_style: Optional[str] = None
    support_languages: Optional[List[str]] = ["English"]
    information_to_collect: Optional[List[str]] = None
    key_questions: Optional[List[str]] = None
    faqs: Optional[List[FAQ]] = None
    keywords: Optional[List[str]] = None
    knowledge_base: Optional[str] = None

class BussinessTasks(BaseModel):
    title: str = Field(..., min_length=2)
    description: Optional[str] = None

class BussinessAssistantGoals(BaseModel):
    communication_medium: Optional[Literal["Voice", "Chat", "Both"]] = "Both"
    tasks: Optional[List[BussinessTasks]] = None
    goals: List[str] = Field(..., min_length=1)

class BusinessInformation(BaseModel):
    name: str = Field(..., min_length=2)
    industry: Optional[str] = None
    description: Optional[str] = None
    website_url: Optional[str] = None
    timezone: Optional[str] = "Asia/Kolkata"
    business_hours: Optional[AvailabilitySchedule] = None

    @field_validator('timezone', mode='before')
    def validate_timezone(cls, v):
        if v not in pytz.all_timezones:
            raise ValueError(f"Invalid timezone: {v}")
        return v

class OnboardingUpdateRequest(BaseModel):
    business_information: Optional[BusinessInformation] = None
    assistant_goals: Optional[BussinessAssistantGoals] = None
    assistant_information: Optional[BussinessAssistant] = None
    complete_onboarding: bool = False

class Company(BaseModel):
    id: str
    name: str = Field(..., min_length=2)
    industry: Optional[str] = None
    description: Optional[str] = None
    website_url: Optional[str] = None
    business_hours: Optional[AvailabilitySchedule] = None
    assistant_goals: Optional[BussinessAssistantGoals] = None
    assistant_information: Optional[BussinessAssistant] = None
    created_at: datetime = datetime.now()
    status: Optional[Literal["pending","approved", "suspend"]] = "pending"
    status_onboarding: str
    vapi_public_key: str = ""
    vapi_private_key: str = ""
    subscription_status: str = ""
    subscription_plan: Optional[str] = ""
    billing_email: Optional[str] = ""
    stripe_customer_id: str = ""
    stripe_subscription_id: str = ""
    metered_components: dict = {}
    minutes_used: float = 0
    sms_sent: float = 0
    emails_sent: float = 0
    minutes_left: float = 0
    sms_left: float = 0
    emails_left : float = 0
    subscription_created_at: Optional[datetime] = None
    subscription_updated_at: Optional[datetime] = None
    address: Optional[Address] = None
    complete_onboarding: bool = False
    created_at: Optional[datetime]
    checkout_session_id: Optional[str] = None
    checkout_completed_at: Optional[datetime] = None
    current_period_start : Optional[datetime] = None
    current_period_end : Optional[datetime] = None
    timezone: Optional[str] = "Asia/Kolkata"
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    email_enabled: Optional[bool] = False
    sms_enabled: Optional[bool] = False
    call_reports: Optional[Literal['daily', 'weekly', 'monthly']] = 'daily'

class CompanyList(BaseModel):
    id: str
    name: str
    created_at: Optional[datetime]
    status: Optional[Literal["pending","approved", "suspend"]] = "pending"
    status_onboarding: str
    subscription_plan: Optional[str] = ""
    assistant: int = 0
    phone_numbers: int = 0
    calls: int = 0
    actions: int = 0
    created_at: Optional[datetime] = datetime.now()

class AdminCompanyUpdate(BaseModel):
    name: Optional[str] = None
    status: Optional[Literal["pending","approved", "suspend"]] = "pending"
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    vapi_public_key: Optional[str] = None
    vapi_private_key: Optional[str] = None

class CompanyUpdate(BaseModel):
    name: Optional[str] = None
    website_url: Optional[str] = None
    description: Optional[str] = None
    timezone: Optional[str] = None
    industry: Optional[str] = None
    email_enabled: Optional[bool] = None
    sms_enabled: Optional[bool] = None
    call_reports: Optional[Literal['daily', 'weekly', 'monthly']] = None