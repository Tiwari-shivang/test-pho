import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging

logger = logging.getLogger(__name__)

class StripeCustomerService:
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
    
    def create_customer(self, email: str, name: str) -> Dict[str, Any]:
        """Create a customer in Stripe"""
        try:
            customer = stripe.Customer.create(
                email=email,
                name=name
            )
            return customer
        except stripe.error.StripeError as e:
            logger.error(f"Error creating Stripe customer: {e}")
            raise
    
    def get_customer(self, customer_id: str) -> Dict[str, Any]:
        """Get a customer from Stripe"""
        try:
            customer = stripe.Customer.retrieve(customer_id)
            return customer
        except stripe.error.StripeError as e:
            logger.error(f"Error getting Stripe customer: {e}")
            raise

    def update_customer(self, customer_id: str, email: str, name: str) -> Dict[str, Any]:
        """Update a customer in Stripe"""
        try:
            customer = stripe.Customer.modify(customer_id, email=email, name=name)
            return customer
        except stripe.error.StripeError as e:
            logger.error(f"Error updating Stripe customer: {e}")
            raise

stripe_customer_service = StripeCustomerService()
