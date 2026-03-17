import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging

logger = logging.getLogger(__name__)

class StripeProductService:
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
    
    def create_product(self, name: str, description: str) -> Dict[str, Any]:
        """Create a product in Stripe"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            product = stripe.Product.create(
                name=name,
                description=description,
                type="service"
            )
            return product
        except stripe.error.StripeError as e:
            logger.error(f"Error creating Stripe product: {e}")
            raise
    
    def create_price_with_currency_options(self, product_id: str, base_amount: int, 
                                         base_currency: str = "usd", 
                                         currency_options: Optional[Dict] = None,
                                         interval: str = "month") -> Dict[str, Any]:
        """Create a price with currency options for different regions"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            price_data = {
                "unit_amount": base_amount,
                "currency": base_currency,
                "recurring": {"interval": interval},
                "product": product_id,
            }
            
            if currency_options:
                price_data["currency_options"] = currency_options
            
            price = stripe.Price.create(**price_data)
            return price
        except stripe.error.StripeError as e:
            logger.error(f"Error creating price with currency options: {e}")
            raise
    
    def create_metered_price(self, product_id: str, meter_id: str, 
                           unit_amount: int, currency: str = "usd",
                           currency_options: Optional[Dict] = None) -> Dict[str, Any]:
        """Create a metered price for usage-based billing"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            price_data = {
                "unit_amount": unit_amount,
                "currency": currency,
                "recurring": {
                    "interval": "month",
                    "usage_type": "metered",
                    "meter": meter_id
                },
                "billing_scheme": "per_unit",
                "product": product_id,
            }
            
            if currency_options:
                price_data["currency_options"] = currency_options
            
            price = stripe.Price.create(**price_data)
            return price
        except stripe.error.StripeError as e:
            logger.error(f"Error creating metered price: {e}")
            raise
    
    def get_product(self, product_id: str) -> Dict[str, Any]:
        """Get a product from Stripe"""
        try:
            product = stripe.Product.retrieve(product_id)
            return product
        except stripe.error.StripeError as e:
            logger.error(f"Error getting Stripe product: {e}")
            raise

    def update_product(self, product_id: str, name: str, description: str) -> Dict[str, Any]:
        """Update a product in Stripe"""
        try:
            product = stripe.Product.modify(product_id, name=name, description=description)
            return product
        except stripe.error.StripeError as e:
            logger.error(f"Error updating Stripe product: {e}")
            raise
    
    def delete_product(self, product_id: str) -> Dict[str, Any]:
        """Delete a product in Stripe"""
        try:
            product = stripe.Product.delete(product_id)
            return product
        except stripe.error.StripeError as e:
            logger.error(f"Error deleting Stripe product: {e}")
            raise

stripe_product_service = StripeProductService()
