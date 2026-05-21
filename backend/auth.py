import jwt
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

SECRET_KEY = "CHANGE_THIS_SECRET_KEY_IN_PRODUCTION_USE_ENV_VAR"
ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = 30

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    hashed = hashlib.sha256(f"{salt}{password}".encode()).hexdigest()
    return f"{salt}:{hashed}"

def verify_password(password: str, password_hash: str) -> bool:
    try:
        salt, hashed = password_hash.split(":")
        check = hashlib.sha256(f"{salt}{password}".encode()).hexdigest()
        return check == hashed
    except Exception:
        return False

def create_token(user_id: str) -> str:
    payload = {
        "user_id": user_id,
        "exp": datetime.utcnow() + timedelta(days=TOKEN_EXPIRE_DAYS)
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

def verify_token(token: str) -> Optional[str]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get("user_id")
    except Exception:
        return None
