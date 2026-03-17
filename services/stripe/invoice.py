import stripe
from config.config import settings
from typing import Dict, Any, Optional, List
import logging
from datetime import datetime, timezone
from models.usage import UsageType
from models.company import Company
from models.subscription import Subscription
from models.stripe import Plan
from services.firestore_service import get_filtered_documents, get_document_by_id, get_sum_of_documents, add_document
from services.stripe.subscription import subscription_service

logger = logging.getLogger(__name__)

class InvoiceLineItem:
    """Represents a line item for an invoice"""
    def __init__(self, description: str, unit_amount: float, quantity: int = 1):
        self.description = description
        self.unit_amount = unit_amount  # Price per unit
        self.quantity = quantity  # Number of units
        self.amount = unit_amount * quantity  # Total amount

class StripeInvoiceService:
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

    async def check_and_bill_all_overages(self) -> Dict[str, Any]:
        """
        Check all companies for usage overages and create invoices for overages.
        This should be run periodically (e.g., daily) to monitor usage.
        """
        try:
            results = {
                "companies_checked": 0,
                "companies_with_overages": 0,
                "invoices_created": 0,
                "total_overage_amount": 0.0,
                "errors": []
            }
            
            # Get all companies with active subscriptions
            active_subscriptions = await get_filtered_documents(
                settings.SUBSCRIPTION_COLLECTION,
                filters=[
                    {
                        "field": "status",
                        "operator": "==",
                        "value": "active"
                    }
                ],
                model=Subscription
            )
            
            logger.info(f"Found {len(active_subscriptions)} active subscriptions to check")
            
            for subscription in active_subscriptions:
                try:
                    results["companies_checked"] += 1
                    
                    # Get company and plan details
                    company = await get_document_by_id(settings.COMPANY_COLLECTION, subscription.company_id, Company)
                    if not company:
                        results["errors"].append(f"Company not found: {subscription.company_id}")
                        continue
                    
                    plan = await get_document_by_id(settings.PLAN_COLLECTION, subscription.plan_id, Plan)
                    if not plan:
                        results["errors"].append(f"Plan not found: {subscription.plan_id}")
                        continue
                    
                    # Check for overages and create invoice if needed
                    overage_result = await self._check_and_create_overage_invoice(company, subscription, plan)
                    
                    if overage_result["has_overages"]:
                        results["companies_with_overages"] += 1
                        results["invoices_created"] += 1 if overage_result["invoice_created"] else 0
                        results["total_overage_amount"] += overage_result["total_amount"]
                        
                        logger.info(f"Created overage invoice for company {company.name}: ${overage_result['total_amount']:.2f}")
                    
                except Exception as e:
                    error_msg = f"Error checking company {subscription.company_id}: {str(e)}"
                    results["errors"].append(error_msg)
                    logger.error(error_msg)
            
            logger.info(f"Overage check completed: {results['companies_checked']} companies checked, "
                       f"{results['companies_with_overages']} with overages, "
                       f"{results['invoices_created']} invoices created, "
                       f"${results['total_overage_amount']:.2f} total overage amount")
            
            return results
            
        except Exception as e:
            logger.error(f"Error in check_and_bill_all_overages: {e}")
            raise

    async def _check_and_create_overage_invoice(self, company: Company, subscription: Subscription, plan: Plan) -> Dict[str, Any]:
        """
        Check a single company's usage and create an overage invoice if needed.
        """
        try:
            # Get current billing period from Stripe
            stripe_subscription = subscription_service.get_subscription(subscription.stripe_subscription_id)
            if not stripe_subscription:
                logger.error(f"Stripe subscription not found: {subscription.stripe_subscription_id}")
                return {"has_overages": False, "invoice_created": False, "total_amount": 0.0}
            
            # Get billing period dates
            period_start = datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_start'], tz=timezone.utc)
            period_end = datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_end'], tz=timezone.utc)
            
            # Check each usage type for overages
            overage_items = []
            
            # Get subscription currency or fallback to USD
            currency = subscription.currency if hasattr(subscription, 'currency') else 'usd'
            
            # Check email usage
            email_overages = await self._check_usage_overage(
                company.id, subscription.id, UsageType.EMAIL, 
                plan.features.emails_included, 
                plan.features.overage_email_cost.get(currency, plan.features.overage_email_cost.get("usd", 0.0)),
                period_start, period_end
            )
            if email_overages:
                overage_items.extend(email_overages)
            
            # Check SMS usage  
            sms_overages = await self._check_usage_overage(
                company.id, subscription.id, UsageType.SMS,
                plan.features.sms_included, 
                plan.features.overage_sms_cost.get(currency, plan.features.overage_sms_cost.get("usd", 0.0)),
                period_start, period_end
            )
            if sms_overages:
                overage_items.extend(sms_overages)
            
            # Check minutes usage
            minutes_overages = await self._check_usage_overage(
                company.id, subscription.id, UsageType.MINUTE,
                plan.features.minutes_included, 
                plan.features.overage_minute_cost.get(currency, plan.features.overage_minute_cost.get("usd", 0.0)),
                period_start, period_end
            )
            if minutes_overages:
                overage_items.extend(minutes_overages)
            
            # Create invoice if there are overages
            if overage_items:
                total_amount = sum(item.amount for item in overage_items)
                
                # Create invoice description
                overage_types = [item.description.split()[0] for item in overage_items]
                description = f"Usage overages for {', '.join(overage_types)} - Billing period: {period_start.strftime('%Y-%m-%d')} to {period_end.strftime('%Y-%m-%d')}"
                
                # Create Stripe invoice
                invoice = await self._create_overage_invoice_stripe(company.stripe_customer_id, overage_items, description)
                
                # Store invoice in database
                # if invoice:
                #     await self._store_overage_invoice_in_db(company.id, subscription.id, invoice, total_amount)
                #     logger.info(f"Created overage invoice for company {company.name}: ${total_amount:.2f}")
                #     return {"has_overages": True, "invoice_created": True, "total_amount": total_amount}
                # else:
                #     logger.error(f"Failed to create Stripe invoice for company {company.id}")
                #     return {"has_overages": True, "invoice_created": False, "total_amount": total_amount}
            else:
                return {"has_overages": False, "invoice_created": False, "total_amount": 0.0}
                
        except Exception as e:
            logger.error(f"Error checking overage for company {company.id}: {e}")
            return {"has_overages": False, "invoice_created": False, "total_amount": 0.0}

    async def _check_usage_overage(self, company_id: str, subscription_id: str, usage_type: UsageType, 
                                 quota: int, overage_rate: float, period_start: datetime, period_end: datetime) -> List[InvoiceLineItem]:
        """
        Check if usage exceeds quota for a specific usage type and return overage line items.
        """
        try:
            # Get usage sum for the billing period
            usage_sum = await get_sum_of_documents(
                settings.USAGE_COLLECTION,
                "unit_used",
                filters=[
                    {"field": "company_id", "operator": "==", "value": company_id},
                    {"field": "subscription_id", "operator": "==", "value": subscription_id},
                    {"field": "type", "operator": "==", "value": usage_type.value},
                    {"field": "created_at", "operator": ">=", "value": period_start},
                    {"field": "created_at", "operator": "<=", "value": period_end}
                ]
            )
            
            # Calculate overage
            overage_amount = max(0, usage_sum - quota)
            
            if overage_amount > 0 and overage_rate > 0:
                total_cost = overage_amount * overage_rate
                
                # Create line item with proper quantity and unit price
                line_item = InvoiceLineItem(
                    description=f"{usage_type.value.capitalize()} overage",
                    unit_amount=overage_rate*100,
                    quantity=overage_amount
                )
                
                logger.info(f"Found {usage_type.value} overage for company {company_id}: "
                           f"{overage_amount:,} units @ ${overage_rate:.4f} each = ${total_cost:.2f}")
                
                return [line_item]
            
            return []
            
        except Exception as e:
            logger.error(f"Error checking {usage_type.value} overage for company {company_id}: {e}")
            return []

    async def _create_overage_invoice_stripe(self, customer_id: str, line_items: List[InvoiceLineItem], description: str) -> Optional[Dict[str, Any]]:
        """
        Create an overage invoice in Stripe.
        """
        if not self.stripe_enabled:
            logger.warning("Stripe integration disabled - creating local invoice only")
            return None
            
        try:
            # Create invoice items first
            for item in line_items:
                stripe.InvoiceItem.create(
                    customer=customer_id,
                    quantity=item.quantity,
                    unit_amount=int(item.unit_amount * 100),  # Convert to cents
                    currency='usd',
                    description=item.description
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

    async def _store_overage_invoice_in_db(self, company_id: str, subscription_id: str, 
                                         stripe_invoice: Dict[str, Any], amount: float):
        """
        Store the overage invoice in the database.
        """
        try:
            from models.invoice import Invoice
            
            invoice_data = Invoice(
                id=stripe_invoice['id'],
                company_id=company_id,
                subscription_id=subscription_id,
                customer_id=stripe_invoice['customer'],
                amount=amount,
                status=stripe_invoice['status'],
                currency=stripe_invoice['currency'],
                hosted_invoice_url=stripe_invoice['hosted_invoice_url'],
                invoice_pdf=stripe_invoice['invoice_pdf'],
                created_at=datetime.fromtimestamp(stripe_invoice['created']),
                updated_at=datetime.now()
            )
            
            await add_document(settings.INVOICE_COLLECTION, stripe_invoice['id'], invoice_data.model_dump())
            logger.info(f"Stored overage invoice: {stripe_invoice['id']} for company: {company_id}")
            
        except Exception as e:
            logger.error(f"Error storing overage invoice: {e}")

    async def get_company_usage_summary(self, company_id: str) -> Dict[str, Any]:
        """
        Get a summary of usage for a specific company in the current billing period.
        """
        try:
            # Get company and subscription
            company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
            if not company:
                raise Exception(f"Company not found: {company_id}")
            
            # Get active subscription
            subscriptions = await get_filtered_documents(
                settings.SUBSCRIPTION_COLLECTION,
                filters=[
                    {"field": "company_id", "operator": "==", "value": company_id},
                    {"field": "status", "operator": "==", "value": "active"}
                ],
                model=Subscription
            )
            
            if not subscriptions:
                raise Exception(f"No active subscription found for company: {company_id}")
            
            subscription = subscriptions[0]
            
            # Get plan
            plan = await get_document_by_id(settings.PLAN_COLLECTION, subscription.plan_id, Plan)
            if not plan:
                raise Exception(f"Plan not found: {subscription.plan_id}")
            
            # Get billing period
            stripe_subscription = subscription_service.get_subscription(subscription.stripe_subscription_id)
            if not stripe_subscription:
                raise Exception(f"Stripe subscription not found: {subscription.stripe_subscription_id}")
            
            period_start = datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_start'], tz=timezone.utc)
            period_end = datetime.fromtimestamp(stripe_subscription['items']['data'][0]['current_period_end'], tz=timezone.utc)
            
            # Get usage for each type
            usage_summary = {}
            
            # Get subscription currency or fallback to USD
            currency = subscription.currency if hasattr(subscription, 'currency') else 'usd'
            
            for usage_type in [UsageType.EMAIL, UsageType.SMS, UsageType.MINUTE]:
                usage_sum = await get_sum_of_documents(
                    settings.USAGE_COLLECTION,
                    "unit_used",
                    filters=[
                        {"field": "company_id", "operator": "==", "value": company_id},
                        {"field": "subscription_id", "operator": "==", "value": subscription.id},
                        {"field": "type", "operator": "==", "value": usage_type.value},
                        {"field": "created_at", "operator": ">=", "value": period_start},
                        {"field": "created_at", "operator": "<=", "value": period_end}
                    ]
                )
                
                # Get quota and overage rate
                if usage_type == UsageType.EMAIL:
                    quota = plan.features.emails_included
                    overage_rate = plan.features.overage_email_cost.get(currency, plan.features.overage_email_cost.get("usd", 0.0))
                elif usage_type == UsageType.SMS:
                    quota = plan.features.sms_included
                    overage_rate = plan.features.overage_sms_cost.get(currency, plan.features.overage_sms_cost.get("usd", 0.0))
                elif usage_type == UsageType.MINUTE:
                    quota = plan.features.minutes_included
                    overage_rate = plan.features.overage_minute_cost.get(currency, plan.features.overage_minute_cost.get("usd", 0.0))
                
                overage_amount = max(0, usage_sum - quota)
                overage_cost = overage_amount * overage_rate
                
                usage_summary[usage_type.value] = {
                    "usage": usage_sum,
                    "quota": quota,
                    "overage_amount": overage_amount,
                    "overage_rate": overage_rate,
                    "overage_cost": overage_cost,
                    "percentage_used": (usage_sum / quota * 100) if quota > 0 else 0
                }
            
            return {
                "company_id": company_id,
                "company_name": company.name,
                "subscription_id": subscription.id,
                "plan_name": plan.name,
                "billing_period": {
                    "start": period_start.isoformat(),
                    "end": period_end.isoformat()
                },
                "usage_summary": usage_summary,
                "total_overage_cost": sum(item["overage_cost"] for item in usage_summary.values())
            }
            
        except Exception as e:
            logger.error(f"Error getting usage summary for company {company_id}: {e}")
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
                # Handle both new structure and legacy dict format
                if isinstance(item, dict):
                    stripe.InvoiceItem.create(
                        customer=customer_id,
                        amount=int(item['total'] * 100),  # Convert to cents
                        currency='usd',
                        description=item['description']
                    )
                else:
                    # Assume it's an InvoiceLineItem object
                    stripe.InvoiceItem.create(
                        customer=customer_id,
                        quantity=item.quantity,
                        unit_amount=int(item.unit_amount * 100),  # Convert to cents
                        currency='usd',
                        description=item.description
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
                if hasattr(item, 'unit_amount') and hasattr(item, 'quantity'):
                    # New InvoiceLineItem object with quantity and unit_amount
                    stripe.InvoiceItem.create(
                        customer=customer_id,
                        quantity=item.quantity,
                        unit_amount=int(item.unit_amount * 100),  # Convert to cents
                        currency='usd',
                        description=item.description
                    )
                elif hasattr(item, 'amount'):
                    # Old InvoiceLineItem object with total amount
                    stripe.InvoiceItem.create(
                        customer=customer_id,
                        amount=int(item.amount * 100),  # Convert to cents
                        currency='usd',
                        description=item.description
                    )
                else:
                    # Dictionary format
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

stripe_service = StripeInvoiceService()
