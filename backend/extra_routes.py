"""
Additional routes to add to main.py
Add these after the existing routes
"""

# Add this route to main.py for full bot data
# @app.get("/api/bots/{bot_id}/full")
# async def get_bot_full(bot_id: str, token: str, db: AsyncSession = Depends(get_db)):
#     user = await get_current_user(token, db)
#     result = await db.execute(
#         select(BotInstance).where(BotInstance.id == bot_id, BotInstance.user_id == user.id)
#     )
#     bot = result.scalar_one_or_none()
#     if not bot:
#         raise HTTPException(status_code=404, detail="Bot no encontrado")
#     return {
#         "id": bot.id, "name": bot.name, "business_name": bot.business_name,
#         "business_description": bot.business_description,
#         "groq_api_key": bot.groq_api_key, "system_prompt": bot.system_prompt,
#         "status": bot.status, "phone": bot.phone_number,
#     }
# 
# @app.get("/api/health")
# async def health():
#     return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}
