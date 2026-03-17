from pydantic import BaseModel
from datetime import datetime
from fastapi import UploadFile


class File(BaseModel):
    id: str
    name: str
    company_id: str
    object: str = "file"
    status: str 
    original_name: str
    bytes: float
    purpose: str
    mimetype: str
    key: str
    path: str
    bucket: str
    url: str
    created_at: datetime
    updated_at: datetime
    metadata: dict