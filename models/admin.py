from pydantic import BaseModel
from datetime import datetime
from typing import List

class Admin(BaseModel):
    id: str
    email: str
    password: str
    created_at: datetime
    first_name: str = ""
    last_name: str = ""
    phone_number: str = ""

class AddAdmin(BaseModel):
    email: str
    first_name: str = ""
    last_name: str = ""
    phone_number: str = ""
    password: str = ""

class UpdateAdmin(BaseModel):
    first_name: str = ""
    last_name: str = ""
    phone_number: str = ""

class UpdateAdminPassword(BaseModel):
    old_password: str = ""
    new_password: str = ""

class AdminList(BaseModel):
    id: str
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    phone_number: str = ""
    created_at: datetime


