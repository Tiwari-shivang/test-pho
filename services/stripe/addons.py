import logging
import stripe
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional
from pydantic import BaseModel
from config.config import settings

from services.stripe.subscription import subscription_service
from services.stripe.customer import StripeCustomerService
from services.stripe.plan_service import stripe_plan_service
from utils.billing_utils import BillingUtils
from models.phone_number import PhoneNumber
from services.firestore_service import get_document_by_id, update_document
from models.subscription import Subscription
from models.stripe import Plan, Addon, AddonType, PlanFeatures, SubscriptionStatus

logger = logging.getLogger(__name__)

class PhoneNumberIntermediateRequest(BaseModel):
    subscription_id: str
    phone_number: str
    is_import: Optional[bool] = False
    twilio_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    vapi_private_key: Optional[str] = None

class AddonService:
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
    
    async def purchase_phone_number_with_stripe(self, request: PhoneNumberIntermediateRequest) -> Dict[str, Any]:
        """
        Purchase a phone number with immediate Stripe payment and proration
        """
        try:
            if not self.enabled:
                raise ValueError("Stripe integration is disabled")
            
            if not request.subscription_id:
                raise ValueError("Subscription ID is required")
            
            if not request.phone_number:
                raise ValueError("Phone number is required")
            
            db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, request.subscription_id, Subscription)
            if not db_subscription:
                raise ValueError("Subscription not found")
            
            if db_subscription.status != SubscriptionStatus.ACTIVE:
                raise ValueError("Subscription must be active to add phone numbers")
            
            # Get plan details
            plan = await stripe_plan_service.get_plan(db_subscription.plan_id)
            if not plan:
                raise ValueError("Plan not found")
            
            # Check if phone number already exists
            # if db_subscription.addons:
            #     existing_phone = any(
            #         addon.phone_number == request.phone_number 
            #         for addon in db_subscription.addons
            #         if addon.type == AddonType.PHONE_NUMBER
            #     )
            #     if existing_phone:
            #         raise ValueError("Phone number already exists in subscription")
            
            # Get the currency from the subscription or plan
            currency = db_subscription.currency or plan.base_currency or "usd"
            currency_lower = currency.lower()
            
            # Get the monthly cost for the phone number addon
            monthly_cost = plan.features.extra_phone_number_cost.get(currency_lower, 4.00)  # Default to $4.00 if not found
            
            current_time = datetime.now(timezone.utc)
            
            # Get billing cycle info
            current_period_end = db_subscription.current_period_end
            if isinstance(current_period_end, str):
                current_period_end = datetime.fromisoformat(current_period_end.replace('Z', '+00:00'))
            
            days_remaining = (current_period_end - current_time).days
            
            # Decision logic for first month charge:
            # - If more than 25 days remaining: charge full amount ($2.00)
            # - If 25 days or less: use proration rounded to $0.50 multiples
            if days_remaining > 25:
                first_month_charge = monthly_cost  # Full monthly cost
                charge_reason = "full month"
            else:
                # Calculate prorated amount
                days_in_cycle = 30
                proration_factor = max(0, days_remaining) / days_in_cycle
                prorated_amount = monthly_cost * proration_factor
                
                # Round to nearest $0.50 multiple
                first_month_charge = round(prorated_amount * 2) / 2  # Round to nearest 0.50
                first_month_charge = max(0.50, first_month_charge)  # Minimum charge $0.50
                charge_reason = f"prorated for {days_remaining} days (rounded to $0.50 multiple)"
            
            logger.info(f"Phone number billing: First month charge ${first_month_charge} ({charge_reason}), then ${monthly_cost}/month ongoing")
            
            # Create Stripe invoice item for immediate payment
            stripe_customer_id = db_subscription.stripe_customer_id
            if not stripe_customer_id:
                raise ValueError("Customer has no Stripe ID")
                
            # Require payment method for immediate charge
            payment_methods = stripe.PaymentMethod.list(customer=stripe_customer_id, type='card')
            
            if not payment_methods.data:
                raise ValueError("No payment method found. Please add a payment method to your Stripe account before purchasing phone numbers.")
            
            # Get the customer's default payment method or use the first available one
            default_payment_method = None
            
            try:
                stripe_customer = stripe.Customer.retrieve(stripe_customer_id)
                if stripe_customer.invoice_settings and stripe_customer.invoice_settings.default_payment_method:
                    default_payment_method = stripe_customer.invoice_settings.default_payment_method
                else:
                    # Use the first available payment method
                    default_payment_method = payment_methods.data[0].id
            except Exception as e:
                logger.warning(f"Could not retrieve customer default payment method: {e}")
                default_payment_method = payment_methods.data[0].id
            
            if not default_payment_method:
                raise ValueError("No valid payment method found. Please add a payment method to your account.")

            try:
                # Create a product and price for the phone number addon
                product = stripe.Product.create(
                    name=f'Phone Number: {request.phone_number}',
                    metadata={
                        'phone_number': request.phone_number,
                        'type': 'phone_number_addon'
                    }
                )
                
                price = stripe.Price.create(
                    product=product.id,
                    unit_amount=int(monthly_cost * 100),  # Convert to cents
                    currency=currency_lower,
                    recurring={'interval': 'month'}
                )
                
                # Add subscription item to the main subscription
                # This will start charging from the next billing cycle
                subscription_item = stripe.SubscriptionItem.create(
                    subscription=db_subscription.stripe_subscription_id,
                    price=price.id,
                    quantity=1,
                    proration_behavior='none',  # Don't prorate into current period since we already charged separately
                    metadata={
                        'phone_number': request.phone_number,
                        'type': 'phone_number_addon'
                    }
                )
                
                logger.info(f"Added subscription item {subscription_item.id} for recurring monthly billing")
                
                # Create invoice for the first month (prorated charge)
                invoice = stripe.Invoice.create(
                    customer=stripe_customer_id,
                    description=f"Phone Number Add-on: {request.phone_number} - First Month",
                    collection_method='charge_automatically',
                    metadata={
                        'subscription_id': request.subscription_id,
                        'phone_number': request.phone_number,
                        'type': 'phone_number_addon_first_month'
                    },
                    automatic_tax={"enabled": True}
                )
                
                # Add the first month charge as an invoice item
                invoice_item = stripe.InvoiceItem.create(
                    customer=stripe_customer_id,
                    invoice=invoice.id,  # Attach to our specific invoice
                    amount=int(first_month_charge * 100),  # Stripe uses cents
                    currency=currency_lower,
                    description=f"Phone Number Add-on: {request.phone_number} - First month (${first_month_charge})",
                    metadata={
                        'subscription_id': request.subscription_id,
                        'phone_number': request.phone_number,
                        'type': 'phone_number_addon_first_month',
                        'monthly_cost': str(monthly_cost),
                        'days_remaining': str(days_remaining),
                        'billing_type': 'first_month_recurring',
                        'charge_reason': charge_reason
                    }
                )
                
                # Finalize and pay the invoice immediately
                finalized_invoice = stripe.Invoice.finalize_invoice(invoice.id)
                paid_invoice = stripe.Invoice.pay(finalized_invoice.id, payment_method=default_payment_method)
                
                logger.info(f"Created and paid invoice {paid_invoice.id} for phone number addon: ${first_month_charge}")
                
                # Provision the phone number (either buy new or import existing)
                if request.is_import:
                    success = await self._import_phone_number(
                        request.phone_number,
                        db_subscription.company_id,
                        request.subscription_id,
                        request.twilio_sid,
                        request.twilio_auth_token,
                        request.vapi_private_key,
                        product.id,
                        price.id
                    )
                else:
                    success = await self._provision_phone_number(
                        request.phone_number, 
                        db_subscription.company_id,
                        request.subscription_id,
                        request.vapi_private_key,
                        request.twilio_sid,
                        request.twilio_auth_token,
                        product.id,
                        price.id
                    )
                
                if not success:
                    # If we can't provision the phone number, we need to clean up Stripe
                    try:
                        stripe.SubscriptionItem.delete(subscription_item.id)
                        # Note: Can't delete a paid invoice, but we'll log it
                        logger.error(f"Phone number provisioning failed but invoice {paid_invoice.id} was already paid")
                    except Exception as cleanup_error:
                        logger.error(f"Failed to cleanup Stripe after provisioning error: {cleanup_error}")
                    raise ValueError("Phone number could not be provisioned after payment. Please contact support.")
                
                db_addons = db_subscription.addons
                if not db_addons:
                    db_addons = []

                db_addons.append({
                    "type": AddonType.PHONE_NUMBER,
                    "phone_number": request.phone_number,
                    "stripe_invoice_id": paid_invoice.id,
                    "stripe_subscription_item_id": subscription_item.id,
                    "monthly_amount": monthly_cost,
                    "first_month_charge": first_month_charge,
                    "payment_status": "recurring",
                    "billing_type": "recurring_monthly",
                    "currency": currency,
                    "payment_date": datetime.now(timezone.utc).isoformat()
                })
                
                await update_document(settings.SUBSCRIPTION_COLLECTION, request.subscription_id, {
                    'addons': db_addons,
                    'updated_at': datetime.now(timezone.utc).isoformat()
                })
                
                return {
                    "success": True,
                    "message": f"Phone number {request.phone_number} added to subscription successfully",
                    "first_month_charge": first_month_charge,
                    "monthly_recurring_charge": monthly_cost,
                    "payment_method": "invoice_payment_recurring",
                    "invoice_id": paid_invoice.id,
                    "subscription_item_id": subscription_item.id,
                    "phone_number": request.phone_number,
                    "currency": currency,
                    "note": f"You have been charged ${first_month_charge:.2f} for the remaining {days_remaining} days this month. Starting next billing cycle, this phone number will be charged ${monthly_cost:.2f}/month as part of your consolidated subscription."
                }
                    
            except stripe.error.StripeError as e:
                logger.error(f"Stripe payment failed: {e}")
                raise ValueError(f"Payment failed: {str(e)}. Phone numbers require immediate prepayment. Please check your payment method.")
                
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Error purchasing phone number: {e}")
            raise ValueError(str(e))

    async def remove_phone_number(self, subscription_id: str, phone_number_id: str) -> Dict[str, Any]:
        """
        Remove a phone number from subscription (no refund, billing continues until end of cycle)
        """
        try:
            subscription = subscription_service.get_subscription(subscription_id)
            if not subscription:
                raise ValueError("Subscription not found")
            
            db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
            if not db_subscription:
                raise ValueError("Subscription not found")
            
            # Find and remove the phone number addon
            if not db_subscription.addons:
                raise ValueError("Phone number not found")
            
            phone_addon = None
            updated_addons = []

            phone_number = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, phone_number_id, PhoneNumber)
            if not phone_number:
                raise ValueError("Phone number not found")
            
            for addon in db_subscription.addons:
                if addon.get("type") == AddonType.PHONE_NUMBER and addon.get("phone_number") == phone_number.phone_number:
                    phone_addon = addon
                else:
                    updated_addons.append(addon)
            
            if not phone_addon:
                raise ValueError("Phone number not found in subscription")
            
            # Cancel the Stripe subscription item if it exists
            if phone_addon.get('stripe_subscription_item_id'):
                try:
                    stripe.SubscriptionItem.delete(phone_addon['stripe_subscription_item_id'], proration_behavior='none')
                    logger.info(f"Cancelled Stripe subscription item {phone_addon['stripe_subscription_item_id']}")
                except Exception as e:
                    logger.warning(f"Failed to cancel Stripe subscription item: {e}")
            
            # Deactivate the phone number (remove from Twilio and VAPI)
            await self._deactivate_phone_number(phone_number_id, db_subscription.company_id)
            
            # Update subscription without the phone number
            await update_document(settings.SUBSCRIPTION_COLLECTION, db_subscription.id, {
                'addons': updated_addons,
                'updated_at': datetime.now(timezone.utc).isoformat()
            })
            
            # Note: We don't refund, billing continues until end of current cycle
            logger.info(f"Phone number {phone_number.phone_number} removed from subscription {subscription_id}")
            
            return {
                "success": True,
                "message": f"Phone number {phone_number.phone_number} removed from subscription",
                "note": "Billing continues until the end of current billing cycle"
            }
            
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Error removing phone number: {e}")
            raise ValueError(str(e))

    async def _import_phone_number(self, phone_number: str, company_id: str, subscription_id: str, twilio_sid: str, twilio_auth_token: str, vapi_private_key: str, product_id: str, price_id: str) -> bool:
        """
        Import an existing phone number (already owned by the user in Twilio)
        """
        try:
            import uuid
            import os
            from models.phone_number import PhoneNumber
            from services.twillio_service import twilio_get_phone_number, twilio_update_voice_url
            from services.vapi_service import create_phone_number
            from services.firestore_service import add_document
            from config.config import settings
            
            # Check if phone number is already in our database
            from services.firestore_service import get_documents
            filters = {"phone_number": phone_number}
            existing_numbers = await get_documents(settings.PHONE_NUMBER_COLLECTION, filters, PhoneNumber, 1)
            if existing_numbers:
                raise ValueError(f"Phone number {phone_number} is already in the system")
            
            # Verify the phone number exists in Twilio with the provided credentials
            twilio_result = twilio_get_phone_number(phone_number, twilio_sid, twilio_auth_token)
            if not twilio_result.get("success"):
                raise ValueError(f"Failed to verify phone number in Twilio: {twilio_result.get('error')}")
            
            # Set up URLs for webhooks
            voice_url = f"{os.getenv('DEPLOYED_URL')}/webhook/twilio/handler"
            sms_url = f"{os.getenv('DEPLOYED_URL')}/webhook/twilio/sms"
            
            # Create phone number in VAPI
            vapi_result = await create_phone_number(
                vapi_private_key, 
                phone_number, 
                twilio_sid,  # Use the imported Twilio credentials
                twilio_auth_token,
            )
            if not vapi_result:
                raise ValueError("Failed to create phone number in VAPI")
            
            vapi_data = vapi_result.model_dump()
            
            # Update Twilio voice URL (using the imported credentials)
            update_result = twilio_update_voice_url(
                phone_sid=twilio_result.get("sid"),
                voice_url=voice_url,
                twilio_sid=twilio_sid,
                twilio_auth_token=twilio_auth_token
            )
            if not update_result.get("success"):
                logger.warning(f"Failed to update Twilio voice URL: {update_result.get('error')}")
            
            # Create phone number record in database
            phone_number_record = PhoneNumber(
                id=vapi_data.get("id"),
                phone_number=phone_number,
                vapi_phone_number_id=vapi_data.get("id"),
                twilio_phone_sid=twilio_result.get("sid"),
                twilio_sid=twilio_sid,
                twilio_auth_token=twilio_auth_token,
                vapi_private_key=vapi_private_key,
                company_id=company_id,
                is_imported=True,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                product_id=product_id,
                price_id=price_id
            )
            
            # Save to database
            data = phone_number_record.model_dump(exclude={"id"})
            success = await add_document(settings.PHONE_NUMBER_COLLECTION, phone_number_record.id, data)
            if not success:
                raise ValueError("Failed to store phone number in database")
            
            logger.info(f"Successfully imported phone number {phone_number} for company {company_id}")
            return True
            
        except Exception as e:
            logger.error(f"Error importing phone number {phone_number}: {e}")
            return False

    async def _provision_phone_number(self, phone_number: str, company_id: str, subscription_id: str, vapi_private_key: str, twilio_sid: str, twilio_auth_token: str, product_id: str, price_id: str) -> bool:
        """
        Provision a new phone number with Twilio and VAPI
        """
        try:
            import uuid
            import os
            from models.phone_number import PhoneNumber
            from services.twillio_service import twilio_buy_phone_number, twilio_update_voice_url
            from services.vapi_service import create_phone_number
            from services.firestore_service import add_document
            from config.config import settings
            
            # Set up URLs for webhooks
            voice_url = f"{os.getenv('DEPLOYED_URL')}/webhook/twilio/handler"
            sms_url = f"{os.getenv('DEPLOYED_URL')}/webhook/twilio/sms"
            
            # Check if phone number is already purchased
            from services.firestore_service import get_documents
            filters = {"phone_number": phone_number}
            existing_numbers = await get_documents(settings.PHONE_NUMBER_COLLECTION, filters, PhoneNumber, 1)
            if existing_numbers:
                raise ValueError(f"Phone number {phone_number} is already purchased")
            
            # Buy phone number from Twilio
            twilio_result = twilio_buy_phone_number(phone_number, voice_url, sms_url)
            if not twilio_result.get("success"):
                raise ValueError(f"Failed to buy phone number from Twilio: {twilio_result.get('error')}")
            
            # Create phone number in VAPI
            vapi_result = await create_phone_number(
                vapi_private_key, 
                phone_number,
                twilio_sid,
                twilio_auth_token
            )
            if not vapi_result:
                raise ValueError("Failed to create phone number in VAPI")
            
            vapi_data = vapi_result.model_dump()
            
            # Update Twilio voice URL
            update_result = twilio_update_voice_url(
                phone_sid=twilio_result.get("sid"),
                voice_url=voice_url
            )
            if not update_result.get("success"):
                logger.warning(f"Failed to update Twilio voice URL: {update_result.get('error')}")
            
            # Create phone number record in database
            phone_number_record = PhoneNumber(
                id=vapi_data.get("id"),
                phone_number=phone_number,
                vapi_phone_number_id=vapi_data.get("id"),
                twilio_phone_sid=twilio_result.get("sid"),
                twilio_sid=twilio_sid,
                twilio_auth_token=twilio_auth_token,
                vapi_private_key=vapi_private_key,
                company_id=company_id,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                is_imported=False,
                product_id=product_id,
                price_id=price_id
            )
            
            # Save to database
            data = phone_number_record.model_dump(exclude={"id"})
            success = await add_document(settings.PHONE_NUMBER_COLLECTION, phone_number_record.id, data)
            if not success:
                raise ValueError("Failed to store phone number in database")
            
            logger.info(f"Successfully provisioned phone number {phone_number} for company {company_id}")
            return True
            
        except Exception as e:
            logger.error(f"Error provisioning phone number {phone_number}: {e}")
            return False

    async def _deactivate_phone_number(self, phone_number_id: str, company_id: str) -> bool:
        """
        Deactivate a phone number by removing it from Twilio and VAPI
        """
        try:
            from models.phone_number import PhoneNumber
            from services.twillio_service import twilio_delete_phone_number
            from services.vapi_service import vapi_delete_phone_number
            from services.firestore_service import get_documents, delete_document
            from config.config import settings
            from models.company import Company
            from services.firestore_service import get_document_by_id
            
            # Find the phone number record
            phone_number_record = await get_document_by_id(settings.PHONE_NUMBER_COLLECTION, phone_number_id, PhoneNumber)
            if not phone_number_record:
                raise ValueError("Phone number not found")
            
            # Get company for VAPI private key
            company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
            if not company:
                raise ValueError("Company not found")
            
            # Delete from Twilio
            if phone_number_record.twilio_phone_sid:
                twilio_result = twilio_delete_phone_number(phone_number_record.twilio_phone_sid)
                if not twilio_result.get("success"):
                    logger.warning(f"Failed to delete phone number from Twilio: {twilio_result.get('error')}")
            
            # Delete from VAPI
            if phone_number_record.vapi_phone_number_id:
                vapi_result = await vapi_delete_phone_number(
                    company.vapi_private_key, 
                    phone_number_record.vapi_phone_number_id
                )
                if not vapi_result:
                    logger.warning(f"Failed to delete phone number from VAPI")
            
            # Delete from database
            success = await delete_document(settings.PHONE_NUMBER_COLLECTION, phone_number_record.id)
            if not success:
                logger.warning(f"Failed to delete phone number from database")
                return False
            
            logger.info(f"Successfully deactivated phone number {phone_number_record.phone_number}")
            return True
            
        except Exception as e:
            logger.error(f"Error deactivating phone number {phone_number_record.phone_number}: {e}")
            return False

# Create a singleton instance
addon_service = AddonService() 