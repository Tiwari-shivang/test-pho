
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
import jwt
from middleware.security import bearer_scheme
from config.config import settings
from models.admin import Admin
from services.firestore_service import get_document_by_id
from typing import Dict

async def get_jwt_payload(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)
) -> Dict:
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM]
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

async def get_current_admin(
    request: Request,
    payload: Dict = Depends(get_jwt_payload)
):
    user_id = payload.get("user")
    if not user_id:
        raise HTTPException(status_code=403, detail="Invalid token payload")

    admin = await get_document_by_id(settings.ADMIN_COLLECTION, user_id, Admin)
    if not admin:
        raise HTTPException(status_code=403, detail="Admin not found")

    request.state.admin = admin
    return admin