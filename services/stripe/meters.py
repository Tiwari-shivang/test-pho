import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging


logger = logging.getLogger(__name__)

class StripeMeterService:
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

    def create_meter(self, name: str, description: str) -> Dict[str, Any]:
        """Create a meter in Stripe"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            meter = stripe.billing.Meter.create(
                display_name=name,
                event_name=name.lower().strip().replace(" ", "_"),
                default_aggregation={
                    "formula": "sum"
                },
                value_settings={
                    "event_payload_key": "value",
                }
            )
            return meter
        except stripe.error.StripeError as e:
            logger.error(f"Error creating Stripe meter: {e}")
            raise
    
    def create_addon_meter(self, event_name: str, display_name: str) -> Dict[str, Any]:
        """Create a meter for add-on products"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            meter = stripe.billing.Meter.create(
                display_name=display_name,
                event_name=event_name,
                default_aggregation={
                    "formula": "sum"
                },
                value_settings={
                    "event_payload_key": "value",
                }
            )
            return meter
        except stripe.error.StripeError as e:
            logger.error(f"Error creating addon meter: {e}")
            raise
    
    def get_meter(self, meter_id: str) -> Dict[str, Any]:
        """Get a meter from Stripe"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            meter = stripe.billing.Meter.retrieve(meter_id)
            return meter
        except stripe.error.StripeError as e:
            logger.error(f"Error getting Stripe meter: {e}")
            raise

    def update_meter(self, meter_id: str, name: str) -> Dict[str, Any]:
        """Update a meter in Stripe"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            meter = stripe.billing.Meter.modify(meter_id, display_name=name)
            return meter
        except stripe.error.StripeError as e:
            logger.error(f"Error updating Stripe meter: {e}")
            raise

    def deactivate_meter(self, meter_id: str) -> Dict[str, Any]:
        """Deactivate a meter in Stripe"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            meter = stripe.billing.Meter.deactivate(meter_id)
            return meter
        except stripe.error.StripeError as e:
            logger.error(f"Error deactivating Stripe meter: {e}")
            raise

stripe_meter_service = StripeMeterService()
