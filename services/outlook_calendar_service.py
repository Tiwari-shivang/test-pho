import os
import requests
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from dateutil import parser
from services.base_calendar_service import BaseCalendarService
from models.assistant import TimeSlot

logger = logging.getLogger(__name__)

class OutlookCalendarService(BaseCalendarService):
    def __init__(self, access_token: Optional[str] = None, refresh_token: Optional[str] = None, client_id: str = None, client_secret: str = None, tenant_id: str = None, user_id: str = None):
        self.CLIENT_ID = client_id or os.getenv('OUTLOOK_CLIENT_ID')
        self.CLIENT_SECRET = client_secret or os.getenv('OUTLOOK_CLIENT_SECRET')
        self.TENANT_ID = tenant_id or os.getenv('OUTLOOK_TENANT_ID')
        self.USER_ID = user_id or os.getenv('OUTLOOK_USER_ID')  # Add fallback for user_id
        self.AUTHORITY_URL = f'https://login.microsoftonline.com/common'
        self.SCOPES = ['offline_access openid profile https://graph.microsoft.com/Calendars.Read https://graph.microsoft.com/Calendars.ReadWrite https://graph.microsoft.com/User.Read']
        self.access_token = access_token
        self.refresh_token = refresh_token
        
        # First check if we have an access token
        if not self.access_token and self.CLIENT_ID and self.CLIENT_SECRET and self.TENANT_ID:
            try:
                self.access_token = self._get_access_token()
            except Exception as e:
                logger.error(f"Failed to get access token during initialization: {e}")
                # Don't raise here, let the calling code handle token refresh
        
        # Now check if the token is valid, and refresh if needed
        if self.access_token and self.refresh_token:
            try:
                if not self.check_connection():
                    logger.warning("Access token expired during initialization, attempting refresh...")
                    if not self.refresh_token_method():
                        logger.error("Failed to refresh token during initialization")
            except Exception as e:
                logger.error(f"Error checking/refreshing token during initialization: {e}")
                # Don't raise here, let the calling code handle token refresh

    def _get_access_token(self) -> str:
        import msal
        app = msal.ConfidentialClientApplication(
            self.CLIENT_ID,
            authority=self.AUTHORITY_URL,
            client_credential=self.CLIENT_SECRET,
        )
        result = app.acquire_token_for_client(scopes=self.SCOPES)
        if "access_token" in result:
            return result['access_token']
        else:
            logger.error(f"Error obtaining access token: {result}")
            raise Exception("Could not acquire access token")

    def refresh_token_method(self) -> bool:
        """Refresh the access token using the refresh token."""
        try:
            if not self.refresh_token:
                logger.error("No refresh token available")
                return False
                
            # Use the standard OAuth2 refresh token flow for user-delegated tokens
            token_data = {
                'client_id': self.CLIENT_ID,
                'client_secret': self.CLIENT_SECRET,
                'refresh_token': self.refresh_token,
                'grant_type': 'refresh_token',
                'scope': 'offline_access openid profile https://graph.microsoft.com/Calendars.Read https://graph.microsoft.com/Calendars.ReadWrite https://graph.microsoft.com/User.Read'
            }
            
            response = requests.post(
                f"https://login.microsoftonline.com/common/oauth2/v2.0/token",
                data=token_data,
                headers={'Content-Type': 'application/x-www-form-urlencoded'},
                timeout=10
            )
            
            if response.status_code == 200:
                tokens = response.json()
                self.access_token = tokens.get('access_token')
                # Update refresh token if a new one is provided
                new_refresh_token = tokens.get('refresh_token')
                if new_refresh_token:
                    self.refresh_token = new_refresh_token
                logger.info("Successfully refreshed Outlook access token")
                return True
            else:
                logger.error(f"Failed to refresh token: {response.status_code} - {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"Error refreshing token: {str(e)}")
            return False

    def refresh_token(self) -> bool:
        """Implement the abstract method from BaseCalendarService."""
        return self.refresh_token_method()

    def refresh_access_token(self) -> bool:
        # Delegate to the proper refresh method
        return self.refresh_token_method()

    def check_connection(self) -> bool:
        try:
            # Use 'me' endpoint for user-delegated tokens instead of specific user ID
            url = "https://graph.microsoft.com/v1.0/me/calendars"
            headers = {"Authorization": f"Bearer {self.access_token}"}
            response = requests.get(url, headers=headers)
            return response.status_code == 200
        except Exception:
            return False

    def list_calendars(self) -> List[Dict]:
        url = "https://graph.microsoft.com/v1.0/me/calendars"
        headers = {"Authorization": f"Bearer {self.access_token}"}
        response = requests.get(url, headers=headers)

        if response.status_code == 200:
            return response.json().get('value', [])
        else:
            raise Exception(f"Error listing calendars: {response.text}")

    def get_calendar(self, calendar_id: str) -> Dict:
        url = f"https://graph.microsoft.com/v1.0/me/calendars/{calendar_id}"
        headers = {"Authorization": f"Bearer {self.access_token}"}
        response = requests.get(url, headers=headers)
        if response.status_code == 200:
            return response.json()
        else:
            raise Exception(f"Error getting calendar: {response.text}")

    def create_calendar(self, summary: str, description: Optional[str] = None, timezone: str = "America/Toronto") -> Dict:
        url = "https://graph.microsoft.com/v1.0/me/calendars"
        headers = {"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"}
        body = {"name": summary}
        response = requests.post(url, headers=headers, json=body)
        if response.status_code in (200, 201):
            return response.json()
        else:
            raise Exception(f"Error creating calendar: {response.text}")

    def delete_calendar(self, calendar_id: str) -> bool:
        url = f"https://graph.microsoft.com/v1.0/me/calendars/{calendar_id}"
        headers = {"Authorization": f"Bearer {self.access_token}"}
        response = requests.delete(url, headers=headers)
        if response.status_code == 204:
            return True
        else:
            raise Exception(f"Error deleting calendar: {response.text}")

    def check_availability(self, start_time: str, end_time: str, calendar_ids: Optional[List[str]] = None, timezone: str = "America/Toronto") -> Dict:
        # Microsoft Graph API: /me/calendar/getSchedule
        url = "https://graph.microsoft.com/v1.0/me/calendar/getSchedule"
        headers = {"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"}
        if not calendar_ids:
            calendar_ids = ["primary"]  # Use "primary" instead of user_id
        body = {
            "schedules": calendar_ids,
            "startTime": {"dateTime": start_time, "timeZone": timezone},
            "endTime": {"dateTime": end_time, "timeZone": timezone},
            "availabilityViewInterval": 30
        }
        response = requests.post(url, headers=headers, json=body)
        if response.status_code == 200:
            # Parse response to match GoogleCalendarService output
            data = response.json().get('value', [])
            availability = {}
            for sched in data:
                busy_slots = sched.get('scheduleItems', [])
                availability[sched['scheduleId']] = {
                    "is_available": len(busy_slots) == 0,
                    "busy_slots": busy_slots
                }
            return availability
        else:
            raise Exception(f"Error checking availability: {response.text}")

    def create_event(self, 
                    start_time: str,
                    end_time: str,
                    calendar_id: str = None,
                    summary: str = "Appointment Scheduling",
                    location: str = "Online",
                    description: str = "Booking your appointment.",
                    timezone: str = "America/Toronto",
                    attendees: Optional[List[str]] = None,
                    additional_context: Optional[Dict] = None) -> Dict:
        if not calendar_id:
            calendar_id = 'primary'
        url = f"https://graph.microsoft.com/v1.0/me/calendars/{calendar_id}/events"
        headers = {"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"}
        event = {
            "subject": summary,
            "body": {"contentType": "HTML", "content": description},
            "start": {"dateTime": start_time, "timeZone": timezone},
            "end": {"dateTime": end_time, "timeZone": timezone},
            "location": {"displayName": location},
        }
        if attendees:
            event["attendees"] = [{"emailAddress": {"address": email}, "type": "required"} for email in attendees]
        if additional_context:
            event["body"]["content"] += "\n\nContext:\n" + "\n".join(f"{k}: {v}" for k, v in additional_context.items() if v is not None)
        response = requests.post(url, headers=headers, json=event)
        if response.status_code in (200, 201):
            return response.json()
        else:
            raise Exception(f"Error creating event: {response.text}")

    def get_event(self, event_id: str, calendar_id: str = None) -> Dict:
        if not calendar_id:
            calendar_id = 'primary'
        url = f"https://graph.microsoft.com/v1.0/me/calendars/{calendar_id}/events/{event_id}"
        headers = {"Authorization": f"Bearer {self.access_token}"}
        response = requests.get(url, headers=headers)
        if response.status_code == 200:
            return response.json()
        else:
            raise Exception(f"Error getting event: {response.text}")

    def delete_event(self, event_id: str, calendar_id: str = None) -> bool:
        if not calendar_id:
            calendar_id = 'primary'
        url = f"https://graph.microsoft.com/v1.0/me/calendars/{calendar_id}/events/{event_id}"
        headers = {"Authorization": f"Bearer {self.access_token}"}
        response = requests.delete(url, headers=headers)
        if response.status_code == 204:
            return True
        else:
            raise Exception(f"Error deleting event: {response.text}")

    def list_events(self, 
                   calendar_id: str = None,
                   time_min: Optional[str] = None,
                   time_max: Optional[str] = None,
                   max_results: int = 10) -> List[Dict]:
        if not calendar_id:
            calendar_id = 'primary'
        url = f"https://graph.microsoft.com/v1.0/me/calendars/{calendar_id}/events"
        headers = {"Authorization": f"Bearer {self.access_token}"}
        params = {"$top": max_results}
        if time_min:
            params["$filter"] = f"start/dateTime ge '{time_min}'"
        if time_max:
            if "$filter" in params:
                params["$filter"] += f" and end/dateTime le '{time_max}'"
            else:
                params["$filter"] = f"end/dateTime le '{time_max}'"
        response = requests.get(url, headers=headers, params=params)
        if response.status_code == 200:
            return response.json().get('value', [])
        else:
            raise Exception(f"Error listing events: {response.text}")

    def list_events_across_calendars(self,
                                   calendar_ids: List[str],
                                   time_min: Optional[str] = None,
                                   time_max: Optional[str] = None,
                                   max_results_per_calendar: int = 10) -> Dict[str, List[Dict]]:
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
            if not self.access_token:
                if not self.refresh_access_token():
                    raise Exception("Failed to refresh token")
            
            # Get busy times for entire period using Microsoft Graph API
            url = "https://graph.microsoft.com/v1.0/me/calendar/getSchedule"
            headers = {"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"}
            body = {
                "schedules": [calendar_id],
                "startTime": {"dateTime": start_dt.isoformat(), "timeZone": timezone},
                "endTime": {"dateTime": max_end_dt.isoformat(), "timeZone": timezone},
                "availabilityViewInterval": 30
            }
            
            try:
                response = requests.post(url, headers=headers, json=body)
                if response.status_code != 200:
                    raise Exception(f"Error checking schedule: {response.text}")
                
                data = response.json().get('value', [])
                if not data:
                    busy_times = []
                else:
                    schedule_data = data[0]
                    busy_times = schedule_data.get('scheduleItems', [])
            except Exception as e:
                logger.error(f"Error checking schedule: {str(e)}")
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
                    if parser.isoparse(period["start"]["dateTime"]).date() == current_dt.date()
                ]
                
                # Sort busy times
                day_busy_times.sort(key=lambda x: parser.isoparse(x["start"]["dateTime"]))
                
                # Process each provider time slot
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
                            busy_start = parser.isoparse(busy_period["start"]["dateTime"])
                            busy_end = parser.isoparse(busy_period["end"]["dateTime"])
                            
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
            url = "https://graph.microsoft.com/v1.0/me/calendar/getSchedule"
            headers = {"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"}
            body = {
                "schedules": [calendar_id],
                "startTime": {"dateTime": start_time, "timeZone": "UTC"},
                "endTime": {"dateTime": end_time, "timeZone": "UTC"},
                "availabilityViewInterval": 30
            }
            response = requests.post(url, headers=headers, json=body)
            if response.status_code == 200:
                data = response.json().get('value', [])
                if data:
                    return data[0].get('scheduleItems', [])
                return []
            else:
                raise Exception(f"Error getting busy times: {response.text}")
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
                event['subject'] = summary
            if location:
                event['location'] = {'displayName': location}
            if description:
                event['body'] = {'contentType': 'HTML', 'content': description}

            url = f"https://graph.microsoft.com/v1.0/me/calendars/{calendar_id}/events/{event_id}"
            headers = {"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"}
            response = requests.patch(url, headers=headers, json=event)
            if response.status_code == 200:
                return response.json()
            else:
                raise Exception(f"Error updating event: {response.text}")
        except Exception as e:
            raise Exception(f"Error updating event: {str(e)}") 