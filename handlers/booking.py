import logging
import pytz
from fastapi import APIRouter, Security, status, Request, Depends, HTTPException, Path, Response
from fastapi.responses import JSONResponse
from models.booking import Booking
from models.company import Company
from models.response import APIResponse
from fastapi.encoders import jsonable_encoder
from typing import List
from middleware.auth import jwt_required, check_permission
from middleware.user_auth import get_current_user
from models.user import User
from services.firestore_service import (
    get_document_by_id,
    get_filtered_documents
)
from config.config import settings
from datetime import datetime, time, timedelta

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/list")
@jwt_required
@check_permission("manage_bookings")
async def get_bookings_handler(
    request: Request,
    calendar_id: str = None,
    start_time: datetime = None,
    end_time: datetime = None,
    sort_field: str = "start_time",
    sort_by: str = "DESC",
    assistant_id: str = None,
    booking_status: str = None,
    current_user: User = Security(get_current_user)
):
    try:
        if not start_time or not end_time:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Start time and end time are required")
        
        start_date = start_time.date()
        end_date = end_time.date()

        UTC = pytz.UTC

        # Start of start_date in UTC
        utc_start = datetime.combine(start_date, time.min).replace(tzinfo=UTC)
        utc_end = datetime.combine(end_date + timedelta(days=1), time.max).replace(tzinfo=UTC)
                
        company_id = request.state.company_id
        filter_array = []
        filter_array.append({
            "field": "company_id",
            "operator": "==",
            "value": company_id
        })
        # Build filter dictionary with required and optional filters
        filter_array.append({
            "field": "start_time",
            "operator": ">=",
            "value": utc_start
        })
        filter_array.append({
            "field": "start_time",
            "operator": "<=", 
            "value": utc_end
        })
        if calendar_id:
            filter_array.append({
                "field": "calendar_id",
                "operator": "==",
                "value": calendar_id
            })
        if assistant_id:
            filter_array.append({
                "field": "assistant_id",
                "operator": "==",
                "value": assistant_id
            })
        if booking_status:
            filter_array.append({
                "field": "status",
                "operator": "==",
                "value": booking_status
            })

        # Get bookings with sorting and filtering
        bookings = await get_filtered_documents(
            collection=settings.BOOKING_COLLECTION,
            filters=filter_array,
            model=Booking,
            sort_field=sort_field,
            sort_by=sort_by,
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(
                success=True, 
                data={
                    "bookings": bookings,
                }
            ))
        )
    except Exception as e:
        logger.error(f"Error retrieving bookings: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get bookings"))
        )

@router.get("/{booking_id}")
@jwt_required
@check_permission("manage_bookings")
async def get_booking_handler(
    request: Request,
    booking_id: str = Path(...)
):
    try:
        booking = await get_document_by_id(
            collection=settings.BOOKING_COLLECTION,
            doc_id=booking_id,
            model=Booking
        )
        
        if not booking:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Booking not found"))
            )
        
        # Check if the booking belongs to the company
        if booking.company_id and booking.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Unauthorized access"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=booking.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error retrieving booking: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get booking"))
        )
