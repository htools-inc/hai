from pydantic import BaseModel, EmailStr
from typing import Optional, Any, Dict

class UserRegister(BaseModel):
    email: str
    password: str
    name: str

class UserLogin(BaseModel):
    email: str
    password: str

class TokenResponse(BaseModel):
    token: str
    user: Dict[str, Any]

class BotCreate(BaseModel):
    name: str
    business_name: str
    business_description: str
    groq_api_key: str
    system_prompt: Optional[str] = None

class BotUpdate(BaseModel):
    name: Optional[str] = None
    business_name: Optional[str] = None
    business_description: Optional[str] = None
    groq_api_key: Optional[str] = None
    system_prompt: Optional[str] = None

class ExceptionNumberCreate(BaseModel):
    number: str
    label: Optional[str] = None

class RedirectNumberCreate(BaseModel):
    number: str
    label: Optional[str] = None
    keyword: Optional[str] = None
