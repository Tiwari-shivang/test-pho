from pydantic import BaseModel, field_validator
from typing import Optional, List
from datetime import time

class TimeSlot(BaseModel):
    start_time: str  # Store as "HH:MM" format
    end_time: str    # Store as "HH:MM" format

    @field_validator('start_time', 'end_time')
    @classmethod
    def validate_time_format(cls, v: str):
        try:
            # Validate time format
            time.fromisoformat(v)
            return v
        except ValueError:
            raise ValueError('Time must be in HH:MM format')

    @field_validator('end_time')
    @classmethod
    def validate_end_time(cls, end_time: str, info):
        start_time = info.data.get('start_time')
        if start_time and time.fromisoformat(end_time) <= time.fromisoformat(start_time):
            raise ValueError('End time must be after start time')
        return end_time

    def get_start_time(self) -> time:
        return time.fromisoformat(self.start_time)

    def get_end_time(self) -> time:
        return time.fromisoformat(self.end_time)

class AvailabilitySchedule(BaseModel):
    monday: Optional[List[TimeSlot]] = None
    tuesday: Optional[List[TimeSlot]] = None
    wednesday: Optional[List[TimeSlot]] = None
    thursday: Optional[List[TimeSlot]] = None
    friday: Optional[List[TimeSlot]] = None
    saturday: Optional[List[TimeSlot]] = None
    sunday: Optional[List[TimeSlot]] = None 