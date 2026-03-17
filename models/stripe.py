from pydantic import BaseModel
from typing import Optional, List, Dict, Any, Literal
from datetime import datetime
from enum import Enum

class SubscriptionStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    PENDING = "pending"

class BillingCycleType(str, Enum):
    MONTHLY_ANCHOR = "monthly_anchor"  # Bills on the same day each month (e.g., 1st, 15th)
    ANNIVERSARY = "anniversary"        # Bills every 30 days from start date
    CUSTOM = "custom"   
    
class BillingCycle(str, Enum):
    MONTHLY = "month"
    YEARLY = "year"
    WEEKLY = "week"
    DAILY = "day"

class AddonType(str, Enum):
    PHONE_NUMBER = "phone_number"
    OVERAGE_MINUTES = "overage_minutes"
    SMS = "sms"
    EMAIL = "email"

class PlanFeatures(BaseModel):
    minutes_included: int
    sms_included: int
    emails_included: int
    phone_numbers_included: int = 0
    
    # Overage costs
    extra_phone_number_cost: Dict[Literal["usd", "cad", "inr"], float] = {}
    overage_minute_cost: Dict[Literal["usd", "cad", "inr"], float] = {}
    overage_sms_cost: Dict[Literal["usd", "cad", "inr"], float] = {}
    overage_email_cost: Dict[Literal["usd", "cad", "inr"], float] = {}

class MeteredProduct(BaseModel):
    meter_id: str
    type: Literal["minutes", "sms", "email"] = None
    event_name: str
    display_name: str
    is_active: bool = True
    stripe_price_id: str
    created_at: datetime
    updated_at: datetime

class Addon(BaseModel):
    type: AddonType
    name: str
    price: float
    unit: str  # e.g., "per month", "per minute", "per sms", "per email"
    description: str
    stripe_invoice_id: Optional[str] = None
    stripe_subscription_item_id: Optional[str] = None
    # Prorated billing information
    added_at: Optional[datetime] = None
    phone_number: Optional[str] = None
    prorated_amount: Optional[float] = None  # Actual amount charged after proration
    days_remaining_in_cycle: Optional[int] = None

class Plan(BaseModel):
    id: Optional[str] = None
    name: str

    # Base Plan
    price: float
    stripe_price_id: str

    base_currency: Optional[Literal["usd", "cad", "inr"]] = None  # Support multiple currencies: usd, cad, eur, aed, etc.
    currency_options: Optional[Dict[Literal["usd", "cad", "inr"], float]] = None
    billing_cycle: Optional[BillingCycle] = None  # "monthly" or "yearly"
    billing_cycle_type: BillingCycleType = BillingCycleType.ANNIVERSARY  # Default to monthly from start date
    billing_anchor_day: Optional[int] = None  # Day of month for monthly_anchor (1-28)
    features: PlanFeatures
    description: str

    # Metered Products
    metered_products: Optional[List[MeteredProduct]] = []

    
    # Discount fields
    discount_percentage: Optional[float] = None  # Discount percentage for yearly plans (e.g., 20.0 for 20%)
    original_price: Optional[float] = None  # Original price before discount
    discount_label: Optional[str] = None  # Custom discount label (e.g., "Annual Savings")
    
    # Company-specific plan fields
    assigned_company_ids: Optional[List[str]] = []  # List of company IDs who can see this plan
    created_by_admin_id: Optional[str] = None  # ID of the admin who created this plan
    is_default: Optional[bool] = False

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    is_active: Optional[bool] = True

class CreatePlanRequest(BaseModel):
    name: str
    currency_options: Dict[Literal["usd", "cad", "inr"], float] = {}
    billing_cycle: BillingCycle = BillingCycle.MONTHLY
    billing_cycle_type: BillingCycleType = BillingCycleType.ANNIVERSARY
    billing_anchor_day: Optional[int] = None  # 1-28 for monthly anchor
    features: PlanFeatures
    description: str
    discount_percentage: Optional[float] = None  # Discount percentage (e.g., 20.0 for 20%)
    original_price: Optional[float] = None  # Original price before discount
    discount_label: Optional[str] = None  # Custom discount label
    is_default: Optional[bool] = False
    assigned_company_ids: Optional[List[str]] = []

class UpdatePlanRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None

class PlanList(BaseModel):
    id: Optional[str] = None
    name: str

    # Base Plan
    price: float
    stripe_price_id: str

    base_currency: Optional[Literal["usd", "cad", "inr"]] = None  # Support multiple currencies: usd, cad, eur, aed, etc.
    currency_options: Optional[Dict[Literal["usd", "cad", "inr"], float]] = None
    billing_cycle: Optional[BillingCycle] = None  # "monthly" or "yearly"
    billing_cycle_type: BillingCycleType = BillingCycleType.ANNIVERSARY  # Default to monthly from start date
    billing_anchor_day: Optional[int] = None  # Day of month for monthly_anchor (1-28)
    features: PlanFeatures
    description: str
    # Discount fields
    discount_percentage: Optional[float] = None  # Discount percentage for yearly plans (e.g., 20.0 for 20%)
    original_price: Optional[float] = None  # Original price before discount
    discount_label: Optional[str] = None  # Custom discount label (e.g., "Annual Savings")
    
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
