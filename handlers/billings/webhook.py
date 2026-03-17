from fastapi import APIRouter, HTTPException, Request
from models.stripe import SubscriptionStatus, BillingCycleType, Plan
from models.subscription import Subscription
from models.usage import UsageType
from services.stripe.subscription import subscription_service
from services.firestore_service import add_document, update_document, get_document_by_id, get_document

from models.company import Company
from models.invoice import Invoice

import logging
from datetime import datetime
from typing import Dict, Any

import stripe
from config.config import settings

router = APIRouter()
logger = logging.getLogger(__name__)

@router.post("")
async def handle_checkout_webhook(request: Request):
    """Handle Stripe checkout webhooks"""
    try:
        payload = await request.body()
        sig_header = request.headers.get("stripe-signature")
        
        try:
            event = stripe.Webhook.construct_event(
                payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid payload")
        except stripe.error.SignatureVerificationError:
            raise HTTPException(status_code=400, detail="Invalid signature")
        
        # Handle the event
        if event["type"] == "checkout.session.completed":
            await _handle_successful_checkout(event["data"]["object"])
        elif event["type"] == "customer.subscription.updated":
            await _handle_subscription_updated(event["data"]["object"])
        elif event["type"] == "customer.subscription.deleted":
            await _handle_subscription_cancelled(event["data"]["object"])
        elif event["type"] == "invoice.payment_succeeded":
            await _handle_invoice_payment_succeeded(event["data"]["object"])
        elif event["type"] == "invoice.payment_failed":
            await _handle_invoice_payment_failed(event["data"]["object"])
        elif event["type"] == "invoice.upcoming":
            await _handle_invoice_upcoming(event["data"]["object"])
        elif event["type"] == "invoice.paid":
            await _handle_invoice_paid(event["data"]["object"])
        else:
            logger.warning(f"Unhandled event type: {event['type']}")
        
        return {"success": True}
        
    except Exception as e:
        logger.error(f"Error handling checkout webhook: {e}")
        raise HTTPException(status_code=500, detail=str(e))

async def _handle_successful_checkout(session):
    """Handle successful checkout completion"""
    try:
        # Get the subscription from Stripe
        stripe_subscription = subscription_service.get_subscription(session['subscription'])
        if not stripe_subscription:
            logger.error(f"Subscription not found: {session['subscription']}")
            return
        
        # Get company info from metadata
        metadata = session.get('metadata', {})
        company_id = metadata.get('company_id')
        plan_id = metadata.get('plan_id')
        user_id = metadata.get('user_id')
        
        if not plan_id:
            logger.error("No plan_id in checkout session metadata")
            return
            
        if not company_id:
            logger.error("No company_id in checkout session metadata")
            return
        
        # Get company from database
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            logger.error(f"Company not found: {company_id}")
            return
        
        # Update company with Stripe customer ID and subscription info
        stripe_customer_id = session['customer']
        await update_document(settings.COMPANY_COLLECTION, company_id, {
            "stripe_subscription_id": stripe_subscription['id'],
            "subscription_status": "active",
            "subscription_plan": plan_id
        })
        
        # Create subscription in our database
        subscription_id = stripe_subscription['id']
        
        # Parse addons from metadata if any
        addons = []
        if metadata.get('addons'):
            try:
                addons = eval(metadata['addons'])  # Safe since it's our own data
            except:
                addons = []
        
        # Determine billing cycle type
        billing_cycle_anchor = None
        billing_cycle_type = BillingCycleType.ANNIVERSARY
        billing_anchor_day = None
        # next_billing_date = datetime.fromtimestamp(stripe_subscription['current_period_end'])
        
        if 'billing_cycle_anchor' in stripe_subscription and stripe_subscription['billing_cycle_anchor']:
            billing_cycle_anchor = datetime.fromtimestamp(stripe_subscription['billing_cycle_anchor'])
            start_date = datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_start'])
            
            # If billing cycle anchor is different from start date, it's likely monthly anchor
            if billing_cycle_anchor.day != start_date.day:
                billing_cycle_type = BillingCycleType.MONTHLY_ANCHOR
                billing_anchor_day = billing_cycle_anchor.day
        
        subscription = Subscription(
            id=subscription_id,
            company_id=company_id,
            billing_email=company.billing_email,
            stripe_customer_id=stripe_customer_id,
            plan_id=plan_id,
            currency=stripe_subscription['currency'].lower() if stripe_subscription['currency'] else "usd",
            stripe_subscription_id=subscription_id,
            status=SubscriptionStatus.ACTIVE,
            current_period_start=datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_start']),
            current_period_end=datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_end']),
            billing_cycle_type=billing_cycle_type,
            billing_anchor_day=billing_anchor_day,
            next_billing_date=datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_end']),
            billing_cycle_anchor=billing_cycle_anchor,
            addons=addons,
            created_at=datetime.now(),
            updated_at=datetime.now()
        )
        
        await add_document(settings.SUBSCRIPTION_COLLECTION, subscription.id, subscription.model_dump())
        
        logger.info(f"Subscription created in database: {subscription_id}")
        
    except Exception as e:
        logger.error(f"Error handling checkout completed: {e}")
        return

async def _handle_subscription_updated(stripe_subscription):
    """Handle subscription updates"""
    try:
        subscription_id = stripe_subscription['id']
        subscription = subscription_service.get_subscription(subscription_id)
        
        if subscription:
            # Update subscription status
            status_map = {
                'active': SubscriptionStatus.ACTIVE,
                'past_due': SubscriptionStatus.ACTIVE,  # Keep as active for now
                'canceled': SubscriptionStatus.CANCELLED,
                'incomplete': SubscriptionStatus.PENDING,
                'incomplete_expired': SubscriptionStatus.CANCELLED,
                'trialing': SubscriptionStatus.ACTIVE,
                'unpaid': SubscriptionStatus.PAUSED
            }

            if stripe_subscription['pause_collection'] is not None and stripe_subscription['pause_collection']['behavior'] == 'void':
                new_status = SubscriptionStatus.PAUSED
            else:
                new_status = status_map.get(stripe_subscription['status'], SubscriptionStatus.ACTIVE)
            
            # Update subscription in our database
            updates = {
                "status": new_status,
                "updated_at": datetime.now().isoformat()
            }
            
            # Handle cancel_at_period_end tracking
            if stripe_subscription.get('cancel_at_period_end'):
                updates["cancel_at_period_end"] = True
                updates["cancel_at"] = datetime.fromtimestamp(stripe_subscription['items'].get('data')[0].get('current_period_end')).isoformat()
                logger.info(f"Subscription {subscription_id} scheduled for cancellation at period end")
            else:
                updates["cancel_at_period_end"] = False
                updates["cancel_at"] = None
                if stripe_subscription.get('status') == 'active':
                    logger.info(f"Subscription {subscription_id} cancellation was reversed")
            
            # Update billing periods if they changed
            if stripe_subscription.get('items') and stripe_subscription['items'].get('data'):
                stripe_item = stripe_subscription['items']['data'][0]
                updates["current_period_start"] = datetime.fromtimestamp(stripe_item['current_period_start']).isoformat()
                updates["current_period_end"] = datetime.fromtimestamp(stripe_item['current_period_end']).isoformat()
                updates["next_billing_date"] = datetime.fromtimestamp(stripe_item['current_period_end']).isoformat()
                
                # Update billing cycle anchor if present
                if stripe_subscription.get('billing_cycle_anchor'):
                    updates["billing_cycle_anchor"] = datetime.fromtimestamp(stripe_subscription['billing_cycle_anchor']).isoformat()
            
            await update_document(settings.SUBSCRIPTION_COLLECTION, subscription_id, updates)

            db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
            if not db_subscription:
                logger.error(f"Subscription not found: {subscription_id}")
                return
            
            # Also update company record
            company_updates = {
                "subscription_status": new_status.value if hasattr(new_status, 'value') else str(new_status),
                "subscription_updated_at": datetime.now(),
            }
            
            # Update company billing periods as well
            if stripe_subscription.get('items') and stripe_subscription['items'].get('data'):
                stripe_item = stripe_subscription['items']['data'][0]
                company_updates["current_period_start"] = datetime.fromtimestamp(stripe_item['current_period_start'])
                company_updates["current_period_end"] = datetime.fromtimestamp(stripe_item['current_period_end'])
            
            await update_document(settings.COMPANY_COLLECTION, db_subscription.company_id, company_updates)
            
            logger.info(f"Subscription and company updated: {subscription_id}")
        
    except Exception as e:
        logger.error(f"Error handling subscription update: {e}")
        return

async def _handle_subscription_cancelled(stripe_subscription):
    """Handle subscription cancellation"""
    try:
        subscription_id = stripe_subscription['id']
        
        # Get subscription to find company
        subscription = subscription_service.get_subscription(subscription_id)
        
        db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
        if not db_subscription:
            logger.error(f"Subscription not found: {subscription_id}")
            return
        
        # Update subscription status to cancelled
        updates = {
            "status": SubscriptionStatus.CANCELLED,
            "updated_at": datetime.now().isoformat(),
            "cancel_at_period_end": False,  # Reset since it's now actually cancelled
            "cancel_at": None
        }
        
        # If the subscription was cancelled at period end, record the actual cancellation date
        if stripe_subscription.get('canceled_at'):
            updates["cancelled_at"] = datetime.fromtimestamp(stripe_subscription['canceled_at']).isoformat()
        
        await update_document(settings.SUBSCRIPTION_COLLECTION, subscription_id, updates)
        
        # Also update company record
        company_updates = {
            "subscription_status": "cancelled",
            "subscription_updated_at": datetime.now()
        }
        
        await update_document(settings.COMPANY_COLLECTION, db_subscription.company_id, company_updates)
        
        logger.info(f"Subscription and company cancelled: {subscription_id} for company: {db_subscription.company_id}")
        
    except Exception as e:
        logger.error(f"Error handling subscription cancellation: {e}")
        return



async def _handle_subscription_created(subscription):
    """Handle subscription creation"""
    try:
        logger.info(f"Subscription {subscription['id']} created for customer {subscription['customer']}")
        return
    except Exception as e:
        logger.error(f"Error handling subscription creation: {e}")
        return

async def _handle_invoice_payment_succeeded(invoice):
    """Handle successful invoice payment"""
    try:
        logger.info(f"Invoice {invoice['id']} payment succeeded")
        await _store_invoice(invoice)
        return
    except Exception as e:
        logger.error(f"Error handling invoice payment success: {e}")
        return
    
async def _handle_invoice_payment_failed(invoice):
    """Handle failed invoice payment"""
    try:
        logger.warning(f"Invoice {invoice['id']} payment failed")
        await _store_invoice(invoice)
    except Exception as e:
        logger.error(f"Error handling invoice payment failure: {e}")
        return
async def _handle_invoice_paid(invoice):
    """Handle invoice paid"""
    try:
        logger.info(f"Invoice {invoice['id']} paid")
        await _store_invoice(invoice)
    except Exception as e:
        logger.error(f"Error handling invoice paid: {e}")
        return 
def _convert_stripe_amount_to_decimal(amount: int, currency: str) -> float:
    """Convert Stripe amount to decimal based on currency"""
    # Zero-decimal currencies (no cents/fractional units)
    zero_decimal_currencies = {
        'bif', 'clp', 'djf', 'gnf', 'jpy', 'kmf', 'krw', 'mga', 'pyg', 'rwf', 'ugx', 'vnd', 'vuv', 'xaf', 'xof', 'xpf'
    }
    
    # Three-decimal currencies (1000 fractional units = 1 major unit)
    three_decimal_currencies = {
        'bhd', 'jod', 'kwd', 'omr', 'tnd'
    }
    
    currency_lower = currency.lower()
    
    if currency_lower in zero_decimal_currencies:
        # No decimal places
        return float(amount)
    elif currency_lower in three_decimal_currencies:
        # Three decimal places
        return amount / 1000.0
    else:
        # Most currencies have 2 decimal places (cents)
        return amount / 100.0

async def _store_invoice(invoice):
    """Store invoice in database"""
    try:
        invoice_id = invoice['id']
        customer_id = invoice['customer']
        
        # Get company from customer ID
        company = await get_document(settings.COMPANY_COLLECTION, "stripe_customer_id", "==", customer_id, Company)
        if not company:
            logger.error(f"Company not found for customer: {customer_id}")
            return
        
        # Extract subscription ID if it's a subscription invoice
        subscription_id = None
        if invoice.get('parent') and invoice['parent'].get('type') == 'subscription_details':
            subscription_id = invoice['parent']['subscription_details']['subscription']
        
        # Convert amount based on currency
        amount = _convert_stripe_amount_to_decimal(invoice['amount_paid'], invoice['currency'])
        
        # Check if invoice already exists
        existing_invoice = await get_document_by_id(settings.INVOICE_COLLECTION, invoice_id, Invoice)
        if existing_invoice:
            # Update existing invoice
            await update_document(settings.INVOICE_COLLECTION, invoice_id, {
                "status": invoice['status'],
                "amount": amount,
                "updated_at": datetime.now()
            })
            logger.info(f"Updated existing invoice: {invoice_id}")
            return
        
        # Create new invoice
        invoice_data = Invoice(
            id=invoice_id,
            company_id=company.id,
            subscription_id=subscription_id or "",
            customer_id=customer_id,
            amount=amount,
            status=invoice['status'],
            currency=invoice['currency'],
            hosted_invoice_url=invoice['hosted_invoice_url'],
            invoice_pdf=invoice['invoice_pdf'],
            created_at=datetime.fromtimestamp(invoice['created']),
            updated_at=datetime.now()
        )
        
        await add_document(settings.INVOICE_COLLECTION, invoice_id, invoice_data.model_dump())
        logger.info(f"Stored invoice: {invoice_id} for company: {company.id} - Amount: {amount} {invoice['currency'].upper()}")
        
    except Exception as e:
        logger.error(f"Error storing invoice: {e}")

async def _handle_invoice_upcoming(invoice):
    """Handle upcoming invoice - Add overages to subscription invoices before finalization"""
    try:
        print("Processing invoice.upcoming event...")
        print(f"Invoice object type: {invoice.get('object')}")
        print(f"Invoice status: {invoice.get('status')}")
        
        # Check if this is a subscription invoice by looking at parent.subscription_details
        subscription_id = None
        if invoice.get('parent') and invoice['parent'].get('type') == 'subscription_details':
            subscription_details = invoice['parent'].get('subscription_details', {})
            subscription_id = subscription_details.get('subscription')
        
        if not subscription_id:
            logger.info(f"Invoice is not a subscription invoice, skipping overage check")
            return
        
        customer_id = invoice['customer']
        logger.info(f"Processing subscription invoice for customer {customer_id}, subscription {subscription_id}")
        
        # Get company from customer ID
        company = await get_document(settings.COMPANY_COLLECTION, "stripe_customer_id", "==", customer_id, Company)
        if not company:
            logger.error(f"Company not found for customer: {customer_id}")
            return
        
        # Get our subscription record
        db_subscription = await get_document_by_id(settings.SUBSCRIPTION_COLLECTION, subscription_id, Subscription)
        if not db_subscription:
            logger.error(f"Subscription not found: {subscription_id}")
            return
        
        # Get plan details
        plan = await get_document_by_id(settings.PLAN_COLLECTION, db_subscription.plan_id, Plan)
        if not plan:
            logger.error(f"Plan not found: {db_subscription.plan_id}")
            return
        
        # Import the stripe service for overage calculations
        from services.stripe.invoice import stripe_service
        
        # Check if overages already exist in the invoice lines to prevent duplicates
        existing_overage_items = []
        if invoice.get('lines') and invoice['lines'].get('data'):
            for line in invoice['lines']['data']:
                description = line.get('description', '').lower()
                if 'overage' in description or 'usage' in description:
                    existing_overage_items.append(line['description'])
        
        # if existing_overage_items:
        #     logger.info(f"Overages already exist in invoice for company {company.name}:")
        #     for item in existing_overage_items:
        #         logger.info(f"  - {item}")
        #     logger.info("Skipping overage calculation to prevent duplicates")
        #     return
        
        # Get current billing period from the upcoming invoice
        period_start = datetime.fromtimestamp(invoice['period_start'])
        period_end = datetime.fromtimestamp(invoice['period_end'])
        
        logger.info(f"Checking overages for company {company.name} (ID: {company.id}) for period {period_start} to {period_end}")
        
        # Check each usage type for overages
        overage_items = []
        
        # Get subscription currency or fallback to USD
        currency = db_subscription.currency if hasattr(db_subscription, 'currency') else 'usd'
        
        # Check email usage
        email_overages = await stripe_service._check_usage_overage(
            company.id, db_subscription.id, UsageType.EMAIL, 
            plan.features.emails_included, 
            plan.features.overage_email_cost.get(currency, plan.features.overage_email_cost.get("usd", 0.0)),
            period_start, period_end
        )
        if email_overages:
            overage_items.extend(email_overages)
        
        # Check SMS usage  
        sms_overages = await stripe_service._check_usage_overage(
            company.id, db_subscription.id, UsageType.SMS,
            plan.features.sms_included, 
            plan.features.overage_sms_cost.get(currency, plan.features.overage_sms_cost.get("usd", 0.0)),
            period_start, period_end
        )
        if sms_overages:
            overage_items.extend(sms_overages)
        
        # Check minutes usage
        minutes_overages = await stripe_service._check_usage_overage(
            company.id, db_subscription.id, UsageType.MINUTE,
            plan.features.minutes_included, 
            plan.features.overage_minute_cost.get(currency, plan.features.overage_minute_cost.get("usd", 0.0)),
            period_start, period_end
        )
        if minutes_overages:
            overage_items.extend(minutes_overages)
        
        # Add overage items to the invoice if any exist
        if overage_items:
            try:
                total_overage_amount = sum(item.amount for item in overage_items)
                
                # Add invoice items for the customer (no invoice ID needed)
                # Stripe will automatically include these in the next invoice
                for item in overage_items:
                    stripe.InvoiceItem.create(
                        customer=customer_id,
                        unit_amount_decimal=str(item.unit_amount),  # e.g., "500.00"
                        quantity=item.quantity,
                        currency=invoice["currency"],
                        description=item.description
                    )
                    
                    logger.info(f"  - Added {item.description}: {item.quantity:,} units @ ${item.unit_amount:.4f} = ${item.amount:.2f}")
                
                logger.info(f"Added {len(overage_items)} overage items for customer {customer_id} (company {company.name}): ${total_overage_amount:.2f}")
                
            except Exception as e:
                logger.error(f"Error adding overage items for customer {customer_id}: {e}")
        else:
            logger.info(f"No overages found for company {company.name} (ID: {company.id})")
        
        return
        
    except Exception as e:
        logger.error(f"Error handling invoice upcoming: {e}")
        return