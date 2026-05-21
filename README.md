# 🤖 WhatsBOT — Plataforma de Agentes IA para WhatsApp

Plataforma multi-tenant para crear y gestionar bots de atención al cliente en WhatsApp,
powered by **Neonize** (WhatsApp) + **Groq** (LLM gratuito) + **FastAPI**.

---

## 🗂️ Estructura del proyecto

```
whatsapp-platform/
├── backend/
│   ├── main.py          # FastAPI app + rutas REST + WebSocket
│   ├── bot_manager.py   # Orquestador de bots Neonize + Groq
│   ├── database.py      # Modelos SQLAlchemy (SQLite async)
│   ├── schemas.py       # Pydantic schemas
│   ├── auth.py          # JWT auth + hashing
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   └── index.html       # SPA completa (sin framework)
├── docker-compose.yml
├── railway.toml
├── render.yaml
└── README.md
```

---

## ⚡ Instalación local (5 minutos)

### Requisitos
- Python 3.11+
- Un número de WhatsApp por bot (celular o línea virtual)
- API Key de Groq gratuita: https://console.groq.com

### Pasos

```bash
# 1. Clonar
git clone https://github.com/tu-usuario/whatsbot
cd whatsbot

# 2. Instalar dependencias
cd backend
pip install -r requirements.txt

# 3. Configurar (opcional, hay defaults)
export SECRET_KEY="tu_clave_secreta_aqui"

# 4. Levantar servidor
uvicorn main:app --host 0.0.0.0 --port 8000 --reload

# 5. Abrir en browser
open http://localhost:8000
```

---

## 🌐 Deploy GRATUITO

### Opción 1: Railway.app ⭐ (Recomendado)

1. Crear cuenta en https://railway.app
2. Crear nuevo proyecto desde GitHub
3. Seleccionar el repositorio
4. Agregar variable: `SECRET_KEY=tu_secreto`
5. Habilitar Persistent Storage → montar en `/app/backend/sessions`
6. Deploy automático

**Capacidad:** 10-15 bots, 500 horas/mes gratis

### Opción 2: Render.com

```bash
# Conectar repo en render.com
# Usar el render.yaml incluido
# Agregar variable SECRET_KEY en dashboard
```

**Capacidad:** 5-10 bots, 750 horas/mes gratis

### Opción 3: Fly.io

```bash
fly auth login
fly launch --name whatsbot --region iad
fly volumes create sessions_data --size 1 --region iad
fly secrets set SECRET_KEY=tu_secreto
fly deploy
```

**Capacidad:** 10-20 bots, 3 VMs gratis

### Opción 4: Docker (VPS $5/mes para 50+ bots)

```bash
# En cualquier VPS con Docker
cp .env.example .env
# Editar .env con tu SECRET_KEY
docker-compose up -d --build

# Ver logs
docker-compose logs -f whatsbot
```

---

## 🔧 Cómo usar la plataforma

### 1. Registro
- Ir a la URL del deploy
- Registrar cuenta con email + contraseña

### 2. Crear bot
- Clic en "Nuevo bot"
- Ingresar:
  - **Nombre del bot**: identificador interno (ej: "Bot Ferretería")
  - **Nombre del negocio**: nombre real (ej: "Ferretería El Tornillo")
  - **Descripción**: info detallada del negocio (horarios, servicios, contacto)
  - **API Key Groq**: obtener gratis en https://console.groq.com
  - **Prompt** (opcional): se genera automáticamente

### 3. Iniciar y vincular
- Clic en "▶ Iniciar"
- Clic en "📱 QR"
- En tu celular: WhatsApp → ⋮ → Dispositivos vinculados → Vincular dispositivo
- Escanear el QR

### 4. Configurar excepciones
- ⚙ Config → Excepciones
- Agregar números que el bot debe IGNORAR (tus propios números, proveedores, etc.)
- Formato: solo dígitos sin + (ej: `5491112345678`)

### 5. Configurar redirecciones
- ⚙ Config → Redirecciones
- Agregar número de empleado + palabra clave
- Cuando un cliente escriba esa palabra, el bot notifica al empleado
- Palabras por defecto que siempre activan redirección:
  - "hablar con humano", "agente", "persona real", "speak to human"

---

## 🤖 Comportamiento del bot

### Lo que hace automáticamente:
- ✅ Responde mensajes privados en lenguaje natural
- ✅ Mantiene contexto de conversación (últimos 10 mensajes)
- ✅ Ignora grupos
- ✅ Ignora estados/broadcast
- ✅ Ignora números en lista de excepciones
- ✅ Detecta palabras clave y redirige a empleados
- ✅ Notifica al empleado con número del cliente

### Modelo de IA:
- **llama-3.1-8b-instant** (Groq) — rápido y gratuito
- Límite Groq free: 14,400 requests/día por API key
- Para más volumen: cada usuario puede tener su propia key

---

## 📊 Capacidad estimada

| Configuración | Bots simultáneos | Mensajes/día |
|---------------|-----------------|--------------|
| Railway free  | 10-15           | ~10,000      |
| Render free   | 5-10            | ~5,000       |
| Fly.io free   | 10-20           | ~15,000      |
| VPS $5/mes    | 30-50           | Ilimitado    |

> Cada bot usa ~50-80MB RAM. Un servidor con 2GB RAM soporta ~25-40 bots.

---

## 🔒 Seguridad

- Contraseñas hasheadas con SHA-256 + salt
- JWT tokens con expiración de 30 días
- Cada usuario solo accede a sus propios bots
- Las sesiones de WhatsApp se guardan encriptadas por neonize
- **Cambiar SECRET_KEY** antes de producción

---

## 🛠️ Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `SECRET_KEY` | (inseguro) | Clave para JWT — CAMBIAR en producción |
| `DATABASE_URL` | sqlite+aiosqlite:///./platform.db | URL de base de datos |
| `PORT` | 8000 | Puerto del servidor |

---

## 📝 Notas sobre neonize

Neonize es una librería Python que usa el protocolo de WhatsApp Web (multi-device).
- **No es la API oficial de Meta** — úsalo responsablemente
- Cada bot necesita su propio número de WhatsApp
- Las sesiones persisten en `sessions/{bot_id}.db`
- Si el QR expira, simplemente reinicia el bot y escanea de nuevo

---

## 🆘 Soporte

Si neonize no está disponible, el bot entra en **Modo Demo**:
- El servidor funciona normalmente
- El QR es de demostración
- La IA de Groq funciona (se puede testear vía API)
- Para producción real, instalar neonize correctamente

```bash
# Si hay problemas con neonize:
pip install neonize --upgrade
# Primera vez descarga binarios Go (~50MB)
```
