import string
import random
import uuid
import time
from passlib.hash import bcrypt

SAFE_CHARS = 'ABCDEFGHJKMNPQRSTVWXYZ123456789'

# Function to hash a password
def hash_password(password: str) -> str:
    return bcrypt.hash(password)

def verify_password(password: str, hashed_password: str) -> bool:
    return bcrypt.verify(password, hashed_password)

def generate_otp(length=6):
    """Generate a random OTP of specified length (default 6) with alphanumeric characters"""
    characters = string.ascii_letters + string.digits
    return ''.join(random.choices(characters, k=length))

def base36encode_safe(number):
    safe_chars = SAFE_CHARS
    result = ''
    while number > 0:
        number, i = divmod(number, len(safe_chars))
        result = safe_chars[i] + result
    return result or '1'

def generate_booking_id():
    ts = int(time.time() * 1000)
    ts_safe = base36encode_safe(ts)[-6:]
    
    rand_suffix = ''.join(random.choices(SAFE_CHARS, k=3))

    return f"BK{ts_safe}{rand_suffix}"


def normalize_phone_for_dedup(phone: str) -> str:
    """
    Normalize phone number for deduplication (e.g. Zoho CRM upsert).
    Returns digits with leading + so +1 234-567-8901 and 2345678901 both become +12345678901.
    """
    if not phone or not isinstance(phone, str):
        return ""
    digits = "".join(c for c in phone.strip() if c.isdigit())
    if not digits:
        return ""
    return "+" + digits


def normalize_email_for_dedup(email: str) -> str:
    """
    Normalize email for deduplication (e.g. Zoho CRM upsert).
    Returns stripped lowercase so User@Email.com and user@email.com match.
    """
    if not email or not isinstance(email, str):
        return ""
    return email.strip().lower()
