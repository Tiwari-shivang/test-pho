from datetime import datetime
from pydantic import BaseModel

class Invoice(BaseModel):
    id: str
    company_id: str
    subscription_id: str
    customer_id: str
    amount: float
    status: str
    currency: str
    hosted_invoice_url: str
    invoice_pdf: str
    created_at: datetime
    updated_at: datetime