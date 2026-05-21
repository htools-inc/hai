"""
SQLAlchemy async models
"""

from datetime import datetime
from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Boolean
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = "sqlite+aiosqlite:///./platform.db"

engine = create_async_engine(DATABASE_URL, echo=False)

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    
    id = Column(String, primary_key=True)
    email = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class BotInstance(Base):
    __tablename__ = "bot_instances"
    
    id = Column(String, primary_key=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    name = Column(String, nullable=False)
    business_name = Column(String, nullable=False)
    business_description = Column(Text, nullable=False)
    groq_api_key = Column(String, nullable=False)
    system_prompt = Column(Text, nullable=True)
    status = Column(String, default="disconnected")  # disconnected | connecting | connected | error
    phone_number = Column(String, nullable=True)
    session_data = Column(Text, nullable=True)  # JSON session for reconnect
    created_at = Column(DateTime, default=datetime.utcnow)

class ExceptionNumber(Base):
    __tablename__ = "exception_numbers"
    
    id = Column(String, primary_key=True)
    bot_id = Column(String, ForeignKey("bot_instances.id"), nullable=False)
    number = Column(String, nullable=False)  # e.g. "5491112345678"
    label = Column(String, nullable=True)

class RedirectNumber(Base):
    __tablename__ = "redirect_numbers"
    
    id = Column(String, primary_key=True)
    bot_id = Column(String, ForeignKey("bot_instances.id"), nullable=False)
    number = Column(String, nullable=False)
    label = Column(String, nullable=True)
    keyword = Column(String, nullable=True)  # keyword that triggers redirect, e.g. "hablar con humano"

class ConversationLog(Base):
    __tablename__ = "conversation_logs"
    
    id = Column(String, primary_key=True)
    bot_id = Column(String, ForeignKey("bot_instances.id"), nullable=False)
    contact_number = Column(String, nullable=False)
    role = Column(String, nullable=False)  # user | assistant
    message = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)
