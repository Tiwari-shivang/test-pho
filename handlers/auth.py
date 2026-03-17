import os
import uuid
import logging
from typing import Optional
import requests
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel, EmailStr
from fastapi import APIRouter, status, Request
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder

from models.company import Company
from models.user import User
from models.response import APIResponse
from models.otp import SignUpOTP, ResetPasswordOTP

from config.config import settings

from utils.sendgrid import send_mail
from utils.helper import generate_otp, hash_password, verify_password
from utils.jwt import generate_jwt_token

from middleware.auth import jwt_required

from services.firestore_service import add_document, get_document, delete_document, update_document, get_document_by_id, get_filtered_documents
from models.company_membership import CompanyMembership

logger = logging.getLogger(__name__)

router = APIRouter()

class SetPasswordRequest(BaseModel):
    password: str

class Login(BaseModel):
    email: EmailStr
    password: str

class SignUp(BaseModel):
    email: EmailStr
    password: str
    first_name: str
    last_name: str
    company_name: str
    phone_number: Optional[str] = None
    sent_notification: bool = False

class ResetPassword(BaseModel):
    email: EmailStr

class Verify(BaseModel):
    email: EmailStr
    otp: str

# OTP Constants
OTP_EXPIRY_MINUTES = 2
OTP_LENGTH = 6
MAX_RETRY_ATTEMPTS = 5

@router.post("/signup")
async def signup(data: SignUp):
    try:
        email = data.email.lower()

        user = await get_document(
            collection=settings.USER_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=User
        )
        
        if user and user.password != "":
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(
                    success=False, 
                    message="User with email already exist.",
                ))
            )

        
        # Check if the user has an active OTP that's not expired
        existing_otp = await get_document(
            collection=settings.OTP_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=SignUpOTP
        )

        current_time = datetime.now(timezone.utc)
        
        if existing_otp and (existing_otp.created_at + timedelta(minutes=OTP_EXPIRY_MINUTES)) > current_time:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(
                    success=False, 
                    message="Already OTP requested",
                ))
            )
        
        # Generate new OTP
        otp_code = generate_otp(length=6)

        if os.getenv("ENV") == "dev":
            otp_code = "111111"
        
        otp_id = str(uuid.uuid4())
        
        # Prepare OTP data
        otp_data = {
            "email": email,
            "code": otp_code,
            "password": data.password,
            "company_name": data.company_name,
            "sent_notification": data.sent_notification,
            "first_name": data.first_name,
            "phone_number": data.phone_number,
            "last_name": data.last_name,
            "created_at": datetime.now(timezone.utc),
            "retry_count": 0,
            "banned": False,
            "type": "signup"
        }
        
        # If there's an existing OTP, delete it
        if existing_otp:
            await delete_document(collection=settings.OTP_COLLECTION, doc_id=existing_otp.id)
        
        # Save new OTP
        success = await add_document(collection=settings.OTP_COLLECTION, doc_id=otp_id, data=otp_data)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to generate OTP"))
            )
        
        
        if os.getenv("ENV") == "prod":
            if not send_mail(
                email=email,
                subject='Signup to your AI-Receptionist account',
                content='Use the OTP below to signup securely.',
                otp=otp_code,
                otp_expires=f"{OTP_EXPIRY_MINUTES} minutes"
            ):
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed while signup"))
                )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                message=f"OTP sent to {email}. Please check your email.",
            ))
        )
        
    except Exception as e:
        logger.error(f"Error login user {data.email} : {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while signup"))
        )
    

@router.post("/reset-password")
async def reset_password(data: ResetPassword):
    try:
        email = data.email.lower()

        user = await get_document(
            collection=settings.USER_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=User
        )
        
        if not user:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(
                    success=False, 
                    message="User with email not found.",
                ))
            )

        
        # Check if the user has an active OTP that's not expired
        existing_otp = await get_filtered_documents(
            collection=settings.OTP_COLLECTION,
            filters=[
                {
                    "field": "type",
                    "operator": "==",
                    "value": "reset-password"
                },
                {
                    "field": "email",
                    "operator": "==",
                    "value": email
                }
            ],
            model=ResetPasswordOTP
        )

        current_time = datetime.now(timezone.utc)
        
        if existing_otp and (existing_otp[0].created_at + timedelta(minutes=OTP_EXPIRY_MINUTES)) > current_time:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(
                    success=False, 
                    message="Already OTP requested",
                ))
            )
        
        # Generate new OTP
        otp_code = generate_otp(length=6)

        if os.getenv("ENV") == "dev":
            otp_code = "111111"
        
        otp_id = str(uuid.uuid4())
        
        # Prepare OTP data
        otp_data = {
            "email": email,
            "code": otp_code,
            "created_at": datetime.now(timezone.utc),
            "retry_count": 0,
            "banned": False,
            "type": "reset-password"
        }
        
        # If there's an existing OTP, delete it
        if existing_otp and len(existing_otp) > 0:
            await delete_document(collection=settings.OTP_COLLECTION, doc_id=existing_otp[0].id)
        
        # Save new OTP
        success = await add_document(collection=settings.OTP_COLLECTION, doc_id=otp_id, data=otp_data)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to generate OTP"))
            )
        
        if os.getenv("ENV") == "prod":
            if not send_mail(
                email=email,
                subject='Reset Password to your AI-Receptionist account',
                content='Use the OTP below to reset your password securely.',
                otp=otp_code,
                button_text="Reset Password",
                button_url=f"https://{settings.DOMAIN}/forgot-password",
                otp_expires=f"{OTP_EXPIRY_MINUTES} minutes"
            ):
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed while resetting password"))
                )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                message=f"OTP sent to {email}. Please check your email.",
            ))
        )
        
    except Exception as e:
        logger.error(f"Error login user {data.email} : {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while resetting password"))
        )

@router.post("/verify-reset-password")
async def verify_reset_password(data: Verify):
    try:
        email = data.email.lower()
        provided_otp = data.otp

        otp_record = await get_filtered_documents(
            collection=settings.OTP_COLLECTION,
            model=ResetPasswordOTP,
            filters=[
                {
                    "field": "email",
                    "operator": "==",
                    "value": email
                },
                {
                    "field": "type",
                    "operator": "==",
                    "value": "reset-password"
                }
            ],
        )

        if not otp_record or len(otp_record) == 0:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="No OTP found for this email"))
            )

        if otp_record[0].banned:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Account temporarily locked due to too many failed attempts. Please contact support."))
            )

        if otp_record[0].code != provided_otp:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid OTP"))
            )

        await delete_document(collection=settings.OTP_COLLECTION, doc_id=otp_record[0].id)

        user = await get_document(
            collection=settings.USER_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=User
        )

        if not user:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        token = generate_jwt_token(user.id, settings.OWNER_ROLE, user.companies[0])
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=user.companies[0], model=Company)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                message="Password reset successful",
                data={"token": token, "status_onboarding" : company.status_onboarding, "status": company.status }
            ))
        )

    except Exception as e:
        logger.error(f"Error verifying reset password {data.email} : {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while verifying reset password"))
        )


@router.post("/verify")
async def verify(data: Verify):
    try:
        email = data.email.lower()
        provided_otp = data.otp
        
        # Fetch OTP from database
        otp_record = await get_document(
            collection=settings.OTP_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=SignUpOTP
        )
        
        # Check if OTP exists
        if not otp_record:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="No OTP found for this email"))
            )
        
        # Check OTP expiration
        current_time = datetime.now(timezone.utc)
        otp_time = otp_record.created_at
        
        # Convert to datetime if needed
        if isinstance(otp_time, str):
            otp_time = datetime.fromisoformat(otp_time.replace('Z', '+00:00'))
        
        expiry_time = otp_time + timedelta(minutes=OTP_EXPIRY_MINUTES)
        
        if current_time > expiry_time:
            # Delete expired OTP
            await delete_document(collection=settings.OTP_COLLECTION, doc_id=otp_record.id)
            
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="OTP has expired. Please request a new one."))
            )
        
        # Verify OTP
        if otp_record.code != provided_otp:
            # Increment retry count
            retry_count = otp_record.retry_count + 1
            banned = retry_count >= MAX_RETRY_ATTEMPTS
            
            # Update OTP record
            await update_document(
                collection=settings.OTP_COLLECTION,
                doc_id=otp_record.id,
                data={"retry_count": retry_count, "banned": banned}
            )
            
            if banned:
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content=jsonable_encoder(APIResponse(
                        success=False, 
                        message="Account temporarily locked due to too many failed attempts. Please contact support.",
                    ))
                )
            
            remaining_attempts = MAX_RETRY_ATTEMPTS - retry_count
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(
                    success=False, 
                    message=f"Invalid OTP. {remaining_attempts} attempts remaining.",
                ))
            )
        
        company_name = otp_record.company_name
        password = hash_password(otp_record.password)

        # OTP is valid - Delete the used OTP
        await delete_document(collection=settings.OTP_COLLECTION, doc_id=otp_record.id)
        
        # Check if user exists
        user = await get_document(
            collection=settings.USER_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=User
        )
        
        if user:
            token = generate_jwt_token(user.id, settings.OWNER_ROLE, user.companies[0])

            company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=user.companies[0], model=Company)
            
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=jsonable_encoder(APIResponse(
                    success=True, 
                    message="Login successful",
                    data={"token": token, "status_onboarding" : company.status_onboarding, "status": company.status }
                ))
            )
        else:
            # Create new user
            user_id = str(uuid.uuid4())
            new_user = {
                "id": user_id,
                "email": email,
                "created_at": datetime.now(timezone.utc),
                "blocked": False,
                "verified": True,
                "is_temporary_password": False,
                "is_admin": False,
                "password": password,
                "first_name": otp_record.first_name,
                "last_name": otp_record.last_name,
                "phone_number": otp_record.phone_number,
            }
            
            # Add user to database
            success = await add_document(collection=settings.USER_COLLECTION, doc_id=user_id, data=new_user)
            
            if not success:
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to create user"))
                )
            
            company_id = str(uuid.uuid4())
            
            new_company = {
                "name": company_name,
                "status" : "pending",
                "status_onboarding": "pending_onboarding",
                "vapi_public_key": settings.VAPI_PUBLIC_KEY,
                "vapi_private_key": settings.VAPI_PRIVATE_KEY,
                "subscription_status": "",
                "subscription_plan": "",
                "stripe_customer_id": "",
                "stripe_subscription_id": "",
                "created_at": datetime.now(),
                "minutes_used": 0,
                "sms_sent": 0,
                "emails_sent": 0,
                "minutes_left": 0,
                "sms_left": 0,
                "emails_left": 0,
                "email_enabled": otp_record.sent_notification, 
                "subscription_created_at": None,
                "subscription_updated_at": None,
                "owner_id": user_id,
                "billing_email": email
            }
            
            # Add company to database
            company_success = await add_document(collection=settings.COMPANY_COLLECTION, doc_id=company_id, data=new_company)
            
            if not company_success:
                # Log the error but don't fail the user creation
                logger.error(f"Failed to create company for user {user_id}")

            update_user = await update_document(settings.USER_COLLECTION, user_id, { "companies" : [company_id]})

            if not update_user:
                logger.error(f"Failed to update user: {user_id}, company_id : {company_id}")

            membership_id = str(uuid.uuid4())
            membership = await add_document(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, doc_id=membership_id, data={
                "company_id": company_id,
                "user_id": user_id,
                "role": settings.OWNER_ROLE,
                "created_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
                "id": membership_id
            })

            if not membership:
                logger.error(f"Failed to create membership for user {user_id}, company_id : {company_id}")

            # Generate token
            token = generate_jwt_token(user_id, settings.OWNER_ROLE, company_id)
            
            return JSONResponse(
                status_code=status.HTTP_201_CREATED,
                content=jsonable_encoder(APIResponse(
                    success=True, 
                    message="User created and logged in successfully",
                    data={"token": token, "status_onboarding" : new_company['status_onboarding'], "status": new_company["status"]}
                ))
            )
    except Exception as e:
        logger.error(f"Error verifying user {data.email} : {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while verifying user"))
        )

@router.post("/login", response_model=APIResponse)
async def login(data: Login):
    try:
        email = data.email.lower()
        
        # Fetch user by email
        user = await get_document(
            collection=settings.USER_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=User
        )
        
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        if user.blocked:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="User is blocked"))
            )
        
        # Check if password matches
        if not verify_password(data.password, user.password):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid password"))
            )
        
        role = settings.STAFF_ROLE
        if user.is_admin:
            role = settings.ADMIN_ROLE
        else:
            # Check if user is a member of the company
            company_membership = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": user.companies[0]}, {"field": "user_id", "operator": "==", "value": user.id}], model=CompanyMembership)
            if len(company_membership) == 0:
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content=jsonable_encoder(APIResponse(success=False, message="You are not a member of this company"))
                )
            role = company_membership[0].role
        # Generate JWT token
        company_id = user.companies[0] if user.companies else user.id
        token = generate_jwt_token(user.id, role, company_id)

        data = {"token": token}
        if user.companies:
            company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=user.companies[0], model=Company)
            if company:
                data.update({
                    "status_onboarding": company.status_onboarding,
                    "status": company.status
                })
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                message="Login successful",
                data=data
            ))
        )

    except Exception as e:
        logger.error(f"Error login user {data.email} : {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while login"))
        )

@router.post("/set-password")
@jwt_required
async def set_password(request: Request, data: SetPasswordRequest):
    try:
        user_id = request.user_id

        # Fetch the user by email
        user = await get_document_by_id(
            collection=settings.USER_COLLECTION,
            doc_id=user_id,
            model=User
        )

        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )

        # Hash the password before storing
        hashed_pw = hash_password(data.password)

        # Update user document with the hashed password
        success = await update_document(
            collection=settings.USER_COLLECTION,
            doc_id=user.id,
            data={"password": hashed_pw, "verified": True, "is_temporary_password": False}
        )

        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to set password"))
            )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Password set successfully"))
        )

    except Exception as e:
        logger.error(f"Error setting password for {user_id}: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while setting password"))
        )