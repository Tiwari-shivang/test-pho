import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

class StripeUsageService:
    def __init__(self):
        self.stripe_enabled = bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_SECRET_KEY.strip())
        if self.stripe_enabled:
            stripe.api_key = settings.STRIPE_SECRET_KEY
            logger.info("Stripe integration enabled")
        else:
            logger.warning("Stripe integration disabled - no valid API key provided")
    
    @property
    def enabled(self):
        """Check if Stripe integration is enabled"""
        return self.stripe_enabled

    def create_usage(self, customer_id: str, event_name: str, quantity: int):
        """Create a usage record in Stripe"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
        
        try:
            success = stripe.billing.MeterEvent.create(
                event_name=event_name,
                payload={
                    "stripe_customer_id": customer_id,
                    "value": int(quantity)
            },
            timestamp=int(datetime.now(tz=None).timestamp())
        )
            return success
        except Exception as e:
            logger.error(f"Error creating usage record: {e}")
            raise
stripe_usage_service = StripeUsageService()
