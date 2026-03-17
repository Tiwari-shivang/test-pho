import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging

logger = logging.getLogger(__name__)

class StripeSubscriptionService:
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
    
    def cancel_subscription(self, subscription_id: str, cancel_at_period_end: bool = True) -> Dict[str, Any]:
        """Cancel a subscription at the end of billing period or immediately"""
        try:
            if cancel_at_period_end:
                # Cancel at the end of the current billing period
                subscription = stripe.Subscription.modify(
                    subscription_id,
                    cancel_at_period_end=True
                )
                logger.info(f"Subscription {subscription_id} scheduled for cancellation at period end")
            else:
                # Cancel immediately
                subscription = stripe.Subscription.delete(subscription_id)
                logger.info(f"Subscription {subscription_id} cancelled immediately")
            
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error cancelling subscription: {e}")
            raise

    def cancel_subscription_immediately(self, subscription_id: str) -> Dict[str, Any]:
        """Cancel a subscription immediately (legacy method)"""
        return self.cancel_subscription(subscription_id, cancel_at_period_end=False)

    def update_subscription(self, subscription_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Update a subscription"""
        try:
            subscription = stripe.Subscription.modify(subscription_id, **updates)
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error updating subscription: {e}")
            raise
    def get_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """Get subscription details"""
        try:
            subscription = stripe.Subscription.retrieve(subscription_id)
            return subscription
        except stripe.error.StripeError as e:
            logger.error(f"Error retrieving subscription: {e}")
            raise
    
subscription_service = StripeSubscriptionService()
