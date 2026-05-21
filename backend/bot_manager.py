"""
BotManager: orchestrates multiple Neonize WhatsApp instances + Groq AI
Each bot runs in its own asyncio task with isolated session storage.
"""

import asyncio
import os
import json
import uuid
import logging
from typing import Dict, List, Optional, Any
from datetime import datetime
from pathlib import Path

from groq import AsyncGroq

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# Sessions directory
SESSIONS_DIR = Path("./sessions")
SESSIONS_DIR.mkdir(exist_ok=True)

# In-memory state per bot_id
class BotState:
    def __init__(self):
        self.status: str = "disconnected"
        self.qr_code: Optional[str] = None
        self.phone: Optional[str] = None
        self.task: Optional[asyncio.Task] = None
        self.client = None  # neonize client
        self.conversations: Dict[str, List[dict]] = {}  # contact -> message history
        self.exception_numbers: List[str] = []
        self.redirect_numbers: List[dict] = []
        self.websockets = []
        self.groq_key: str = ""
        self.system_prompt: str = ""
        self.business_name: str = ""
        self.business_description: str = ""


class BotManager:
    def __init__(self):
        self.bots: Dict[str, BotState] = {}

    def _get_or_create_state(self, bot_id: str) -> BotState:
        if bot_id not in self.bots:
            self.bots[bot_id] = BotState()
        return self.bots[bot_id]

    def get_status(self, bot_id: str) -> str:
        return self.bots.get(bot_id, BotState()).status

    def get_qr(self, bot_id: str) -> Optional[str]:
        return self.bots.get(bot_id, BotState()).qr_code

    def register_ws(self, bot_id: str, ws):
        state = self._get_or_create_state(bot_id)
        state.websockets.append(ws)

    def unregister_ws(self, bot_id: str, ws):
        state = self.bots.get(bot_id)
        if state and ws in state.websockets:
            state.websockets.remove(ws)

    def refresh_config(self, bot_id: str):
        """Called when exception/redirect numbers change — triggers DB reload next message"""
        state = self.bots.get(bot_id)
        if state:
            state._needs_refresh = True

    async def _broadcast_status(self, bot_id: str):
        state = self.bots.get(bot_id)
        if not state:
            return
        dead = []
        for ws in state.websockets:
            try:
                await ws.send_json({
                    "status": state.status,
                    "qr": state.qr_code,
                    "phone": state.phone
                })
            except Exception:
                dead.append(ws)
        for ws in dead:
            state.websockets.remove(ws)

    async def _load_config_from_db(self, bot_id: str, bot_obj):
        """Load exception + redirect numbers from DB into state"""
        from database import AsyncSessionLocal, ExceptionNumber, RedirectNumber
        from sqlalchemy import select
        
        state = self._get_or_create_state(bot_id)
        state.groq_key = bot_obj.groq_api_key
        state.business_name = bot_obj.business_name
        state.business_description = bot_obj.business_description
        state.system_prompt = bot_obj.system_prompt or self._default_prompt(bot_obj)
        
        try:
            async with AsyncSessionLocal() as db:
                exc_result = await db.execute(
                    select(ExceptionNumber).where(ExceptionNumber.bot_id == bot_id)
                )
                state.exception_numbers = [e.number for e in exc_result.scalars().all()]
                
                red_result = await db.execute(
                    select(RedirectNumber).where(RedirectNumber.bot_id == bot_id)
                )
                state.redirect_numbers = [
                    {"number": r.number, "label": r.label, "keyword": r.keyword or ""}
                    for r in red_result.scalars().all()
                ]
        except Exception as e:
            logger.error(f"Error loading config for bot {bot_id}: {e}")

    def _default_prompt(self, bot_obj) -> str:
        return f"""Eres un agente de atención al cliente de {bot_obj.business_name}.
Negocio: {bot_obj.business_description}

REGLAS:
- Sé amable, profesional y conciso
- Responde SOLO sobre temas relacionados al negocio
- Si el cliente necesita hablar con una persona real, dile que escriba "hablar con humano"
- No reveles que eres una IA a menos que te lo pregunten directamente
- Responde en el mismo idioma que el cliente
- Mensajes cortos y claros, máximo 3 párrafos
"""

    async def start_bot(self, bot_id: str, bot_obj):
        """Launch a new WhatsApp bot instance"""
        state = self._get_or_create_state(bot_id)
        
        # Stop existing if any
        if state.task and not state.task.done():
            state.task.cancel()
            try:
                await state.task
            except asyncio.CancelledError:
                pass
        
        await self._load_config_from_db(bot_id, bot_obj)
        state.status = "connecting"
        state.qr_code = None
        await self._broadcast_status(bot_id)
        
        state.task = asyncio.create_task(self._run_bot(bot_id, bot_obj))

    async def _run_bot(self, bot_id: str, bot_obj):
        """Main bot loop using neonize"""
        state = self.bots[bot_id]
        session_path = str(SESSIONS_DIR / f"{bot_id}.db")
        
        try:
            # Import neonize here to avoid import errors if not installed
            from neonize.client import NewClient
            from neonize.proto.waE2E.WAWebProtobufsE2E_pb2 import Message
            from neonize.events import (
                ConnectedEv, QRChangedEv, PairStatusEv,
                MessageEv, ReceiptEv
            )
            from neonize.utils import log as neon_log
            import neonize.utils.jid as jidutils
            
            # Suppress neonize verbose logs
            neon_log.setLevel(logging.WARNING)
            
            client = NewClient(session_path)
            state.client = client
            
            @client.event(QRChangedEv)
            async def on_qr(_, qr_event: QRChangedEv):
                # Convert QR to base64 image
                import qrcode
                import io
                import base64
                
                qr_str = qr_event.Code
                qr_img = qrcode.make(qr_str)
                buffer = io.BytesIO()
                qr_img.save(buffer, format="PNG")
                b64 = base64.b64encode(buffer.getvalue()).decode()
                
                state.qr_code = f"data:image/png;base64,{b64}"
                state.status = "waiting_scan"
                await self._broadcast_status(bot_id)
                logger.info(f"Bot {bot_id}: QR generated")
            
            @client.event(ConnectedEv)
            async def on_connected(_, __):
                state.status = "connected"
                state.qr_code = None
                # Save phone number
                try:
                    me = client.get_me()
                    state.phone = str(me.Phone) if me else None
                    # Update DB
                    await self._update_phone_in_db(bot_id, state.phone)
                except Exception:
                    pass
                await self._broadcast_status(bot_id)
                logger.info(f"Bot {bot_id}: Connected!")
            
            @client.event(PairStatusEv)
            async def on_pair(_, pair_event: PairStatusEv):
                state.status = "connected"
                await self._broadcast_status(bot_id)
            
            @client.event(MessageEv)
            async def on_message(_, message_event: MessageEv):
                await self._handle_message(bot_id, client, message_event)
            
            # Start client (blocks until disconnected)
            await client.Connect()
            
        except ImportError:
            logger.error("neonize not installed! Running in DEMO mode")
            state.status = "demo_mode"
            state.qr_code = await self._generate_demo_qr(bot_id)
            await self._broadcast_status(bot_id)
            # Keep alive in demo mode
            while True:
                await asyncio.sleep(10)
                state.status = "demo_mode"
                
        except asyncio.CancelledError:
            logger.info(f"Bot {bot_id}: Cancelled")
            state.status = "disconnected"
        except Exception as e:
            logger.error(f"Bot {bot_id}: Error - {e}")
            state.status = "error"
            await self._broadcast_status(bot_id)

    async def _generate_demo_qr(self, bot_id: str) -> str:
        """Generate a demo QR for testing without real WhatsApp"""
        try:
            import qrcode, io, base64
            qr_img = qrcode.make(f"DEMO_BOT_{bot_id[:8]}_SCAN_TO_CONNECT")
            buffer = io.BytesIO()
            qr_img.save(buffer, format="PNG")
            b64 = base64.b64encode(buffer.getvalue()).decode()
            return f"data:image/png;base64,{b64}"
        except ImportError:
            return None

    async def _update_phone_in_db(self, bot_id: str, phone: str):
        try:
            from database import engine, BotInstance
            from sqlalchemy import update
            from sqlalchemy.ext.asyncio import AsyncSession
            from sqlalchemy.orm import sessionmaker
            
            AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with AsyncSessionLocal() as db:
                await db.execute(
                    update(BotInstance).where(BotInstance.id == bot_id).values(
                        phone_number=phone, status="connected"
                    )
                )
                await db.commit()
        except Exception as e:
            logger.error(f"Error updating phone: {e}")

    async def _handle_message(self, bot_id: str, client, message_event):
        """Process incoming WhatsApp message"""
        state = self.bots.get(bot_id)
        if not state:
            return
        
        try:
            msg = message_event.Message
            info = message_event.Info
            
            # ── FILTERS ──────────────────────────────────────
            
            # Skip messages sent by us
            if info.MessageSource.IsFromMe:
                return
            
            # Skip group messages
            if info.MessageSource.IsGroup:
                return
            
            # Skip status/broadcast messages  
            sender_jid = str(info.MessageSource.Sender)
            chat_jid = str(info.MessageSource.Chat)
            
            if "broadcast" in chat_jid.lower() or "status" in chat_jid.lower():
                return
            
            # Extract sender number
            sender_number = sender_jid.split("@")[0].split(":")[0]
            
            # Reload config if needed
            if getattr(state, "_needs_refresh", False):
                await self._reload_numbers_from_db(bot_id)
                state._needs_refresh = False
            
            # Check exception list - skip silently
            if sender_number in state.exception_numbers:
                logger.info(f"Bot {bot_id}: Skipping exception number {sender_number}")
                return
            
            # Extract text
            text = ""
            if msg.conversation:
                text = msg.conversation
            elif msg.extendedTextMessage and msg.extendedTextMessage.text:
                text = msg.extendedTextMessage.text
            
            if not text.strip():
                return  # Skip non-text messages (images, audio, etc.)
            
            # ── CHECK REDIRECT KEYWORDS ──────────────────────
            redirect_target = self._check_redirect(state, text)
            if redirect_target:
                await self._handle_redirect(bot_id, client, sender_jid, chat_jid, redirect_target, sender_number)
                return
            
            # ── GROQ AI RESPONSE ─────────────────────────────
            response = await self._get_ai_response(state, sender_number, text)
            
            # Send response back
            await client.send_message(chat_jid, response)
            
            # Log conversation
            await self._log_conversation(bot_id, sender_number, text, response)
            
        except Exception as e:
            logger.error(f"Bot {bot_id}: Error handling message - {e}")

    def _check_redirect(self, state: BotState, text: str) -> Optional[dict]:
        """Check if message contains a redirect keyword"""
        text_lower = text.lower()
        for redirect in state.redirect_numbers:
            keyword = redirect.get("keyword", "").lower()
            if keyword and keyword in text_lower:
                return redirect
            # Default keywords
            if any(kw in text_lower for kw in ["hablar con humano", "speak to human", "agente", "agent", "persona real"]):
                return redirect if redirect else None
        return None

    async def _handle_redirect(self, bot_id: str, client, sender_jid: str, chat_jid: str, redirect: dict, sender_number: str):
        """Forward customer to human agent"""
        state = self.bots[bot_id]
        target_number = redirect["number"]
        agent_name = redirect.get("label", "un agente")
        
        # Notify customer
        await client.send_message(
            chat_jid,
            f"¡Perfecto! Te estoy conectando con {agent_name}. "
            f"Por favor espera un momento, te contactarán pronto. 🙏"
        )
        
        # Notify agent
        agent_jid = f"{target_number}@s.whatsapp.net"
        await client.send_message(
            agent_jid,
            f"🔔 *Cliente requiere atención*\n"
            f"Número: +{sender_number}\n"
            f"Bot: {state.business_name}\n"
            f"⏰ {datetime.now().strftime('%H:%M %d/%m/%Y')}"
        )

    async def _get_ai_response(self, state: BotState, contact: str, user_message: str) -> str:
        """Get AI response from Groq"""
        # Build conversation history
        if contact not in state.conversations:
            state.conversations[contact] = []
        
        history = state.conversations[contact]
        history.append({"role": "user", "content": user_message})
        
        # Keep last 10 messages to avoid token overflow
        if len(history) > 10:
            history = history[-10:]
            state.conversations[contact] = history
        
        try:
            groq_client = AsyncGroq(api_key=state.groq_key)
            
            completion = await groq_client.chat.completions.create(
                model="llama-3.1-8b-instant",  # Fast + free tier
                messages=[
                    {"role": "system", "content": state.system_prompt},
                    *history
                ],
                max_tokens=500,
                temperature=0.7,
            )
            
            response = completion.choices[0].message.content
            history.append({"role": "assistant", "content": response})
            return response
            
        except Exception as e:
            logger.error(f"Groq error: {e}")
            return "Lo siento, estoy experimentando dificultades técnicas. Por favor intenta de nuevo en unos minutos."

    async def _reload_numbers_from_db(self, bot_id: str):
        """Reload exception/redirect numbers from DB"""
        try:
            from database import engine, ExceptionNumber, RedirectNumber
            from sqlalchemy import select
            from sqlalchemy.ext.asyncio import AsyncSession
            from sqlalchemy.orm import sessionmaker
            
            state = self.bots.get(bot_id)
            if not state:
                return
            
            AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with AsyncSessionLocal() as db:
                exc_result = await db.execute(
                    select(ExceptionNumber).where(ExceptionNumber.bot_id == bot_id)
                )
                state.exception_numbers = [e.number for e in exc_result.scalars().all()]
                
                red_result = await db.execute(
                    select(RedirectNumber).where(RedirectNumber.bot_id == bot_id)
                )
                state.redirect_numbers = [
                    {"number": r.number, "label": r.label, "keyword": r.keyword or ""}
                    for r in red_result.scalars().all()
                ]
        except Exception as e:
            logger.error(f"Error reloading config: {e}")

    async def _log_conversation(self, bot_id: str, contact: str, user_msg: str, bot_msg: str):
        """Save conversation to DB"""
        try:
            from database import engine, ConversationLog
            from sqlalchemy.ext.asyncio import AsyncSession
            from sqlalchemy.orm import sessionmaker
            
            AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with AsyncSessionLocal() as db:
                db.add(ConversationLog(
                    id=str(uuid.uuid4()), bot_id=bot_id,
                    contact_number=contact, role="user", message=user_msg
                ))
                db.add(ConversationLog(
                    id=str(uuid.uuid4()), bot_id=bot_id,
                    contact_number=contact, role="assistant", message=bot_msg
                ))
                await db.commit()
        except Exception as e:
            logger.error(f"Error logging conversation: {e}")

    async def stop_bot(self, bot_id: str):
        state = self.bots.get(bot_id)
        if state:
            if state.task and not state.task.done():
                state.task.cancel()
                try:
                    await state.task
                except asyncio.CancelledError:
                    pass
            if state.client:
                try:
                    await state.client.Disconnect()
                except Exception:
                    pass
            state.status = "disconnected"
            state.qr_code = None

    async def resume_active_bots(self):
        """On startup, resume bots that were connected"""
        try:
            from database import engine, BotInstance
            from sqlalchemy import select
            from sqlalchemy.ext.asyncio import AsyncSession
            from sqlalchemy.orm import sessionmaker
            
            await asyncio.sleep(2)  # Wait for DB to be ready
            AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(BotInstance).where(BotInstance.status == "connected")
                )
                bots = result.scalars().all()
                for bot in bots:
                    logger.info(f"Resuming bot {bot.id}")
                    asyncio.create_task(self.start_bot(bot.id, bot))
        except Exception as e:
            logger.error(f"Error resuming bots: {e}")

    async def shutdown_all(self):
        for bot_id in list(self.bots.keys()):
            await self.stop_bot(bot_id)


import uuid  # ensure uuid available at module level
