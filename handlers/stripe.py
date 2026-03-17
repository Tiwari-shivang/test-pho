import os
import time
import stripe
import asyncio
import logging
from pydantic import BaseModel
from google.cloud import firestore
from datetime import datetime, timezone, timedelta
from fastapi import Query, APIRouter, status, Request, Header
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
import uuid

from middleware.auth import jwt_required, verification_required

from models.response import APIResponse
from models.company import Company
from models.user import User
from models.phone_number import PhoneNumber
from models.transaction import Transaction

from services.firestore_service import add_document, get_documents, get_document_by_id, update_document, delete_document, get_document
from config.config import settings
from services.twillio_service import twilio_buy_phone_number, twilio_update_voice_url
from services.vapi_service import create_phone_number

stripe.api_key = os.getenv("STRIPE_PRIVATE_KEY")
endpoint_secret = os.getenv("STRIPE_WEBHOOK_SECRET")

router = APIRouter()
logger = logging.getLogger(__name__)

class BuyNumberRequest(BaseModel):
    phone_number: str

@router.get("/subscriptions", response_model=APIResponse)
@verification_required
async def get_subscriptions(request: Request):
    try:
        if not stripe.api_key:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Stripe API key not set"))
            )

        plans = {
            "Essential": {
                "monthly": os.getenv("STRIPE_ESSENTIAL_PRICE_BASE"),
                "minutes": os.getenv("STRIPE_ESSENTIAL_PRICE_MINUTES"),
                "sms": os.getenv("STRIPE_ESSENTIAL_PRICE_SMS"),
                "email": os.getenv("STRIPE_ESSENTIAL_PRICE_EMAIL"),
                "phone_number": os.getenv("STRIPE_PHONE_NUMBER_PRICE"),
            },
            "Growth": {
                "monthly": os.getenv("STRIPE_GROWTH_PRICE_BASE"),
                "minutes": os.getenv("STRIPE_GROWTH_PRICE_MINUTES"),
                "sms": os.getenv("STRIPE_GROWTH_PRICE_SMS"),
                "email": os.getenv("STRIPE_GROWTH_PRICE_EMAIL"),
                "phone_number": os.getenv("STRIPE_PHONE_NUMBER_PRICE"),
            },
            "Premium": {
                "monthly": os.getenv("STRIPE_PREMIUM_PRICE_BASE"),
                "minutes": os.getenv("STRIPE_PREMIUM_PRICE_MINUTES"),
                "sms": os.getenv("STRIPE_PREMIUM_PRICE_SMS"),
                "email": os.getenv("STRIPE_PREMIUM_PRICE_EMAIL"),
                "phone_number": os.getenv("STRIPE_PHONE_NUMBER_PRICE"),
            },
        }

        domain = os.getenv("DOMAIN")
        if not domain:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="DOMAIN environment variable is not set"))
            )
        urls = {}
        user = await get_document_by_id(
            collection=settings.USER_COLLECTION,
            doc_id=request.user_id,
            model=User
        )
        company = await get_document_by_id(
            collection=settings.COMPANY_COLLECTION,
            doc_id=request.company_id,
            model=Company
        )
        has_subscription = bool(company.stripe_customer_id)

        for plan_name, prices in plans.items():
            try:
                checkout_session = stripe.checkout.Session.create(
                    payment_method_types=["card", "amazon_pay", "paypal"],
                    line_items=[
                        {"price": prices["monthly"], "quantity" : 1},
                        {"price" : prices["minutes"]},
                        {"price" : prices["sms"]},
                        {"price" : prices["email"]},
                        {"price" : prices["phone_number"]}
                    ],
                    mode="subscription",
                    billing_address_collection="required",
                    success_url=f"https://{domain}/subscribe/success?session_id={{CHECKOUT_SESSION_ID}}",
                    cancel_url=f"https://{domain}/subscribe/cancel",
                    customer=company.stripe_customer_id if has_subscription else None,
                    customer_email=None if has_subscription else user.email,
                )
                urls[plan_name] = checkout_session.url
            except Exception as e:
                logger.error(f"Error creating checkout session for {plan_name}: {str(e)}")
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message=f"Failed to create checkout session for {plan_name}: {str(e)}"))
                )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=urls))
        )
    except Exception as e:
        logger.error(f"Error getting subscriptions: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to retrieve subscriptions"))
        )
    
@router.get("/phone_numbers/subscription", response_model=APIResponse)
@verification_required
async def get_phone_number_subscriptions(request: Request, data: BuyNumberRequest):
    try:
        if not stripe.api_key:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Stripe API key not set"))
            )

        domain = os.getenv("DOMAIN")
        if not domain:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="DOMAIN environment variable is not set"))
            )
        user = await get_document_by_id(
            collection=settings.USER_COLLECTION,
            doc_id=request.user_id,
            model=User
        )
        company = await get_document_by_id(
            collection=settings.COMPANY_COLLECTION,
            doc_id=request.company_id,
            model=Company
        )
        has_subscription = bool(company.stripe_customer_id)

        try:
            checkout_session = stripe.checkout.Session.create(
                payment_method_types=["card", "amazon_pay", "paypal"],
                line_items=[
                    {"price": os.getenv("STRIPE_PHONE_NUMBER_PRICE"), "quantity" : 1},
                ],
                mode="subscription",
                billing_address_collection="required",
                success_url=f"https://{domain}/subscribe/success?session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=f"https://{domain}/subscribe/cancel",
                # consent_collection={"terms_of_service": "required"},
                customer=company.stripe_customer_id if has_subscription else None,
                customer_email=None if has_subscription else user.email,
                metadata = {
                    "type" : "buy-phone-number",
                    "phone_number": data.phone_number,
                    "company_id": request.company_id
                }
            )
            url = checkout_session.url
        except Exception as e:
            logger.error(f"Error creating checkout session for {data.phone_number}: {str(e)}")
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message=f"Failed to create checkout session for phone number: {str(e)}"))
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={
                "url": url
            }))
        )
    except Exception as e:
        logger.error(f"Error getting subscriptions: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to retrieve subscriptions"))
        )

def read_subscription(subscription_id: str):
    try:
        return stripe.Subscription.retrieve(subscription_id)
    except stripe.error.StripeError as e:
        raise RuntimeError(f"Error retrieving subscription from Stripe API: {e}")

@router.post("/webhook")
async def stripe_webhook_handler(request: Request, stripe_signature: str = Header(None)):
    body = await request.body()

    try:
        event = stripe.Webhook.construct_event(
            payload=body,
            sig_header=stripe_signature,
            secret=endpoint_secret
        )
    except ValueError as e:
        logger.error(f"Invalid payload: {e}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message="Invalid payload"))
        )
    except stripe.error.SignatureVerificationError as e:
        logger.error(f"Invalid signature: {e}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=jsonable_encoder(APIResponse(success=False, message="Invalid signature"))
        )

    event_type = event.get("type")
    logger.info(f"Stripe event type: {event_type}")

    try:
        if event_type == "checkout.session.completed":
            await handle_session_completed(event["data"]["object"])
        elif event_type == "customer.subscription.created":
            await asyncio.sleep(3)
            await handle_subscription_created(event["data"]["object"])
        elif event_type == "customer.subscription_updated":
            await handle_subscription_updated(event["data"]["object"])
        elif event_type == "invoice.paid":
            await handle_invoice_paid(event["data"]["object"])
        elif event_type == "invoice.payment_failed":
            logger.warning(f"Payment failed: {event['data']['object']['id']}")
        else:
            logger.info(f"Unhandled event type: {event_type}")

    except Exception as e:
        logger.error(f"Error handling {event_type}: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Error processing webhook"))
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=jsonable_encoder(APIResponse(success=True, message="Webhook processed"))
    )

async def handle_session_completed(session):
    try:
        email = session.get("customer_details", {}).get("email")
        if not email:
            logger.error("Email missing in session")
            return

        user = await get_document(settings.USER_COLLECTION, "email", "==", email, User)
        if not user:
            logger.warning(f"No user found for email {email}")
            return

        company = await get_document_by_id(settings.COMPANY_COLLECTION, user.company, Company)
        if not company:
            logger.warning(f"No company found for ID {user.company}")
            return

        # Check if this is a phone number purchase
        metadata = session.get("metadata", {})
        if metadata.get("type") == "buy-phone-number":
            phone_number = metadata.get("phone_number")
            company_id = metadata.get("company_id")
            
            if not phone_number or not company_id:
                logger.error("Missing phone number or company ID in metadata")
                return
                
            # Process phone number purchase
            await process_phone_number_purchase(phone_number, company_id, session)
            return

        # Only update customer ID and basic session data
        # Leave subscription details to handle_subscription_created
        update_data = {
            "stripe_customer_id": session.get("customer"),
            "checkout_session_id": session.get("id"),
            "checkout_completed_at": datetime.now(timezone.utc),
            "subscription_status": "pending"
        }

        await update_document(settings.COMPANY_COLLECTION, company.id, update_data)
        logger.info(f"Updated company {company.id} with Stripe checkout session data")
    except Exception as e:
        logger.error(f"Error handling checkout session completion: {str(e)}")

async def process_phone_number_purchase(phone_number, company_id, session):
    """
    Process a phone number purchase after successful payment.
    """
    try:
        # Get company information
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            logger.error(f"Company not found for ID {company_id}")
            return
            
        # Set up voice URL for Twilio
        voice_url = f"{os.getenv('DEPLOYED_URL')}/webhook/twilio/handler"
        
        # Buy the phone number from Twilio
        twilio_result = twilio_buy_phone_number(phone_number=phone_number, voice_url=voice_url)
        if not twilio_result.get("success"):
            logger.error(f"Failed to buy phone number from Twilio: {twilio_result.get('error')}")
            return
            
        # Create phone number in VAPI
        vapi_result = await create_phone_number(
            os.getenv("VAPI_PRIVATE_KEY"), 
            phone_number, 
            os.getenv("TWILIO_ACCOUNT_SID"), 
            os.getenv("TWILIO_AUTH_TOKEN")
        )
        if not vapi_result:
            logger.error("Failed to create phone number in VAPI")
            return
            
        vapi_data = vapi_result.model_dump()
        
        # Create phone number record in database
        phone_number_record = PhoneNumber(
            id=str(uuid.uuid4()),
            phone_number=phone_number,
            vapi_phone_number_id=vapi_data.get("id"),
            twilio_phone_sid=twilio_result.get("sid"),
            company_id=company_id,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        
        # Update Twilio voice URL
        update_result = twilio_update_voice_url(
            phone_sid=twilio_result.get("sid"),
            voice_url=voice_url
        )
        if not update_result.get("success"):
            logger.error(f"Failed to update Twilio voice URL: {update_result.get('error')}")
            
        # Save to database
        data = phone_number_record.model_dump(exclude={"id"})
        success = await add_document(settings.PHONE_NUMBER_COLLECTION, phone_number_record.id, data)
        if not success:
            logger.error("Failed to store phone number in database")
            return

        # Create transaction record for phone number purchase
        transaction = Transaction(
            id=str(uuid.uuid4()),
            company_id=company_id,
            invoice_id=session.get("id"),
            amount_paid=float(session.get("amount_total", 0)) / 100,  # Convert from cents
            currency=session.get("currency", "usd"),
            payment_date=datetime.now(timezone.utc),
            transaction_type="phone_number",
            status="success",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        
        # Store transaction in Firestore
        transaction_data = transaction.model_dump(exclude={"id"})
        await add_document(settings.TRANSACTION_COLLECTION, transaction.id, transaction_data)
            
        logger.info(f"Successfully processed phone number purchase for {phone_number}")
    except Exception as e:
        logger.error(f"Error processing phone number purchase: {str(e)}")

async def handle_subscription_created(subscription):
    try:
        customer_id = subscription.get("customer")
        if not customer_id:
            logger.warning("Customer ID missing in subscription")
            return

        company = await get_document(settings.COMPANY_COLLECTION, "stripe_customer_id", "==", customer_id, Company)
        if not company:
            logger.warning(f"Company not found for customer {customer_id}")
            return

        plan = None
        minutes_left =  0
        sms_left =   0
        emails_left = 0
        metered_items = {}
        
        for item in subscription["items"]["data"]:
            price_id = item["price"]["id"]
            
            # Check for base subscription plans
            if price_id == os.getenv("STRIPE_ESSENTIAL_PRICE_BASE"):
                plan = "Essential"
                minutes_left = 100
                sms_left = 100
                emails_left = 100
            elif price_id == os.getenv("STRIPE_GROWTH_PRICE_BASE"):
                plan = "Growth"
                minutes_left =  250
                sms_left =  250
                emails_left = 250
            elif price_id == os.getenv("STRIPE_PREMIUM_PRICE_BASE"):
                plan = "Premium"
                minutes_left =  700
                sms_left =  700
                emails_left = 700
            
            # Track metered components
            if price_id in [os.getenv("STRIPE_ESSENTIAL_PRICE_MINUTES"), 
                           os.getenv("STRIPE_GROWTH_PRICE_MINUTES"),
                           os.getenv("STRIPE_PREMIUM_PRICE_MINUTES")]:
                metered_items["minutes"] = item["id"]
            
            elif price_id in [os.getenv("STRIPE_ESSENTIAL_PRICE_SMS"),
                             os.getenv("STRIPE_GROWTH_PRICE_SMS"),
                             os.getenv("STRIPE_PREMIUM_PRICE_SMS")]:
                metered_items["sms"] = item["id"]
            
            elif price_id in [os.getenv("STRIPE_ESSENTIAL_PRICE_EMAIL"),
                             os.getenv("STRIPE_GROWTH_PRICE_EMAIL"),
                             os.getenv("STRIPE_PREMIUM_PRICE_EMAIL")]:
                metered_items["email"] = item["id"]
            
            elif price_id == os.getenv("STRIPE_PHONE_NUMBER_PRICE"):
                metered_items["phone_number"] = item["id"]

        # Focus on subscription-specific data
        update_data = {
            "subscription_plan": plan,
            "subscription_status": "active",  # Now confirmed
            "stripe_subscription_id": subscription["id"],
            "metered_components": {
                "minutes": metered_items.get("minutes"),
                "sms": metered_items.get("sms"),
                "email": metered_items.get("email"),
            },
            "subscription_created_at": datetime.fromtimestamp(subscription.get("created", int(datetime.now().timestamp())), timezone.utc),
            "subscription_updated_at": datetime.now(timezone.utc),
            "current_period_start": datetime.fromtimestamp(subscription.get("billing_cycle_anchor", int(datetime.now().timestamp())), timezone.utc),
            "current_period_end": datetime.fromtimestamp(subscription.get("billing_cycle_anchor", int(datetime.now().timestamp())), timezone.utc),
            "minutes_used": 0,
            "sms_sent": 0,
            "emails_sent": 0,
            "minutes_left": minutes_left,
            "sms_left": sms_left,
            "emails_left" : emails_left,
        }

        await update_document(settings.COMPANY_COLLECTION, company.id, update_data)
        logger.info(f"Updated company {company.id} with subscription data")
    except Exception as e:
        logger.error(f"Error handling subscription creation: {str(e)}")

async def record_phone_number_usage(company_id: str):
    """
    Record the total number of active phone numbers for a company.
    """
    try:
        # Get all active phone numbers for the company
        filters = {
            "company_id": company_id,
            "status": "active"  # Assuming we track phone number status
        }
        phone_numbers = await get_documents(settings.PHONE_NUMBER_COLLECTION, filters, PhoneNumber)
        
        # Get company to access Stripe customer ID
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company or not company.stripe_customer_id:
            logger.error(f"Company or Stripe customer ID not found for company {company_id}")
            return False
            
        # Record the usage in Stripe
        # success = await report_usage_handler(
        #     identifier=company.stripe_customer_id,
        #     event_name="additional_phone_number",
        #     quantity=len(phone_numbers)
        # )
        
        # if success:
        #     logger.info(f"Successfully recorded phone number usage for company {company_id}: {len(phone_numbers)} numbers")
        #     return True
        return True
    except Exception as e:
        logger.error(f"Error recording phone number usage: {str(e)}")
        return False

async def handle_invoice_paid(invoice):
    try:
        customer_id = invoice.get("customer")
        subscription_id = invoice.get("subscription")
        
        if not customer_id or not subscription_id:
            logger.warning("Missing customer or subscription ID in invoice")
            return
            
        company = await get_document(settings.COMPANY_COLLECTION, "stripe_customer_id", "==", customer_id, Company)
        if not company:
            logger.warning(f"Company not found for customer {customer_id}")
            return
            
        # Update payment history
        payment_data = {
            "invoice_id": invoice.get("id"),
            "amount_paid": invoice.get("amount_paid") / 100,  # Convert from cents
            "currency": invoice.get("currency", "usd"),
            "payment_date": datetime.fromtimestamp(invoice.get("status_transitions", {}).get("paid_at") or invoice.get("created"), timezone.utc),
            "next_payment_date": datetime.fromtimestamp(invoice.get("next_payment_attempt", 0), timezone.utc) if invoice.get("next_payment_attempt") else None
        }
        
        # Create transaction record
        transaction = Transaction(
            id=str(uuid.uuid4()),
            company_id=company.id,
            invoice_id=invoice.get("id"),
            amount_paid=invoice.get("amount_paid") / 100,  # Convert from cents
            currency=invoice.get("currency", "usd"),
            payment_date=datetime.fromtimestamp(invoice.get("status_transitions", {}).get("paid_at") or invoice.get("created"), timezone.utc),
            next_payment_date=datetime.fromtimestamp(invoice.get("next_payment_attempt", 0), timezone.utc) if invoice.get("next_payment_attempt") else None,
            subscription_id=subscription_id,
            transaction_type="subscription",
            status="success",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        
        # Store transaction in Firestore
        transaction_data = transaction.model_dump(exclude={"id"})
        await add_document(settings.TRANSACTION_COLLECTION, transaction.id, transaction_data)
        
        # Add to payment history array
        await update_document(settings.COMPANY_COLLECTION, company.id, {
            "payment_history": firestore.FieldValue.arrayUnion(payment_data),
            "last_payment": payment_data,
            "subscription_status": "active"  # Ensure status is marked as active after payment
        })
        
        # Record phone number usage after successful payment
        # await record_phone_number_usage(company.id)
        
        logger.info(f"Recorded payment for company {company.id}, invoice {invoice.get('id')}")
    except Exception as e:
        logger.error(f"Error handling invoice payment: {str(e)}")

async def handle_subscription_updated(subscription):
    try:
        customer_id = subscription.get("customer")
        if not customer_id:
            logger.warning("Customer ID missing in subscription")
            return

        company = await get_document(settings.COMPANY_COLLECTION, "stripe_customer_id", "==", customer_id, Company)
        if not company:
            logger.warning(f"Company not found for customer {customer_id}")
            return

        # Check if this is a phone number purchase
        metadata = subscription.get("metadata", {})
        if 'type' in metadata and metadata.get("type") == "buy-phone-number":
            phone_number = metadata.get("phone_number")
            company_id = metadata.get("company_id")
            
            if not phone_number or not company_id:
                logger.error("Missing phone number or company ID in metadata")
                return
                
            # Process phone number purchase
            await process_phone_number_purchase(phone_number, company_id, subscription)
            return

        # Check subscription status
        status = subscription.get("status")
        if status in ["paused", "canceled"]:
            update_data = {
                "subscription_status": status
            }
            await update_document(settings.COMPANY_COLLECTION, company.id, update_data)
            logger.info(f"Updated company {company.id} subscription status to {status}")

    except Exception as e:
        logger.error(f"Error handling subscription update: {str(e)}")

async def report_usage_handler(identifier: str, event_name: str, quantity: float):
    try:
        stripe.billing.MeterEvent.create(
            event_name=event_name,
            payload={
                "stripe_customer_id": identifier,
                "value": int(quantity)
            },
            timestamp=int(datetime.now(tz=None).timestamp())
        )
        logger.info(f"New Usage created for {identifier} for event{event_name} with quantity {quantity}")
        return True
    except Exception as e:
        logger.error(f"Failed updating usage in stripe: {str(e)}")
        return False

