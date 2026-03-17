
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
import jwt
from middleware.security import bearer_scheme
from config.config import settings
from models.user import User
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

async def get_current_user(
    request: Request,
    payload: Dict = Depends(get_jwt_payload)
):
    user_id = payload.get("user")
    if not user_id:
        raise HTTPException(status_code=403, detail="Invalid token payload")

    user = await get_document_by_id(settings.USER_COLLECTION, user_id, User)
    if not user:
        raise HTTPException(status_code=403, detail="User not found")

    request.state.user = user
    request.state.company_id = payload.get("company")
    request.state.user_id = user_id
    request.state.role = payload.get("role")
    return user