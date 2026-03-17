from abc import ABC, abstractmethod
from typing import List, Dict, Optional
from datetime import datetime

class BaseCalendarService(ABC):
    """Base class for all calendar service implementations."""
    
    @abstractmethod
    def list_calendars(self) -> List[Dict]:
        """List all calendars accessible to the user."""
        pass

    @abstractmethod
    def get_calendar(self, calendar_id: str) -> Dict:
        """Get details of a specific calendar."""
        pass

    @abstractmethod
    def create_calendar(self, summary: str, description: Optional[str] = None, timezone: str = "America/Toronto") -> Dict:
        """Create a new calendar."""
        pass

    @abstractmethod
    def delete_calendar(self, calendar_id: str) -> bool:
        """Delete a calendar."""
        pass

    @abstractmethod
    def check_availability(self, start_time: str, end_time: str, calendar_ids: Optional[List[str]] = None, timezone: str = "America/Toronto") -> Dict:
        """Check if a time slot is available across multiple calendars."""
        pass

    @abstractmethod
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
        pass

    @abstractmethod
    def get_event(self, event_id: str, calendar_id: str = 'primary') -> Dict:
        """Get details of a specific event."""
        pass

    @abstractmethod
    def delete_event(self, event_id: str, calendar_id: str = 'primary') -> bool:
        """Delete a specific event."""
        pass

    @abstractmethod
    def list_events(self, 
                   calendar_id: str = 'primary',
                   time_min: Optional[str] = None,
                   time_max: Optional[str] = None,
                   max_results: int = 10) -> List[Dict]:
        """List events within a time range."""
        pass

    @abstractmethod
    def list_events_across_calendars(self,
                                   calendar_ids: List[str],
                                   time_min: Optional[str] = None,
                                   time_max: Optional[str] = None,
                                   max_results_per_calendar: int = 10) -> Dict[str, List[Dict]]:
        """List events from multiple calendars."""
        pass

    @abstractmethod
    def refresh_token(self) -> bool:
        """Refresh the authentication token if needed."""
        pass

    @abstractmethod
    def check_connection(self) -> bool:
        """Check if the calendar connection is still valid."""
        pass 