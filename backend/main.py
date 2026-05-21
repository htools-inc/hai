"""
WhatsApp AI Customer Service Platform
Backend: FastAPI + SQLite + Neonize + Groq
"""

import asyncio
import os
import json
import uuid
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional, List
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Depends, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select, update
import uvicorn

from database import Base, User, BotInstance, ExceptionNumber, RedirectNumber, engine
from schemas import (
    UserRegister, UserLogin, BotCreate, BotUpdate,
    ExceptionNumberCreate, RedirectNumberCreate, TokenResponse
)
from auth import create_token, verify_token, hash_password, verify_password
from bot_manager import BotManager

# Global bot manager
bot_manager = BotManager()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    # Resume active bots on startup
    asyncio.create_task(bot_manager.resume_active_bots())
    yield
    # Cleanup
    await bot_manager.shutdown_all()

app = FastAPI(title="WhatsApp AI Platform", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend
app.mount("/static", StaticFiles(directory="../frontend"), name="static")

AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session

async def get_current_user(token: str, db: AsyncSession = Depends(get_db)):
    user_id = verify_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Token inválido")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="Usuario no encontrado")
    return user

# ──────────────────────────────────────────────
# AUTH ROUTES
# ──────────────────────────────────────────────

@app.post("/api/auth/register", response_model=TokenResponse)
async def register(data: UserRegister, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == data.email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email ya registrado")
    
    user = User(
        id=str(uuid.uuid4()),
        email=data.email,
        password_hash=hash_password(data.password),
        name=data.name,
        created_at=datetime.utcnow()
    )
    db.add(user)
    await db.commit()
    
    token = create_token(user.id)
    return {"token": token, "user": {"id": user.id, "email": user.email, "name": user.name}}

@app.post("/api/auth/login", response_model=TokenResponse)
async def login(data: UserLogin, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == data.email))
    user = result.scalar_one_or_none()
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Credenciales inválidas")
    
    token = create_token(user.id)
    return {"token": token, "user": {"id": user.id, "email": user.email, "name": user.name}}

# ──────────────────────────────────────────────
# BOT ROUTES
# ──────────────────────────────────────────────

@app.get("/api/bots")
async def get_bots(token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(select(BotInstance).where(BotInstance.user_id == user.id))
    bots = result.scalars().all()
    
    bot_list = []
    for bot in bots:
        status = bot_manager.get_status(bot.id)
        bot_dict = {
            "id": bot.id,
            "name": bot.name,
            "business_name": bot.business_name,
            "status": status,
            "phone": bot.phone_number,
            "created_at": bot.created_at.isoformat() if bot.created_at else None,
        }
        bot_list.append(bot_dict)
    return bot_list

@app.post("/api/bots")
async def create_bot(data: BotCreate, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    
    bot = BotInstance(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=data.name,
        business_name=data.business_name,
        business_description=data.business_description,
        groq_api_key=data.groq_api_key,
        system_prompt=data.system_prompt,
        status="disconnected",
        created_at=datetime.utcnow()
    )
    db.add(bot)
    await db.commit()
    return {"id": bot.id, "name": bot.name, "status": "disconnected"}

@app.put("/api/bots/{bot_id}")
async def update_bot(bot_id: str, data: BotUpdate, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(BotInstance).where(BotInstance.id == bot_id, BotInstance.user_id == user.id)
    )
    bot = result.scalar_one_or_none()
    if not bot:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    
    for field, value in data.dict(exclude_none=True).items():
        setattr(bot, field, value)
    await db.commit()
    return {"success": True}

@app.delete("/api/bots/{bot_id}")
async def delete_bot(bot_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(BotInstance).where(BotInstance.id == bot_id, BotInstance.user_id == user.id)
    )
    bot = result.scalar_one_or_none()
    if not bot:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    
    await bot_manager.stop_bot(bot_id)
    await db.delete(bot)
    await db.commit()
    return {"success": True}

@app.post("/api/bots/{bot_id}/start")
async def start_bot(bot_id: str, token: str, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(BotInstance).where(BotInstance.id == bot_id, BotInstance.user_id == user.id)
    )
    bot = result.scalar_one_or_none()
    if not bot:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    
    background_tasks.add_task(bot_manager.start_bot, bot_id, bot)
    return {"success": True, "message": "Bot iniciando..."}

@app.post("/api/bots/{bot_id}/stop")
async def stop_bot(bot_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(BotInstance).where(BotInstance.id == bot_id, BotInstance.user_id == user.id)
    )
    bot = result.scalar_one_or_none()
    if not bot:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    
    await bot_manager.stop_bot(bot_id)
    await db.execute(
        update(BotInstance).where(BotInstance.id == bot_id).values(status="disconnected")
    )
    await db.commit()
    return {"success": True}

@app.get("/api/bots/{bot_id}/qr")
async def get_qr(bot_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(BotInstance).where(BotInstance.id == bot_id, BotInstance.user_id == user.id)
    )
    bot = result.scalar_one_or_none()
    if not bot:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    
    qr_data = bot_manager.get_qr(bot_id)
    return {"qr": qr_data, "status": bot_manager.get_status(bot_id)}

# ──────────────────────────────────────────────
# EXCEPTION NUMBERS
# ──────────────────────────────────────────────

@app.get("/api/bots/{bot_id}/exceptions")
async def get_exceptions(bot_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(ExceptionNumber).where(ExceptionNumber.bot_id == bot_id)
    )
    return [{"id": e.id, "number": e.number, "label": e.label} for e in result.scalars().all()]

@app.post("/api/bots/{bot_id}/exceptions")
async def add_exception(bot_id: str, data: ExceptionNumberCreate, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    exc = ExceptionNumber(
        id=str(uuid.uuid4()),
        bot_id=bot_id,
        number=data.number,
        label=data.label
    )
    db.add(exc)
    await db.commit()
    bot_manager.refresh_config(bot_id)
    return {"id": exc.id, "number": exc.number}

@app.delete("/api/bots/{bot_id}/exceptions/{exc_id}")
async def delete_exception(bot_id: str, exc_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(ExceptionNumber).where(ExceptionNumber.id == exc_id, ExceptionNumber.bot_id == bot_id)
    )
    exc = result.scalar_one_or_none()
    if exc:
        await db.delete(exc)
        await db.commit()
        bot_manager.refresh_config(bot_id)
    return {"success": True}

# ──────────────────────────────────────────────
# REDIRECT NUMBERS
# ──────────────────────────────────────────────

@app.get("/api/bots/{bot_id}/redirects")
async def get_redirects(bot_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(RedirectNumber).where(RedirectNumber.bot_id == bot_id)
    )
    return [{"id": r.id, "number": r.number, "label": r.label, "keyword": r.keyword} for r in result.scalars().all()]

@app.post("/api/bots/{bot_id}/redirects")
async def add_redirect(bot_id: str, data: RedirectNumberCreate, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    redir = RedirectNumber(
        id=str(uuid.uuid4()),
        bot_id=bot_id,
        number=data.number,
        label=data.label,
        keyword=data.keyword
    )
    db.add(redir)
    await db.commit()
    bot_manager.refresh_config(bot_id)
    return {"id": redir.id, "number": redir.number}

@app.delete("/api/bots/{bot_id}/redirects/{redir_id}")
async def delete_redirect(bot_id: str, redir_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(RedirectNumber).where(RedirectNumber.id == redir_id, RedirectNumber.bot_id == bot_id)
    )
    redir = result.scalar_one_or_none()
    if redir:
        await db.delete(redir)
        await db.commit()
        bot_manager.refresh_config(bot_id)
    return {"success": True}

# ──────────────────────────────────────────────
# WEBSOCKET for real-time QR + status
# ──────────────────────────────────────────────

@app.websocket("/ws/{bot_id}")
async def websocket_endpoint(websocket: WebSocket, bot_id: str):
    await websocket.accept()
    bot_manager.register_ws(bot_id, websocket)
    try:
        while True:
            await asyncio.sleep(1)
            status = bot_manager.get_status(bot_id)
            qr = bot_manager.get_qr(bot_id)
            await websocket.send_json({"status": status, "qr": qr})
    except WebSocketDisconnect:
        bot_manager.unregister_ws(bot_id, websocket)

@app.get("/api/bots/{bot_id}/full")
async def get_bot_full(bot_id: str, token: str, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(token, db)
    result = await db.execute(
        select(BotInstance).where(BotInstance.id == bot_id, BotInstance.user_id == user.id)
    )
    bot = result.scalar_one_or_none()
    if not bot:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    return {
        "id": bot.id, "name": bot.name, "business_name": bot.business_name,
        "business_description": bot.business_description,
        "groq_api_key": bot.groq_api_key, "system_prompt": bot.system_prompt,
        "status": bot.status, "phone": bot.phone_number,
    }

@app.get("/api/health")
async def health():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}

@app.get("/")
async def root():
    return FileResponse("../frontend/index.html")

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
