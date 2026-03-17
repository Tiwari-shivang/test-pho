from pydantic import BaseModel
from typing import Optional, List, Dict, Literal
from datetime import datetime

class JsonSchema(BaseModel):
    type: str
    description: Optional[str] = None
    enum: Optional[List[str]] = None

class Folder(BaseModel):
    id: str
    name: str
    company_id: str
    is_default: Optional[bool] = False
    properties: Optional[Dict[str, JsonSchema]] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class CreateFolder(BaseModel):
    name: str
    properties: Optional[Dict[str, JsonSchema]] = None

class UpdateFolder(BaseModel):
    name: Optional[str] = None
    properties: Optional[Dict[str, JsonSchema]] = None

class CloneFolder(BaseModel):
    name: Optional[str] = None