import jwt
from datetime import datetime, timedelta
from config.config import settings

SECRET_KEY = settings.JWT_SECRET_KEY
ALGORITHM = settings.JWT_ALGORITHM

def generate_jwt_token(user_id: str, user_role: str, company_id: str) -> str:
    expiration_time = datetime.now() + timedelta(hours=72)

    payload = {
        "user": user_id,
        "company": company_id,
        "role": user_role,
        "exp": int(expiration_time.timestamp())
    }

    # Generate JWT token
    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
    return token

# Function to decode JWT token
def decode_jwt(token: str):
    try:
        decoded = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return decoded
    except jwt.ExpiredSignatureError:
        raise ValueError("Token has expired")
    except jwt.InvalidTokenError:
        raise ValueError("Invalid token")