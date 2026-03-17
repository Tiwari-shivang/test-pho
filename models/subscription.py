from datetime import datetime
from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel
from models.stripe import SubscriptionStatus, BillingCycleType, Plan, Addon

class Subscription(BaseModel):
    id: Optional[str] = None
    company_id: str
    billing_email: Optional[str] = None  # Company billing email for easier access
    stripe_customer_id: str  # Stripe customer ID for the company
    currency: str
    plan_id: str
    plan: Optional[Plan] = None  # Full plan details populated by service
    stripe_subscription_id: str
    status: SubscriptionStatus
    current_period_start: datetime
    current_period_end: datetime
    addons: Optional[List[Addon]] = []
    
    # Billing cycle information
    billing_cycle_type: BillingCycleType = BillingCycleType.ANNIVERSARY
    billing_anchor_day: Optional[int] = None  # Day of month (1-28) for monthly_anchor
    next_billing_date: Optional[datetime] = None  # When the next payment will be charged (calculated if None)
    billing_cycle_anchor: Optional[datetime] = None  # Stripe billing cycle anchor
    
    # Cancellation tracking
    cancel_at_period_end: Optional[bool] = False  # Whether subscription is scheduled for cancellation
    cancel_at: Optional[datetime] = None  # When the subscription will be cancelled
    cancelled_at: Optional[datetime] = None  # When the subscription was actually cancelled
    
    addons: Optional[List[Dict[str, Any]]] = []
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None