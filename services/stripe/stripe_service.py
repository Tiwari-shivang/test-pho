import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging

logger = logging.getLogger(__name__)

class StripeService:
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
    
    def create_price(self, product_id: str, amount: int, currency: str = "usd", 
                    interval: str = "month") -> Dict[str, Any]:
        """Create a price for a product in Stripe"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            price = stripe.Price.create(
                unit_amount=amount,  # Amount in cents
                currency=currency,
                recurring={"interval": interval},
                product=product_id,
            )
            return price
        except stripe.error.StripeError as e:
            logger.error(f"Error creating Stripe price: {e}")
            raise
    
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
    
    def create_subscription(self, customer_id: str, price_id: str, 
                          trial_period_days: Optional[int] = None) -> Dict[str, Any]:
        """Create a subscription in Stripe"""
        try:
            subscription_data = {
                "customer": customer_id,
                "items": [{"price": price_id}],
                "payment_behavior": "default_incomplete",
                "expand": ["latest_invoice.payment_intent"],
            }
            
            if trial_period_days:
                subscription_data["trial_period_days"] = trial_period_days
            
            subscription = stripe.Subscription.create(**subscription_data)
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error creating Stripe subscription: {e}")
            raise
    
    def pause_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """Pause a subscription"""
        try:
            subscription = stripe.Subscription.modify(
                subscription_id,
                pause_collection={
                    "behavior": "void"
                }
            )
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error pausing subscription: {e}")
            raise
    
    def resume_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """Resume a paused subscription"""
        try:
            subscription = stripe.Subscription.modify(
                subscription_id,
                pause_collection=""
            )
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error resuming subscription: {e}")
            raise
    
    def cancel_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """Cancel a subscription"""
        try:
            subscription = stripe.Subscription.delete(subscription_id)
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error cancelling subscription: {e}")
            raise
    
    def get_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """Get subscription details"""
        try:
            subscription = stripe.Subscription.retrieve(subscription_id)
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error retrieving subscription: {e}")
            raise
    
    def create_checkout_session(self, customer_id: str, line_items: List[Dict], 
                              success_url: str, cancel_url: str, 
                              metadata: Optional[Dict] = None) -> Dict[str, Any]:
        """Create a Stripe checkout session"""
        try:
            session_data = {
                "customer": customer_id,
                "payment_method_types": ["card"],
                "line_items": line_items,
                "mode": "subscription",
                "success_url": success_url,
                "cancel_url": cancel_url,
                "allow_promotion_codes": True,
                "billing_address_collection": "required",
            }
            
            if metadata:
                session_data["metadata"] = metadata
            
            session = stripe.checkout.Session.create(**session_data)
            return session
        except stripe.error.StripeError as e:
            logger.error(f"Error creating checkout session: {e}")
            raise
    
    def create_invoice_for_overage(self, customer_id: str, line_items: List[Dict], 
                                 description: str) -> Optional[Dict[str, Any]]:
        """Create an invoice for usage overages"""
        if not self.stripe_enabled:
            logger.warning("Stripe integration disabled - creating local invoice only")
            return None
            
        try:
            # Create invoice items first
            for item in line_items:
                stripe.InvoiceItem.create(
                    customer=customer_id,
                    amount=int(item['total'] * 100),  # Convert to cents
                    currency='usd',
                    description=item['description']
                )
            
            # Create and finalize invoice
            invoice = stripe.Invoice.create(
                customer=customer_id,
                description=description,
                auto_advance=True  # Automatically attempt payment
            )
            
            stripe.Invoice.finalize_invoice(invoice.id)
            return invoice
            
        except stripe.error.StripeError as e:
            logger.error(f"Error creating overage invoice: {e}")
            raise
    
    def create_invoice_for_proration(self, customer_id: str, line_items: List, 
                                   description: str) -> Optional[Dict[str, Any]]:
        """Create an invoice for plan change proration"""
        if not self.stripe_enabled:
            logger.warning("Stripe integration disabled - creating local invoice only")
            return None
            
        try:
            # Create invoice items first
            for item in line_items:
                # Handle both dict and InvoiceLineItem objects
                if hasattr(item, 'amount'):
                    # InvoiceLineItem object
                    amount = item.amount
                    description_text = item.description
                else:
                    # Dictionary
                    amount = item['amount']
                    description_text = item['description']
                
                stripe.InvoiceItem.create(
                    customer=customer_id,
                    amount=int(amount * 100),  # Convert to cents
                    currency='usd',
                    description=description_text
                )
            
            # Create and finalize invoice
            invoice = stripe.Invoice.create(
                customer=customer_id,
                description=description,
                auto_advance=True  # Automatically attempt payment
            )
            
            stripe.Invoice.finalize_invoice(invoice.id)
            return invoice
            
        except stripe.error.StripeError as e:
            logger.error(f"Error creating proration invoice: {e}")
            raise
    
    def get_invoice_pdf_url(self, invoice_id: str) -> str:
        """Get the PDF download URL for a Stripe invoice"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
            
        try:
            invoice = stripe.Invoice.retrieve(invoice_id)
            return invoice.invoice_pdf
        except stripe.error.StripeError as e:
            logger.error(f"Error retrieving invoice PDF URL: {e}")
            raise

stripe_service = StripeService()
