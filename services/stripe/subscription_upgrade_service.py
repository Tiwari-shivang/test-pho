import stripe
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from config.config import settings

from services.stripe.subscription import subscription_service
from services.stripe.plan_service import stripe_plan_service
from services.firestore_service import get_document_by_id, update_document
from models.subscription import Subscription
from models.stripe import Plan, AddonType, SubscriptionStatus

logger = logging.getLogger(__name__)

class SubscriptionUpgradeService:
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

    async def change_subscription_plan(
        self,
        subscription_id: str,
        current_plan: Plan,
        new_plan: Plan,
        db_subscription: Subscription,
        is_upgrade: bool
    ) -> Dict[str, Any]:
        """
        Change subscription plan with proper proration and add-on handling
        
        Args:
            subscription_id: The Stripe subscription ID
            current_plan: Current plan details
            new_plan: New plan details
            db_subscription: Database subscription record
            is_upgrade: Whether this is an upgrade (True) or downgrade (False)
        
        Returns:
            Dict with success status and relevant data
        """
        try:
            if not self.enabled:
                raise ValueError("Stripe integration is disabled")
            
            # Get current Stripe subscription
            stripe_subscription = subscription_service.get_subscription(subscription_id)
            if not stripe_subscription:
                raise ValueError("Subscription not found in Stripe")
            
            # Prepare subscription update
            subscription_update = {
                "proration_behavior": "create_prorations" if is_upgrade else "none",  # Enable proration for upgrades only
                "items": []
            }
            
            # Track changes for logging
            changes = []
            
            # 1. Handle base plan change (with or without proration based on upgrade/downgrade)
            base_plan_result = await self._handle_base_plan_change(
                stripe_subscription, current_plan, new_plan, subscription_update, changes, is_upgrade
            )
            
            if not base_plan_result["success"]:
                return base_plan_result
            
            # 2. Handle phone number add-ons (without proration)
            addon_result = await self._handle_phone_number_addons(
                stripe_subscription, current_plan, new_plan, db_subscription, changes
            )
            
            if not addon_result["success"]:
                return addon_result
            
            # 3. Update the subscription in Stripe
            try:
                updated_subscription = stripe.Subscription.modify(
                    subscription_id,
                    **subscription_update
                )
                
                logger.info(f"Successfully updated subscription {subscription_id}: {', '.join(changes)}")
                
            except stripe.error.StripeError as e:
                logger.error(f"Failed to update subscription in Stripe: {e}")
                return {
                    "success": False,
                    "message": f"Failed to update subscription: {str(e)}"
                }
            
            # 4. Update database subscription record
            db_updates = {
                "plan_id": new_plan.id,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            
            await update_document(settings.SUBSCRIPTION_COLLECTION, db_subscription.id, db_updates)
            
            return {
                "success": True,
                "message": f"Subscription {'upgraded' if is_upgrade else 'downgraded'} successfully",
                "data": {
                    "subscription_id": subscription_id,
                    "old_plan": current_plan.name,
                    "new_plan": new_plan.name,
                    "changes": changes,
                    "stripe_subscription_id": updated_subscription.id
                }
            }
            
        except Exception as e:
            logger.error(f"Error changing subscription plan: {e}")
            return {
                "success": False,
                "message": str(e)
            }

    async def _handle_base_plan_change(
        self,
        stripe_subscription: Dict[str, Any],
        current_plan: Plan,
        new_plan: Plan,
        subscription_update: Dict[str, Any],
        changes: List[str],
        is_upgrade: bool = True
    ) -> Dict[str, Any]:
        """
        Handle base plan change with or without proration based on upgrade/downgrade
        
        Args:
            is_upgrade: True for upgrades (with proration), False for downgrades (without proration)
        """
        try:
            # Find the current base plan subscription item
            current_base_item = None
            for item in stripe_subscription.get("items", {}).get("data", []):
                if item.get("price", {}).get("id") == current_plan.stripe_price_id:
                    current_base_item = item
                    break
            
            if not current_base_item:
                logger.warning(f"Could not find current base plan item for price {current_plan.stripe_price_id}")
                # Still proceed, but add new item without removing old one
                subscription_update["items"].append({
                    "price": new_plan.stripe_price_id,
                    "quantity": 1
                })
            else:
                if is_upgrade:
                    # For upgrades: Replace existing base plan item with new one (with proration)
                    subscription_update["items"].append({
                        "id": current_base_item["id"],
                        "price": new_plan.stripe_price_id,
                        "quantity": 1
                    })
                    logger.info(f"Upgrade: Base plan change with proration")
                else:
                    # For downgrades: Remove old item and add new one without proration
                    # This requires separate operations to avoid proration
                    subscription_update["proration_behavior"] = "none"  # Override proration for downgrades
                    subscription_update["items"].append({
                        "id": current_base_item["id"],
                        "price": new_plan.stripe_price_id,
                        "quantity": 1
                    })
                    logger.info(f"Downgrade: Base plan change without proration")
            
            change_type = "upgrade" if is_upgrade else "downgrade"
            proration_note = "with proration" if is_upgrade else "without proration"
            changes.append(f"Base plan {change_type}: {current_plan.name} → {new_plan.name} ({proration_note})")
            
            return {"success": True}
            
        except Exception as e:
            logger.error(f"Error handling base plan change: {e}")
            return {
                "success": False,
                "message": f"Failed to handle base plan change: {str(e)}"
            }

    async def _handle_phone_number_addons(
        self,
        stripe_subscription: Dict[str, Any],
        current_plan: Plan,
        new_plan: Plan,
        db_subscription: Subscription,
        changes: List[str]
    ) -> Dict[str, Any]:
        """
        Handle phone number add-ons during plan change
        Updates pricing without proration - effective next billing cycle
        """
        try:
            # Get current phone number add-ons from database
            phone_addons = []
            if db_subscription.addons:
                phone_addons = [
                    addon for addon in db_subscription.addons
                    if addon.get("type") == AddonType.PHONE_NUMBER
                ]
            
            if not phone_addons:
                logger.info("No phone number add-ons to update")
                return {"success": True}
            
            # Get pricing for phone numbers in both plans
            current_phone_cost = current_plan.features.extra_phone_number_cost
            new_phone_cost = new_plan.features.extra_phone_number_cost
            
            # Get currency from subscription
            currency = db_subscription.currency or current_plan.base_currency or "usd"
            currency_upper = currency.upper()
            
            current_cost = current_phone_cost.get(currency_upper, 2.00)
            new_cost = new_phone_cost.get(currency_upper, 2.00)
            
            # If costs are the same, no update needed
            if current_cost == new_cost:
                logger.info(f"Phone number costs unchanged: ${current_cost}")
                return {"success": True}
            
            # Update each phone number add-on
            updated_addons = []
            for addon in phone_addons:
                updated_addon = await self._update_phone_number_addon(
                    addon, new_cost, currency, stripe_subscription, changes
                )
                
                if updated_addon:
                    updated_addons.append(updated_addon)
            
            # Update database with new addon pricing
            if updated_addons:
                # Replace phone number addons with updated ones
                other_addons = [
                    addon for addon in db_subscription.addons
                    if addon.get("type") != AddonType.PHONE_NUMBER
                ]
                
                all_addons = other_addons + updated_addons
                
                await update_document(
                    settings.SUBSCRIPTION_COLLECTION,
                    db_subscription.id,
                    {
                        "addons": all_addons,
                        "updated_at": datetime.now(timezone.utc).isoformat()
                    }
                )
            
            return {"success": True}
            
        except Exception as e:
            logger.error(f"Error handling phone number add-ons: {e}")
            return {
                "success": False,
                "message": f"Failed to handle phone number add-ons: {str(e)}"
            }

    async def _update_phone_number_addon(
        self,
        addon: Dict[str, Any],
        new_cost: float,
        currency: str,
        stripe_subscription: Dict[str, Any],
        changes: List[str]
    ) -> Optional[Dict[str, Any]]:
        """
        Update a single phone number add-on pricing
        """
        try:
            phone_number = addon.get("phone_number")
            old_subscription_item_id = addon.get("stripe_subscription_item_id")
            
            if not phone_number:
                logger.warning("Phone number add-on missing phone number")
                return addon
            
            # Create new product and price for updated cost
            try:
                product = stripe.Product.create(
                    name=f'Phone Number: {phone_number}',
                    metadata={
                        'phone_number': phone_number,
                        'type': 'phone_number_addon'
                    }
                )
                
                price = stripe.Price.create(
                    product=product.id,
                    unit_amount=int(new_cost * 100),  # Convert to cents
                    currency=currency.lower(),
                    recurring={'interval': 'month'}
                )
                
                # Create new subscription item (starts next billing cycle)
                new_subscription_item = stripe.SubscriptionItem.create(
                    subscription=stripe_subscription["id"],
                    price=price.id,
                    quantity=1,
                    proration_behavior='none',  # No proration - starts next cycle
                    metadata={
                        'phone_number': phone_number,
                        'type': 'phone_number_addon'
                    }
                )
                
                # Remove old subscription item if it exists
                if old_subscription_item_id:
                    try:
                        stripe.SubscriptionItem.delete(
                            old_subscription_item_id,
                            proration_behavior='none'
                        )
                        logger.info(f"Removed old subscription item {old_subscription_item_id}")
                    except Exception as e:
                        logger.warning(f"Failed to remove old subscription item: {e}")
                
                # Update addon data
                updated_addon = addon.copy()
                updated_addon.update({
                    "stripe_subscription_item_id": new_subscription_item.id,
                    "monthly_amount": new_cost,
                    "currency": currency,
                    "updated_at": datetime.now(timezone.utc).isoformat()
                })
                
                changes.append(f"Phone number {phone_number}: ${addon.get('monthly_amount', 0):.2f} → ${new_cost:.2f}")
                
                return updated_addon
                
            except stripe.error.StripeError as e:
                logger.error(f"Failed to update phone number addon {phone_number}: {e}")
                return addon
                
        except Exception as e:
            logger.error(f"Error updating phone number addon: {e}")
            return addon
