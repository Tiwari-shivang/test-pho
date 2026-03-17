from pydantic import BaseModel
from datetime import datetime
from typing import Optional, Literal

class Transaction(BaseModel):
    id: str
    company_id: str
    invoice_id: str
    amount_paid: float
    currency: str
    payment_date: datetime
    next_payment_date: Optional[datetime] = None
    subscription_id: Optional[str] = None
    transaction_type: Literal["subscription", "phone_number", "usage"] = "subscription"
    status: Literal["success", "failed", "pending"] = "success"
    created_at: datetime = datetime.now()
    updated_at: datetime = datetime.now() 