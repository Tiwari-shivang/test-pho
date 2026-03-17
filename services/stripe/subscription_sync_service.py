import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging
from datetime import datetime, timezone

from models.subscription import Subscription
from models.stripe import SubscriptionStatus
from services.stripe.subscription import subscription_service
from services.firestore_service import get_filtered_documents, update_document, get_document_by_id

logger = logging.getLogger(__name__)

class SubscriptionSyncService:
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

    async def sync_all_subscriptions(self) -> Dict[str, Any]:
        """Sync all active subscriptions with Stripe"""
        try:
            if not self.enabled:
                return {"success": False, "message": "Stripe integration is disabled"}

            # Get all active subscriptions from our database
            active_subscriptions = await get_filtered_documents(
                collection=settings.SUBSCRIPTION_COLLECTION,
                filters=[
                    {
                        "field": "status",
                        "operator": "in",
                        "value": ["active", "paused"]  # Include paused subscriptions too
                    }
                ],
                model=Subscription
            )

            results = {
                "success": True,
                "total_subscriptions": len(active_subscriptions),
                "synced_subscriptions": 0,
                "updated_subscriptions": 0,
                "errors": [],
                "sync_timestamp": datetime.now(timezone.utc).isoformat()
            }

            for db_subscription in active_subscriptions:
                try:
                    sync_result = await self.sync_single_subscription(db_subscription.id)
                    results["synced_subscriptions"] += 1
                    if sync_result.get("updated"):
                        results["updated_subscriptions"] += 1
                except Exception as e:
                    error_msg = f"Error syncing subscription {db_subscription.id}: {str(e)}"
                    logger.error(error_msg)
                    results["errors"].append(error_msg)

            logger.info(f"Sync completed: {results['synced_subscriptions']}/{results['total_subscriptions']} subscriptions synced, {results['updated_subscriptions']} updated")
            return results

        except Exception as e:
            logger.error(f"Error syncing all subscriptions: {e}")
            return {"success": False, "message": str(e)}

    async def sync_single_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """Sync a single subscription with Stripe"""
        try:
            if not self.enabled:
                return {"success": False, "message": "Stripe integration is disabled"}

            # Get subscription from our database
            db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
            if not db_subscription:
                return {"success": False, "message": "Subscription not found in database"}

            # Get subscription from Stripe
            stripe_subscription = subscription_service.get_subscription(subscription_id)
            if not stripe_subscription:
                return {"success": False, "message": "Subscription not found in Stripe"}

            # Compare and update if needed
            updates = {}
            changes = []

            # Check status
            stripe_status = self._map_stripe_status(stripe_subscription)
            if db_subscription.status != stripe_status:
                updates["status"] = stripe_status
                changes.append(f"status: {db_subscription.status} → {stripe_status}")

            # Check billing dates
            if stripe_subscription.get('items') and stripe_subscription['items'].get('data'):
                stripe_item = stripe_subscription['items']['data'][0]
                
                # Current period start
                stripe_period_start = datetime.fromtimestamp(stripe_item['current_period_start'], tz=timezone.utc)
                if db_subscription.current_period_start != stripe_period_start:
                    updates["current_period_start"] = stripe_period_start
                    changes.append(f"current_period_start: {db_subscription.current_period_start} → {stripe_period_start}")

                # Current period end
                stripe_period_end = datetime.fromtimestamp(stripe_item['current_period_end'], tz=timezone.utc)
                if db_subscription.current_period_end != stripe_period_end:
                    updates["current_period_end"] = stripe_period_end
                    changes.append(f"current_period_end: {db_subscription.current_period_end} → {stripe_period_end}")

                # Next billing date (same as current_period_end for active subscriptions)
                if stripe_subscription.get('status') == 'active':
                    if db_subscription.next_billing_date != stripe_period_end:
                        updates["next_billing_date"] = stripe_period_end
                        changes.append(f"next_billing_date: {db_subscription.next_billing_date} → {stripe_period_end}")

            # Check cancellation status
            if stripe_subscription.get('cancel_at_period_end'):
                # Subscription is scheduled for cancellation
                if not hasattr(db_subscription, 'cancel_at_period_end') or not db_subscription.cancel_at_period_end:
                    updates["cancel_at_period_end"] = True
                    updates["cancel_at"] = datetime.fromtimestamp(stripe_subscription['current_period_end'], tz=timezone.utc)
                    changes.append("cancel_at_period_end: False → True")
            else:
                # Subscription is not scheduled for cancellation
                if hasattr(db_subscription, 'cancel_at_period_end') and db_subscription.cancel_at_period_end:
                    updates["cancel_at_period_end"] = False
                    updates["cancel_at"] = None
                    changes.append("cancel_at_period_end: True → False")

            # Check billing cycle anchor
            if stripe_subscription.get('billing_cycle_anchor'):
                stripe_billing_anchor = datetime.fromtimestamp(stripe_subscription['billing_cycle_anchor'], tz=timezone.utc)
                if db_subscription.billing_cycle_anchor != stripe_billing_anchor:
                    updates["billing_cycle_anchor"] = stripe_billing_anchor
                    changes.append(f"billing_cycle_anchor: {db_subscription.billing_cycle_anchor} → {stripe_billing_anchor}")

            # Update database if there are changes
            if updates:
                updates["updated_at"] = datetime.now(timezone.utc)
                await update_document(settings.SUBSCRIPTION_COLLECTION, subscription_id, updates)
                logger.info(f"Updated subscription {subscription_id}: {', '.join(changes)}")
                return {"success": True, "updated": True, "changes": changes}
            else:
                logger.debug(f"No changes needed for subscription {subscription_id}")
                return {"success": True, "updated": False, "changes": []}

        except Exception as e:
            logger.error(f"Error syncing subscription {subscription_id}: {e}")
            return {"success": False, "message": str(e)}

    def _map_stripe_status(self, stripe_subscription: Dict[str, Any]) -> SubscriptionStatus:
        """Map Stripe subscription status to our internal status"""
        stripe_status = stripe_subscription.get('status')
        
        # Check if subscription is paused
        if stripe_subscription.get('pause_collection') and stripe_subscription['pause_collection'].get('behavior') == 'void':
            return SubscriptionStatus.PAUSED
        
        # Map other statuses
        status_map = {
            'active': SubscriptionStatus.ACTIVE,
            'past_due': SubscriptionStatus.ACTIVE,  # Keep as active for now
            'canceled': SubscriptionStatus.CANCELLED,
            'incomplete': SubscriptionStatus.PENDING,
            'incomplete_expired': SubscriptionStatus.CANCELLED,
            'trialing': SubscriptionStatus.ACTIVE,
            'unpaid': SubscriptionStatus.PAUSED
        }
        
        return status_map.get(stripe_status, SubscriptionStatus.ACTIVE)

    async def sync_subscription_by_company(self, company_id: str) -> Dict[str, Any]:
        """Sync all subscriptions for a specific company"""
        try:
            if not self.enabled:
                return {"success": False, "message": "Stripe integration is disabled"}

            # Get all subscriptions for the company
            company_subscriptions = await get_filtered_documents(
                collection=settings.SUBSCRIPTION_COLLECTION,
                filters=[
                    {
                        "field": "company_id",
                        "operator": "==",
                        "value": company_id
                    }
                ],
                model=Subscription
            )

            results = {
                "success": True,
                "company_id": company_id,
                "total_subscriptions": len(company_subscriptions),
                "synced_subscriptions": 0,
                "updated_subscriptions": 0,
                "errors": []
            }

            for db_subscription in company_subscriptions:
                try:
                    sync_result = await self.sync_single_subscription(db_subscription.id)
                    results["synced_subscriptions"] += 1
                    if sync_result.get("updated"):
                        results["updated_subscriptions"] += 1
                except Exception as e:
                    error_msg = f"Error syncing subscription {db_subscription.id}: {str(e)}"
                    logger.error(error_msg)
                    results["errors"].append(error_msg)

            return results

        except Exception as e:
            logger.error(f"Error syncing subscriptions for company {company_id}: {e}")
            return {"success": False, "message": str(e)}

# Create global instance
subscription_sync_service = SubscriptionSyncService() 