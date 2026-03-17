import jwt
from functools import wraps
from config.config import settings
from typing import Optional, Dict
from fastapi import Request, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from services.firestore_service import get_document_by_id, get_filtered_documents
from models.company import Company
from models.company_membership import CompanyMembership
from models.user import User, SYSTEM_ROLES
from models.admin import Admin

class JWTMiddleware(HTTPBearer):
    def __init__(self, auto_error: bool = True):
        super().__init__(auto_error=auto_error)
        
    async def __call__(self, request: Request) -> Optional[Dict]:
        credentials: HTTPAuthorizationCredentials = await super().__call__(request)
        
        if not credentials:
            raise HTTPException(
                status_code=403,
                detail="Invalid authorization token"
            )
            
        try:
            token = credentials.credentials
            payload = jwt.decode(
                token,
                settings.JWT_SECRET_KEY,
                algorithms=[settings.JWT_ALGORITHM]
            )
        except jwt.ExpiredSignatureError:
            raise HTTPException(
                status_code=403,
                detail="Expired token"
            )
        except jwt.InvalidTokenError:
            raise HTTPException(
                status_code=403,
                detail="Invalid token"
            )
            
        return payload

def jwt_required(func):
    @wraps(func)
    async def wrapper(*args, **kwargs):
        request = kwargs.get('request')
        if not request:
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
        
        if not request:
            raise HTTPException(
                status_code=500,
                detail="Request object not found"
            )
            
        auth_middleware = JWTMiddleware()
        payload = await auth_middleware(request)

        request.user_id = payload.get("user")
        request.company_id = payload.get("company")
        request.user_role = payload.get("role")

        request.state.user = await get_document_by_id(settings.USER_COLLECTION, payload.get("user"), User)
        if not request.state.user:
            raise HTTPException(
                status_code=403,
                detail="User not found"
            )
        
        request.user_role = payload.get("role")
        
        if not request.state.user.is_admin:
            company_membership = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": request.company_id}, {"field": "user_id", "operator": "==", "value": request.state.user.id}], model=CompanyMembership)
            if not company_membership or len(company_membership) == 0:
                raise HTTPException(
                    status_code=403,
                    detail="You are not a member of this company"
                )
            request.user_role = company_membership[0].role
        else:
            request.user_role = settings.ADMIN_ROLE

        
        return await func(*args, **kwargs)
        
    return wrapper

def admin_required(func):
    @wraps(func)
    async def wrapper(*args, **kwargs):
        request = kwargs.get('request')
        if not request:
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
        
        if not request:
            raise HTTPException(
                status_code=500,
                detail="Request object not found"
            )
            
        auth_middleware = JWTMiddleware()
        payload = await auth_middleware(request)

        request.user_id = payload.get("user")
        request.company_id = payload.get("company")
        request.user_role = payload.get("role")

        request.state.admin = await get_document_by_id(settings.ADMIN_COLLECTION, payload.get("user"), Admin)
        if not request.state.admin:
            raise HTTPException(
                status_code=403,
                detail="Admin not found"
            )
        
        request.admin_id = payload.get("user")
        return await func(*args, **kwargs)
        
    return wrapper

def owner_required(func):
    @wraps(func)
    async def wrapper(*args, **kwargs):
        request = kwargs.get('request')
        if not request:
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
        
        if not request:
            raise HTTPException(
                status_code=500,
                detail="Request object not found"
            )
        
        auth_middleware = JWTMiddleware()
        payload = await auth_middleware(request)

        request.user_id = payload.get("user")
        request.company_id = payload.get("company")
        request.user_role = payload.get("role")
            
        request.state.user = await get_document_by_id(settings.USER_COLLECTION, payload.get("user"), User)
        if not request.state.user:
            raise HTTPException(
                status_code=403,
                detail="User not found"
            )
        
        if not request.state.user.is_admin:
            company_membership = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": request.company_id}, {"field": "user_id", "operator": "==", "value": request.state.user.id}], model=CompanyMembership)
            if not company_membership or len(company_membership) == 0:
                raise HTTPException(
                    status_code=403,
                    detail="You are not a member of this company"
                )
            if company_membership[0].role != settings.OWNER_ROLE:
                raise HTTPException(
                    status_code=403,
                    detail="You are not the owner of this company"
                )
            request.user_role = settings.OWNER_ROLE
        else:
            request.user_role = settings.ADMIN_ROLE
        
        return await func(*args, **kwargs)
    
    return wrapper

def check_permission(permission: str):
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            request = kwargs.get('request')
            if request.user_role == settings.ADMIN_ROLE:
                return await func(*args, **kwargs)
            if permission in SYSTEM_ROLES.get(request.user_role, {}).get("permissions", []):
                return await func(*args, **kwargs)
            raise HTTPException(
                status_code=403,
                detail="Insufficient permission"
            )
        return wrapper
    return decorator

def verification_required(func):
    @wraps(func)
    async def wrapper(*args, **kwargs):
        request = kwargs.get('request')
        if not request:
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
        
        if not request:
            raise HTTPException(
                status_code=500,
                detail="Request object not found"
            )
            
        auth_middleware = JWTMiddleware()
        payload = await auth_middleware(request)

        request.user_id = payload.get("user")
        request.company_id = payload.get("company")
        request.user_role = payload.get("role")

        if payload.get("role") != settings.ADMIN_ROLE :
            company = await get_document_by_id(settings.COMPANY_COLLECTION, payload.get("company"), Company)
            if not company:
                raise HTTPException(
                    status_code=400,
                    detail="failed to retrieve company"
                )
            
            if company.status != "approved" :
                raise HTTPException(
                    status_code=400,
                    detail="Verification Required"
                )
        
        return await func(*args, **kwargs)
        
    return wrapper