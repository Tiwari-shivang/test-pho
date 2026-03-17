import os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from datetime import datetime, timedelta
from models.assistant import TimeSlot
from typing import Dict, List, Optional, Union
from dateutil import parser
import logging
from urllib.parse import quote

from services.base_calendar_service import BaseCalendarService
from models.calendar import Calendar, CalendarStatus, CalendarType

logger = logging.getLogger(__name__)

class GoogleCalendarService(BaseCalendarService):
    def __init__(self, access_token: str, refresh_token: str):
        self.GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID')
        self.GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET')
        self.credentials = self._create_credentials(access_token, refresh_token)
        self.service = self._build_service()

        if not self.credentials.valid or self.credentials.expired:
            self.refresh_token()

    def _create_credentials(self, access_token: str, refresh_token: str) -> Credentials:
        """Create Google OAuth2 credentials."""
        return Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=self.GOOGLE_CLIENT_ID,
            client_secret=self.GOOGLE_CLIENT_SECRET
        )

    def _build_service(self):
        """Build and return the Google Calendar service."""
        return build('calendar', 'v3', credentials=self.credentials)
    
    def refresh_token(self) -> bool:
        """Refresh the authentication token if needed."""
        try:
            if self.credentials.expired:
                self.credentials.refresh(None)
                # Rebuild the service with new credentials
                self.service = self._build_service()
                return True
            return True
        except Exception as e:
            logger.error(f"Error refreshing token: {str(e)}")
            return False

    def check_connection(self) -> bool:
        """Check if the calendar connection is still valid."""
        try:
            # Try to list calendars as a connection test
            self.service.calendarList().list().execute()
            return True
        except Exception:
            return False

    def list_calendars(self) -> List[Dict]:
        """List all calendars accessible to the user."""
        try:
            calendar_list = self.service.calendarList().list().execute()
            return calendar_list.get('items', [])
        except Exception as e:
            raise Exception(f"Error listing calendars: {str(e)}")

    def get_calendar(self, calendar_id: str) -> Dict:
        """Get details of a specific calendar."""
        try:
            return self.service.calendars().get(calendarId=calendar_id).execute()
        except Exception as e:
            raise Exception(f"Error getting calendar: {str(e)}")

    def create_calendar(self, summary: str, description: Optional[str] = None, timezone: str = "America/Toronto") -> Dict:
        """Create a new calendar."""
        try:
            calendar = {
                'summary': summary,
                'timeZone': timezone
            }
            if description:
                calendar['description'] = description

            created_calendar = self.service.calendars().insert(body=calendar).execute()
            return created_calendar
        except Exception as e:
            raise Exception(f"Error creating calendar: {str(e)}")

    def delete_calendar(self, calendar_id: str) -> bool:
        """Delete a calendar."""
        try:
            self.service.calendars().delete(calendarId=calendar_id).execute()
            return True
        except Exception as e:
            raise Exception(f"Error deleting calendar: {str(e)}")

    def check_availability(self, start_time: str, end_time: str, calendar_ids: Optional[List[str]] = None, timezone: str = "America/Toronto") -> Dict:
        """Check if a time slot is available across multiple calendars."""
        try:
            start_dt = parser.isoparse(start_time)
            end_dt = parser.isoparse(end_time)
            
            if not calendar_ids:
                calendar_ids = ['primary']
            
            items = [{"id": cal_id} for cal_id in calendar_ids]
            
            body = {
                "timeMin": start_dt.isoformat(),
                "timeMax": end_dt.isoformat(),
                "timeZone": timezone,
                "items": items
            }
            
            response = self.service.freebusy().query(body=body).execute()
            calendars = response.get("calendars", {})
            
            availability = {}
            for cal_id in calendar_ids:
                busy_times = calendars.get(cal_id, {}).get("busy", [])
                availability[cal_id] = {
                    "is_available": len(busy_times) == 0,
                    "busy_slots": busy_times
                }
            
            return availability
        except Exception as e:
            raise Exception(f"Error checking availability: {str(e)}")

    def create_event(self, 
                    start_time: str,
                    end_time: str,
                    calendar_id: str = 'primary',
                    summary: str = "Appointment Scheduling",
                    location: str = "Online",
                    description: str = "Booking your appointment.",
                    timezone: str = "America/Toronto",
                    attendees: Optional[List[str]] = None,
                    additional_context: Optional[Dict] = None) -> Dict:
        """Create a new calendar event."""
        try:
            start_dt = parser.isoparse(start_time)
            end_dt = parser.isoparse(end_time)

            if additional_context:
                context_lines = []
                for key, value in additional_context.items():
                    if value is not None:
                        label = key.replace('_', ' ').capitalize()
                        context_lines.append(f"{label}: {value}")
                
                if context_lines:
                    description += "\n\nContext:\n" + "\n".join(context_lines)

            event = {
                'summary': summary,
                'location': location,
                'description': description,
                'start': {
                    'dateTime': start_dt.isoformat(),
                    'timeZone': timezone,
                },
                'end': {
                    'dateTime': end_dt.isoformat(),
                    'timeZone': timezone,
                },
                'reminders': {'useDefault': True},
            }

            # if attendees:
            #     event['attendees'] = [{'email': email} for email in attendees]

            event_result = self.service.events().insert(
                calendarId=calendar_id,
                body=event,
                sendUpdates='all'
            ).execute()

            return event_result

        except Exception as e:
            raise Exception(f"Error creating event: {str(e)}")

    def get_event(self, event_id: str, calendar_id: str = 'primary') -> Dict:
        """Get details of a specific event."""
        try:
            return self.service.events().get(
                calendarId=calendar_id,
                eventId=event_id
            ).execute()
        except Exception as e:
            raise Exception(f"Error getting event: {str(e)}")

    def delete_event(self, event_id: str, calendar_id: str = 'primary') -> bool:
        """Delete a specific event."""
        try:
            self.service.events().delete(
                calendarId=calendar_id,
                eventId=event_id
            ).execute()
            return True
        except Exception as e:
            raise Exception(f"Error deleting event: {str(e)}")

    def list_events(self, 
                   calendar_id: str = 'primary',
                   time_min: Optional[str] = None,
                   time_max: Optional[str] = None,
                   max_results: int = 10) -> List[Dict]:
        """List events within a time range."""
        try:
            events_result = self.service.events().list(
                calendarId=calendar_id,
                timeMin=time_min,
                timeMax=time_max,
                maxResults=max_results,
                singleEvents=True,
                orderBy='startTime'
            ).execute()
            
            return events_result.get('items', [])
        except Exception as e:
            raise Exception(f"Error listing events: {str(e)}")

    def list_events_across_calendars(self,
                                   calendar_ids: List[str],
                                   time_min: Optional[str] = None,
                                   time_max: Optional[str] = None,
                                   max_results_per_calendar: int = 10) -> Dict[str, List[Dict]]:
        """List events from multiple calendars."""
        try:
            all_events = {}
            for cal_id in calendar_ids:
                events = self.list_events(
                    calendar_id=cal_id,
                    time_min=time_min,
                    time_max=time_max,
                    max_results=max_results_per_calendar
                )
                all_events[cal_id] = events
            return all_events
        except Exception as e:
            raise Exception(f"Error listing events across calendars: {str(e)}")

    def find_next_available_slots(self, 
                          start_time: str,
                          duration_minutes: int = 30,
                          calendar_id: str = 'primary',
                          max_days: int = 14,
                          timezone: str = "America/Toronto",
                          assistant_available_slots: Optional[Dict[str, List[TimeSlot]]] = None,
                          max_slots: int = 5) -> List[Dict]:
        """Find all available time slots within the next N days.
        
        Args:
            start_time: Start time in ISO format
            duration_minutes: Duration of the slot in minutes
            calendar_id: Calendar ID to check
            max_days: Maximum number of days to look ahead
            timezone: Timezone for the search
            available_slots: Dictionary of assistant availability by day
            max_slots: Maximum number of slots to return
        """
        try:
            # Validate inputs
            try:
                start_dt = parser.isoparse(start_time)
            except (ValueError, TypeError) as e:
                raise ValueError(f"Invalid start_time format: {e}")

            if not isinstance(duration_minutes, int) or duration_minutes <= 0:
                raise ValueError("duration_minutes must be a positive integer")
            if not calendar_id:
                raise ValueError("calendar_id is required")

            # Use the later of start_time or current time
            current_time = datetime.now(parser.isoparse(start_time).tzinfo)
            start_dt = max(start_dt, current_time)
            
            # Set up time range for full period
            max_end_dt = start_dt + timedelta(days=max_days)
            
            # Refresh token if needed
            if not self.credentials.valid or self.credentials.expired:
                if not self.refresh_token():
                    raise Exception("Failed to refresh token")
            
            # Get busy times for entire period in one call
            body = {
                "timeMin": start_dt.isoformat(),
                "timeMax": max_end_dt.isoformat(),
                "timeZone": timezone,
                "items": [{"id": calendar_id}]
            }
            
            try:
                response = self.service.freebusy().query(body=body).execute()
                busy_times = response.get("calendars", {}).get(calendar_id, {}).get("busy", [])
            except Exception as e:
                logger.error(f"Error checking freebusy: {str(e)}")
                raise
            
            available_slots = []
            current_dt = start_dt

            # Iterate through each day
            while current_dt < max_end_dt and len(available_slots) < max_slots:
                day_name = current_dt.strftime('%A').lower()
                
                # Skip if no provider availability for this day
                if assistant_available_slots and day_name not in assistant_available_slots:
                    current_dt += timedelta(days=1)
                    continue
                
                # Get provider's time slots for this day
                day_slots = assistant_available_slots.get(day_name, []) if assistant_available_slots else []
                
                # Filter busy times for current day
                day_busy_times = [
                    period for period in busy_times 
                    if parser.isoparse(period["start"]).date() == current_dt.date()
                ]
                
                # Sort busy times
                day_busy_times.sort(key=lambda x: parser.isoparse(x["start"]))
                
                # Process each provider time slot that matches the emergency flag
                for slot in day_slots:
                    # Convert provider slot times to datetime
                    slot_start_time = datetime.strptime(slot.start_time, "%H:%M").time()
                    slot_end_time = datetime.strptime(slot.end_time, "%H:%M").time()
                    
                    slot_start = current_dt.replace(
                        hour=slot_start_time.hour,
                        minute=slot_start_time.minute,
                        second=0
                    )
                    slot_end = current_dt.replace(
                        hour=slot_end_time.hour,
                        minute=slot_end_time.minute,
                        second=0
                    )
                    
                    # Skip if slot is in the past
                    if slot_end <= current_time:
                        continue
                    
                    # Find available periods within this provider slot
                    current_time = max(slot_start, current_dt)
                    
                    if not day_busy_times:
                        # If no busy times, split the whole provider slot into duration_minutes slots
                        current_slot_start = current_time
                        while current_slot_start + timedelta(minutes=duration_minutes) <= slot_end:
                            available_slots.append({
                                "start": current_slot_start.isoformat(),
                                "end": (current_slot_start + timedelta(minutes=duration_minutes)).isoformat(),
                                "date": current_slot_start.strftime("%Y-%m-%d"),
                            })
                            current_slot_start += timedelta(minutes=duration_minutes)
                    else:
                        # Check each period between busy times
                        for busy_period in day_busy_times:
                            busy_start = parser.isoparse(busy_period["start"])
                            busy_end = parser.isoparse(busy_period["end"])
                            
                            # If there's time before the busy period
                            if current_time < busy_start and current_time < slot_end:
                                # Split available time into duration_minutes slots
                                current_slot_start = current_time
                                while current_slot_start + timedelta(minutes=duration_minutes) <= min(busy_start, slot_end):
                                    available_slots.append({
                                        "start": current_slot_start.isoformat(),
                                        "end": (current_slot_start + timedelta(minutes=duration_minutes)).isoformat(),
                                        "date": current_slot_start.strftime("%Y-%m-%d")
                                    })
                                    current_slot_start += timedelta(minutes=duration_minutes)
                            
                            current_time = max(current_time, busy_end)
                        
                        # Add remaining time after last busy period
                        if current_time < slot_end:
                            current_slot_start = current_time
                            while current_slot_start + timedelta(minutes=duration_minutes) <= slot_end:
                                available_slots.append({
                                    "start": current_slot_start.isoformat(),
                                    "end": (current_slot_start + timedelta(minutes=duration_minutes)).isoformat(),
                                    "date": current_slot_start.strftime("%Y-%m-%d")
                                })
                                current_slot_start += timedelta(minutes=duration_minutes)
                    
                    if len(available_slots) >= max_slots:
                        break
                
                current_dt += timedelta(days=1)
                current_dt = current_dt.replace(hour=0, minute=0, second=0)

            return available_slots

        except Exception as e:
            logger.error(f"Error finding available slots: {str(e)}")
            raise

    def get_busy_times(self, calendar_id: str, start_time: str, end_time: str) -> List[Dict]:
        """Get busy times for a specific calendar."""
        try:
            return self.service.freebusy().query(
                calendarId=calendar_id,
                timeMin=start_time,
                timeMax=end_time
            ).execute()
        except Exception as e:
            raise Exception(f"Error getting busy times: {str(e)}")

    def update_event(self, event_id: str, calendar_id: str, start_time: str, end_time: str, summary: Optional[str] = None, location: Optional[str] = None, description: Optional[str] = None, timezone: str = "America/Toronto") -> Dict:
        """Update an existing calendar event."""
        try:
            event = self.get_event(event_id, calendar_id)
            # Update fields
            event['start'] = {
                'dateTime': start_time,
                'timeZone': timezone,
            }
            event['end'] = {
                'dateTime': end_time,
                'timeZone': timezone,
            }
            if summary:
                event['summary'] = summary
            if location:
                event['location'] = location
            if description:
                event['description'] = description

            updated_event = self.service.events().update(
                calendarId=calendar_id,
                eventId=event_id,
                body=event
            ).execute()
            return updated_event
        except Exception as e:
            raise Exception(f"Error updating event: {str(e)}")