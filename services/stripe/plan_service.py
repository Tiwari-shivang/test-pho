import stripe
import uuid
from config.config import settings
from typing import Dict, Any, Optional, List
import logging
from datetime import datetime
from models.stripe import Plan, MeteredProduct, CreatePlanRequest
from services.stripe.product import stripe_product_service

from services.firestore_service import add_document, get_document_by_id, update_document

logger = logging.getLogger(__name__)

class StripePlanService:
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

    async def create_complete_plan(self, plan_request: CreatePlanRequest) -> Dict[str, Any]:
        """Create a plan with base product only (no metered billing)"""
        if not self.stripe_enabled:
            raise Exception("Stripe integration is disabled")
        
        try:
            # Generate unique plan ID
            plan_id = str(uuid.uuid4())
            
            # 1. Create Base Plan (Recurring, Fixed Price)
            base_product = await self._create_base_plan_product(plan_request, plan_id)
            
            # 2. Store in Firestore
            plan_data = await self._store_plan_in_firestore(
                plan_request, base_product, plan_id
            )
            
            return {
                "success": True,
                "plan_id": plan_id,
                "base_product": base_product,
                "firestore_plan": plan_data
            }
            
        except Exception as e:
            logger.error(f"Error creating complete plan: {e}")
            raise
    
    async def _create_base_plan_product(self, plan_request: CreatePlanRequest, plan_id: str) -> Dict[str, Any]:
        """Create the base plan product with currency options"""
        # Create product
        product = stripe_product_service.create_product(
            name=plan_request.name,
            description=f"Access to {plan_request.name} platform features."
        )
        
        # Determine base currency and amount (prioritize USD, then INR, then CAD)
        if "usd" in plan_request.currency_options:
            base_currency = "usd"
            base_amount = int(plan_request.currency_options["usd"] * 100)
        elif "inr" in plan_request.currency_options:
            base_currency = "inr"
            base_amount = int(plan_request.currency_options["inr"] * 100)
        elif "cad" in plan_request.currency_options:
            base_currency = "cad"
            base_amount = int(plan_request.currency_options["cad"] * 100)
        else:
            # Fallback to first available currency
            first_currency = list(plan_request.currency_options.keys())[0]
            base_currency = first_currency.lower()
            base_amount = int(plan_request.currency_options[first_currency] * 100)
        
        # Convert currency options to proper Stripe format, excluding base currency
        stripe_currency_options = {}
        for currency, amount in plan_request.currency_options.items():
            # Skip the base currency as Stripe adds it automatically
            if currency.lower() != base_currency:
                stripe_currency_options[currency.lower()] = {
                    "unit_amount": int(amount * 100)  # Convert to cents
                }
        
        # Create price with currency options
        price = stripe_product_service.create_price_with_currency_options(
            product_id=product.id,
            base_amount=base_amount,
            base_currency=base_currency,
            currency_options=stripe_currency_options if stripe_currency_options else None,
            interval=plan_request.billing_cycle.value
        )
        
        return {
            "product_id": product.id,
            "price_id": price.id,
            "product": product,
            "price": price
        }
    

    
    async def _store_plan_in_firestore(self, plan_request: CreatePlanRequest, 
                                     base_product: Dict, plan_id: str) -> Dict[str, Any]:
        """Store the plan data in Firestore (base plan only)"""
        
        # Create plan object without metered products
        plan = Plan(
            id=plan_id,
            name=plan_request.name,
            price=list(plan_request.currency_options.values())[0],  # Use first currency as base price
            stripe_price_id=base_product["price_id"],
            base_currency=list(plan_request.currency_options.keys())[0],
            currency_options=plan_request.currency_options,
            billing_cycle=plan_request.billing_cycle,
            billing_cycle_type=plan_request.billing_cycle_type,
            billing_anchor_day=plan_request.billing_anchor_day,
            features=plan_request.features,
            description=plan_request.description,
            metered_products=[],  # Empty list since no metered billing
            discount_percentage=plan_request.discount_percentage,
            original_price=plan_request.original_price,
            discount_label=plan_request.discount_label,
            assigned_company_ids=plan_request.assigned_company_ids,
            created_at=datetime.now(),
            updated_at=datetime.now(),
            is_default=plan_request.is_default,
            is_active=True
        )
        
        # Store in Firestore
        plan_data = plan.model_dump()
        await add_document(settings.PLAN_COLLECTION, plan_id, plan_data)
        return plan_data
    
    async def get_plan(self, plan_id: str) -> Optional[Plan]:
        """Get a plan from Firestore"""
        return await get_document_by_id(settings.PLAN_COLLECTION, plan_id, Plan)
    
    async def update_plan(self, plan_id: str, updates: Dict[str, Any]) -> bool:
        """Update a plan in Firestore"""
        updates["updated_at"] = datetime.now().isoformat()
        return await update_document(settings.PLAN_COLLECTION, plan_id, updates)

stripe_plan_service = StripePlanService() 