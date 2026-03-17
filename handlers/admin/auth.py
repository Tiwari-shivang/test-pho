import logging
from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from models.response import APIResponse
from models.admin import Admin
from pydantic import BaseModel
from services.firestore_service import get_document, get_filtered_documents, add_document, delete_document, get_document_by_id
from config.config import settings
from pydantic import EmailStr
from datetime import datetime, timezone, timedelta
from utils.sendgrid import send_mail
from utils.helper import generate_otp, verify_password
from utils.jwt import generate_jwt_token
from models.otp import ResetPasswordOTP
from models.user import User
from models.company import Company
import os
import uuid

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
    sent_notification: bool = False

class ResetPassword(BaseModel):
    email: EmailStr

class Verify(BaseModel):
    email: EmailStr
    otp: str

class LoginPayload(BaseModel):  
    email: EmailStr
    password: str

OTP_EXPIRY_MINUTES = 2
OTP_LENGTH = 6
MAX_RETRY_ATTEMPTS = 5

@router.post("/login", status_code=status.HTTP_200_OK)
async def admin_login(request: Request, loginPayload: LoginPayload):
    try:
        admin = await get_document(collection=settings.ADMIN_COLLECTION, field="email", comparator="==", search_value=loginPayload.email, model=Admin)
        if not admin:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Admin not found"))
            )
        
        if not verify_password(loginPayload.password, admin.password):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid password"))
            )
        # Generate JWT token
        token = generate_jwt_token(admin.id, settings.ADMIN_ROLE, admin.id)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Logged in successfully", data={"token": token}))
        )
    except Exception as e:
        logger.error(f"Admin error logging in: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed logging in"))
        )
    
@router.post("/reset-password")
async def reset_password(data: ResetPassword):
    try:
        email = data.email.lower()

        admin = await get_document(
            collection=settings.ADMIN_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=Admin
        )
        
        if not admin:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(
                    success=False, 
                    message="Admin with email not found.",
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
                }, 
                {
                    "field": "user",
                    "operator": "==",
                    "value": "admin"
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
            "type": "reset-password",
            "user": "admin"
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
                },
                {
                    "field": "user",
                    "operator": "==",
                    "value": "admin"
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

        admin = await get_document(
            collection=settings.ADMIN_COLLECTION,
            field="email",
            comparator="==",
            search_value=email,
            model=Admin
        )

        if not admin:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        token = generate_jwt_token(admin.id, settings.ADMIN_ROLE, admin.id)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                message="Password reset successful",
                data={"token": token}
            ))
        )

    except Exception as e:
        logger.error(f"Error verifying reset password {data.email} : {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed while verifying reset password"))
        )
