from fastapi import APIRouter, HTTPException, status, Request, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional, List
import os
import uuid
import logging
from datetime import datetime, timedelta, timezone
from fastapi.encoders import jsonable_encoder

from models.company import Company
from models.user import User, UserRole
from models.invitation import CompanyInvitation, CreateInvitationRequest, AcceptInvitationRequest, InvitationResponse
from models.response import APIResponse
from services.firestore_service import (
    get_document_by_id, 
    get_document, 
    add_document, 
    update_document, 
    delete_document,
    get_documents,
    get_filtered_documents
)
from middleware.auth import jwt_required, verification_required, check_permission
from services.email_service import sendgrid_send_mail
from utils.jwt import generate_jwt_token
from utils.helper import hash_password, generate_otp
from config.config import settings
from models.company_membership import CompanyMembership
router = APIRouter()
logger = logging.getLogger(__name__)

class UpdateMemberRoleRequest(BaseModel):
    role: str

async def get_user_company_role(user: User, company_id: str) -> Optional[str]:
    """Get user's role for a specific company"""
    membership = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}, {"field": "user_id", "operator": "==", "value": user.id}], model=CompanyMembership)
    if len(membership) > 0:
        return membership[0].role
    return None
    
    

async def count_company_owners(company_id: str) -> int:
    """Count the number of owners for a company, handling both old and new user structures"""
    owners_count = 0
    all_users = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}, {"field": "role", "operator": "==", "value": "owner"}], model=CompanyMembership)
    
    for user in all_users:
        if user.role == "owner":
            owners_count += 1
    
    return owners_count

class TeamMemberResponse(BaseModel):
    id: str
    email: str
    first_name: str
    last_name: str
    phone_number: str
    role: str
    has_accepted_invite: bool
    created_at: datetime

@router.post("/invite")
@jwt_required
@verification_required
@check_permission("manage_users")
async def invite_user(data: CreateInvitationRequest, request: Request):
    """Invite a user to join the company team"""
    try:
        company_id = request.company_id
        invited_by = request.user_id
        
        # Check if user has permission to invite (owner or admin)
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=invited_by, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        # Check if user has permission to invite
        user_company_role = await get_user_company_role(user, company_id)
        
        if not user_company_role or user_company_role not in ["owner", "admin"]:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Insufficient permissions to invite users"))
            )
        
        # Check if the invited role is higher than the inviter's role
        if data.role == "owner" and user_company_role != "owner":
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Only owners can invite other owners"))
            )
        
        # Check if user already exists and is already part of the company
        existing_user = await get_document(
            collection=settings.USER_COLLECTION,
            field="email",
            comparator="==",
            search_value=data.email.lower(),
            model=User
        )
        
        if existing_user:
            # Check if user is already part of this company
            for company_role in existing_user.companies:
                if company_role == company_id:
                    return JSONResponse(
                        status_code=status.HTTP_409_CONFLICT,
                        content=jsonable_encoder(APIResponse(success=False, message="User is already part of this company"))
                    )
        
        hashed_password = hash_password(data.email)

        invitation_filter_data = {
            "email": data.email.lower(),
            "company_id": company_id
        }
        
        # Check if there's already a pending invitation for this email and company
        existing_invitation = await get_documents(
            collection=settings.COMPANY_INVITATIONS_COLLECTION,
            filter=invitation_filter_data,
            model=CompanyInvitation
        )
        
        if len(existing_invitation) > 0:
            # Check if the existing invitation is still valid
            if existing_invitation[0].expires_at > datetime.now(timezone.utc):
                return JSONResponse(
                    status_code=status.HTTP_409_CONFLICT,
                    content=jsonable_encoder(APIResponse(success=False, message="An invitation has already been sent to this user"))
                )
            else:
                # Delete expired invitation
                await delete_document(collection=settings.COMPANY_INVITATIONS_COLLECTION, doc_id=existing_invitation.id)
        
        # Generate invitation token
        invitation_token = generate_otp(length=32)
        expires_at = datetime.now(timezone.utc) + timedelta(days=settings.INVITATION_TOKEN_EXPIRY_DAYS)
        
        # Create invitation
        invitation_id = str(uuid.uuid4())
        invitation_data = {
            "id": invitation_id,
            "email": data.email.lower(),
            "company_id": company_id,
            "invited_by": invited_by,
            "role": data.role,
            "first_name": data.first_name,
            "last_name": data.last_name,
            "phone_number": data.phone_number,
            "password": hashed_password,
            "token": invitation_token,
            "expires_at": expires_at,
            "accepted": False,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc)
        }
        
        success = await add_document(collection=settings.COMPANY_INVITATIONS_COLLECTION, doc_id=invitation_id, data=invitation_data)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to create invitation"))
            )
        
        # Get company details for email
        company = await get_document_by_id(collection=settings.COMPANY_COLLECTION, doc_id=company_id, model=Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        # Send invitation email
        invitation_url = f"https://{settings.DOMAIN}/accept-invitation?token={invitation_token}"
        
        if os.getenv("ENV") == "prod":
            email_sent = sendgrid_send_mail(
                email=data.email,
                subject=f'You\'ve been invited to join {company.name}',
                content=f'You have been invited to join {company.name} as a {data.role}. Click the link below to accept the invitation. <a href="{invitation_url}">Accept Invitation</a>',
            )
            
            if not email_sent:
                # Delete the invitation if email fails
                await delete_document(collection=settings.COMPANY_INVITATIONS_COLLECTION, doc_id=invitation_id)
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to send invitation email"))
                )
        
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Invitation sent successfully",
                data={
                    "invitation_id": invitation_id,
                    "email": data.email,
                    "role": data.role,
                    "expires_at": expires_at.isoformat(),
                    "invitation_url": invitation_url
                }
            ))
        )
        
    except Exception as e:
        import traceback
        logger.error(f"Error inviting user: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to send invitation"))
        )

@router.post("/accept-invitation")
async def accept_invitation(data: AcceptInvitationRequest):
    """Accept a team invitation"""
    try:
        # Find the invitation by token
        invitation = await get_document(
            collection=settings.COMPANY_INVITATIONS_COLLECTION,
            field="token",
            comparator="==",
            search_value=data.token,
            model=CompanyInvitation
        )
        
        if not invitation:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid invitation token"))
            )
        
        # Check if invitation is already accepted
        if invitation.accepted:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Invitation has already been accepted"))
            )
        
        # Check if invitation has expired
        if invitation.expires_at < datetime.now(timezone.utc):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Invitation has expired"))
            )
        
        # Check if user already exists
        existing_user = await get_document(
            collection=settings.USER_COLLECTION,
            field="email",
            comparator="==",
            search_value=invitation.email,
            model=User
        )
        
        user_id = None
        if existing_user:
            # User exists, add them to the company
            user_id = existing_user.id
            
            # Check if user is already part of this company
            existing_company_role = await get_user_company_role(existing_user, invitation.company_id)
            if existing_company_role:
                return JSONResponse(
                    status_code=status.HTTP_409_CONFLICT,
                    content=jsonable_encoder(APIResponse(success=False, message="User is already part of this company"))
                )
            
            # Add company role to existing user
            if invitation.company_id not in existing_user.companies:
                existing_user.companies.append(invitation.company_id)
            
            update_data = {"companies": existing_user.companies}
            
            await update_document(
                collection=settings.USER_COLLECTION,
                doc_id=user_id,
                data=update_data
            )
        else:
            # Create new user
            user_id = str(uuid.uuid4())

            hashed_password = hash_password(invitation.email)
            new_user_data = {
                "id": user_id,
                "email": invitation.email,
                "password": hashed_password,
                "is_temporary_password": True,
                "created_at": datetime.now(timezone.utc),
                "first_name": invitation.first_name,
                "last_name": invitation.last_name,
                "phone_number": invitation.phone_number,
                "blocked": False,
                "verified": True,
                "companies": [invitation.company_id]
            }
            
            success = await add_document(collection=settings.USER_COLLECTION, doc_id=user_id, data=new_user_data)
            if not success:
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=jsonable_encoder(APIResponse(success=False, message="Failed to create user"))
                )
        
        membership_id = str(uuid.uuid4())
        membership = await add_document(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, doc_id=membership_id, data={
            "company_id": invitation.company_id,
            "user_id": user_id,
            "role": invitation.role,
            "created_at": datetime.now(timezone.utc),   
            "updated_at": datetime.now(timezone.utc),
            "id": membership_id
        })

        if not membership:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to create membership"))
            )
        
        # Mark invitation as accepted
        await update_document(
            collection=settings.COMPANY_INVITATIONS_COLLECTION,
            doc_id=invitation.id,
            data={
                "accepted": True,
                "accepted_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc)
            }
        )

        success = await delete_document(collection=settings.COMPANY_INVITATIONS_COLLECTION, doc_id=invitation.id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to accept invitation"))
            )

        token = generate_jwt_token(user_id, invitation.role, invitation.company_id)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Invitation accepted successfully",
                data={
                    "user_id": user_id,
                    "email": invitation.email,
                    "role": invitation.role,
                    "company_id": invitation.company_id,
                    "token": token
                }
            ))
        )
        
    except Exception as e:
        import traceback
        logger.error(f"Error accepting invitation: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to accept invitation"))
        )

@router.get("")
@jwt_required
@check_permission("manage_users")
async def get_company_members(request: Request):
    """Get all company members for the company"""
    try:
        company_id = request.company_id
        
        # Get all users who are part of this company
        users = await get_filtered_documents(
            collection=settings.USER_COLLECTION,
            filters=[{
                "field": "companies",
                "operator": "array-contains",
                "value": company_id
            }],
            model=User
        )
        
        members = []
        for user in users:
            user_company_role = await get_user_company_role(user, company_id)
            if user_company_role:
                members.append({
                    "id": user.id,
                    "email": user.email,
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "phone_number": user.phone_number,
                    "role": user_company_role,
                    "created_at": user.created_at
                })
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Company members retrieved successfully",
                data={"members": members}
            ))
        )
        
    except Exception as e:
        import traceback
        logger.error(f"Error getting team members: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get team members"))
        )

@router.get("/invitations")
@jwt_required
@check_permission("manage_users")
async def get_pending_invitations(request: Request):
    """Get all pending invitations for the company"""
    try:
        company_id = request.company_id
        
        # Get all invitations for this company
        invitations = await get_documents(
            collection=settings.COMPANY_INVITATIONS_COLLECTION,
            filter={"company_id": company_id},
            model=CompanyInvitation
        )
        
        company_invitations = []
        for invitation in invitations:
            if invitation.company_id == company_id and not invitation.accepted:
                # Check if invitation is still valid
                if invitation.expires_at > datetime.now(timezone.utc):
                    company_invitations.append({
                        "id": invitation.id,
                        "email": invitation.email,
                        "role": invitation.role,
                        "invited_by": invitation.invited_by,
                        "accepted": invitation.accepted,
                        "created_at": invitation.created_at,
                        "expires_at": invitation.expires_at
                    })
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Pending invitations retrieved successfully",
                data={"invitations": company_invitations}
            ))
        )
        
    except Exception as e:
        import traceback
        logger.error(f"Error getting pending invitations: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get pending invitations"))
        )

@router.delete("/invitations/{invitation_id}")
@jwt_required
@check_permission("manage_users")
async def cancel_invitation(invitation_id: str, request: Request):
    """Cancel a pending invitation"""
    try:
        company_id = request.company_id
        user_id = request.user_id
        
        # Check if user has permission to cancel invitations
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=user_id, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        # Check if user has permission
        user_company_role = await get_user_company_role(user, company_id)
        
        if not user_company_role or user_company_role not in ["owner", "admin"]:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Insufficient permissions to cancel invitations"))
            )
        
        # Get the invitation
        invitation = await get_document_by_id(collection=settings.COMPANY_INVITATIONS_COLLECTION, doc_id=invitation_id, model=CompanyInvitation)
        if not invitation:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Invitation not found"))
            )
        
        # Check if invitation belongs to this company
        if invitation.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Insufficient permissions to cancel this invitation"))
            )
        
        # Check if invitation is already accepted
        if invitation.accepted:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Cannot cancel an accepted invitation"))
            )
        
        # Delete the invitation
        success = await delete_document(collection=settings.COMPANY_INVITATIONS_COLLECTION, doc_id=invitation_id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to cancel invitation"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Invitation cancelled successfully"
            ))
        )
        
    except Exception as e:
        import traceback
        logger.error(f"Error cancelling invitation: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to cancel invitation"))
        )

@router.delete("/{member_id}")
@jwt_required
@check_permission("manage_users")
async def remove_team_member(member_id: str, request: Request):
    """Remove a team member from the company"""
    try:
        company_id = request.company_id
        user_id = request.user_id
        
        # Check if user has permission to remove members
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=user_id, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        # Check if user has permission
        user_company_role = await get_user_company_role(user, company_id)
        
        if not user_company_role or user_company_role not in ["owner", "admin"]:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Insufficient permissions to remove team members"))
            )
        
        # Get the member to be removed
        member = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=member_id, model=User)
        if not member:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Team member not found"))
            )
        
        # Check if member is part of this company
        member_company_role = await get_user_company_role(member, company_id)
        
        if not member_company_role:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Team member is not part of this company"))
            )
        
        # Prevent removing the last owner
        if member_company_role == "owner":
            # Count how many owners there are
            owners_count = await count_company_owners(company_id)
            
            if owners_count <= 1:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Cannot remove the last owner of the company"))
                )

        # Prevent removing someone with higher or equal role
        if member_company_role == "owner" and user_company_role != "owner":
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Cannot remove an owner unless you are an owner"))
            )

        company_membership = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}, {"field": "user_id", "operator": "==", "value": member_id}], model=CompanyMembership)
        if len(company_membership) == 0:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company membership not found"))
            )
        
        success = await delete_document(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, doc_id=company_membership[0].id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to remove team member"))
            )
        
        # Remove the company role from the member
        member.companies = [company for company in member.companies if company != company_id]
        update_data = {"companies": member.companies}
        success = await update_document(
            collection=settings.USER_COLLECTION,
            doc_id=member_id,
            data=update_data
        )
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to remove team member"))
            )
        
        if len(member.companies) == 0:
            await delete_document(collection=settings.USER_COLLECTION, doc_id=member_id)
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Team member removed successfully"
            ))
        )
        
    except Exception as e:
        import traceback
        logger.error(f"Error removing team member: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to remove team member"))
        )

@router.put("/{member_id}/role")
@jwt_required
@check_permission("manage_users")
async def update_member_role(member_id: str, data: UpdateMemberRoleRequest, request: Request):
    """Update a team member's role"""
    try:
        company_id = request.company_id
        user_id = request.user_id
        
        if data.role not in ["owner", "admin", "staff"]:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid role"))
            )
        
        # Check if user has permission to update roles
        user = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=user_id, model=User)
        if not user:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="User not found"))
            )
        
        # Check if user has permission
        user_company_role = await get_user_company_role(user, company_id)
        
        if not user_company_role or user_company_role not in ["owner", "admin"]:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Insufficient permissions to update roles"))
            )
        
        # Only owners can promote to owner
        if data.role == "owner" and user_company_role != "owner":
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Only owners can promote users to owner"))
            )
        
        # Get the member to be updated
        member = await get_document_by_id(collection=settings.USER_COLLECTION, doc_id=member_id, model=User)
        if not member:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Team member not found"))
            )
        
        # Check if member is part of this company
        member_company_role = await get_user_company_role(member, company_id)
        
        if not member_company_role:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Team member is not part of this company"))
            )
        
        # Prevent demoting the last owner
        if member_company_role == "owner" and data.role != "owner":
            # Count how many owners there are
            owners_count = await count_company_owners(company_id)
            
            if owners_count <= 1:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content=jsonable_encoder(APIResponse(success=False, message="Cannot demote the last owner of the company"))
                )
        
        # Update the member's role
        company_membership = await get_filtered_documents(collection=settings.COMPANY_MEMBERSHIP_COLLECTION, filters=[{"field": "company_id", "operator": "==", "value": company_id}, {"field": "user_id", "operator": "==", "value": member_id}], model=CompanyMembership)
        if len(company_membership) == 0:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company membership not found"))
            )
        
        success = await update_document(
            collection=settings.COMPANY_MEMBERSHIP_COLLECTION,
            doc_id=company_membership[0].id,
            data={"role": data.role, "updated_at": datetime.now(timezone.utc)}
        )
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update member role"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True,
                message="Member role updated successfully"
            ))
        )
        
    except Exception as e:
        import traceback
        logger.error(f"Error updating member role: {e}\n{traceback.format_exc()}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to update member role"))
        ) 