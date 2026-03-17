import os
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

load_dotenv()

class Settings(BaseSettings):

    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "")
    ACCESS_TOKEN_EXPIRES_IN: int = int(os.getenv("ACCESS_TOKEN_EXPIRES_IN", "24"))
    JWT_ALGORITHM: str = "HS256"

    CLIENT_ORIGIN: str = os.getenv("CLIENT_ORIGIN", "*")
    DEPLOYED_URL: str = os.getenv("DEPLOYED_URL", "")
    DOMAIN: str = os.getenv("DOMAIN", "")
    
    SG_API_KEY: str = os.getenv("SG_API_KEY", "")
    SENDGRID_SENDER_MAIL: str = os.getenv("SENDGRID_SENDER_MAIL", "")

    GCS_BUCKET: str = os.getenv("GCS_BUCKET", "")
    GCP_PROJECT_ID: str = os.getenv("GCP_PROJECT_ID", "")
    FIRESTORE_DATABASE: str = os.getenv("FIRESTORE_DATABASE", "")

    VAPI_PRIVATE_KEY: str = os.getenv("VAPI_PRIVATE_KEY", "")
    VAPI_PUBLIC_KEY: str = os.getenv("VAPI_PUBLIC_KEY", "")

    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    LANGCHAIN_API_KEY: str = os.getenv("LANGCHAIN_API_KEY", "")

    OTP_COLLECTION: str = "otp"
    CALLS_COLLECTION: str = "calls"
    USER_COLLECTION: str = "users"
    COMPANY_COLLECTION: str = "companies"
    ASSISTANT_COLLECTION: str = "assistants"
    BLOCKED_NUMBERS_COLLECTION: str = "blocked_numbers"
    PHONE_NUMBER_COLLECTION: str = "phone_numbers"
    ACTION_COLLECTION: str = "actions"
    FILE_COLLECTION: str = "files"
    SERVICE_COLLECTION: str = "services"
    TRANSACTION_COLLECTION: str = "transactions"
    CALENDAR_COLLECTION: str = "calendars"
    CONNECTED_CALENDAR_ACCOUNTS_COLLECTION: str = "connected_calendar_accounts"
    NOTIFICATION_GROUP_COLLECTION: str = "notification_groups"
    BOOKING_COLLECTION: str = "bookings"
    DEPARTMENT_COLLECTION: str = "departments"
    COMPANY_INVITATIONS_COLLECTION: str = "company_invitations"
    COMPANY_MEMBERSHIP_COLLECTION: str = "company_memberships"
    ADMIN_COLLECTION: str = "admins"
    CAMPAIGN_COLLECTION: str = "campaigns"
    PLAN_COLLECTION: str = "plans"
    CHECKOUT_SESSIONS_COLLECTION: str = "checkout_sessions"
    SUBSCRIPTION_COLLECTION: str = "subscriptions"
    CONNECTED_ZOHO_ACCOUNTS_COLLECTION: str = "connected_zoho_accounts"
    ZOHO_INTEGRATION_COLLECTION: str = "zoho_integrations"
    INVOICE_COLLECTION: str = "invoices"
    USAGE_COLLECTION: str = "usages"
    FOLDER_COLLECTION: str = "folders"
    SMTP_SETTINGS_COLLECTION: str = "smtp_settings"
    CONTACT_COLLECTION: str = "contacts"

    ADMIN_ROLE: str = "admin"
    OWNER_ROLE: str = "owner"
    STAFF_ROLE: str = "staff"

    INVITATION_TOKEN_EXPIRY_DAYS: int = 7

    STRIPE_SECRET_KEY: str = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_PUBLISHABLE_KEY: str = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
    STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    API_HOST: str = os.getenv("API_HOST", "localhost")
    API_PORT: int = int(os.getenv("API_PORT", 8000))
    DEBUG: bool = os.getenv("DEBUG", "True").lower() == "true"

settings = Settings()
