# ============================================================================
# MPI GUARD v1.0 - FastAPI Backend Server
# Monitoring IT dla małych/średnich firm
# ============================================================================

from fastapi import FastAPI, WebSocket, HTTPException, status, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import psycopg2
from psycopg2.extras import RealDictCursor, execute_values
import redis
import jwt
import bcrypt
import os
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, List
import json
from dotenv import load_dotenv
import secrets
from pydantic import BaseModel, EmailStr
from enum import Enum
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import asyncio
from collections import defaultdict
import time

# ============================================================================
# LOAD ENVIRONMENT VARIABLES
# ============================================================================
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/serwis_db")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
JWT_SECRET = os.getenv("JWT_SECRET", secrets.token_urlsafe(32))
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRATION_HOURS = int(os.getenv("JWT_EXPIRATION_HOURS", "24"))
MONITORING_INTERVAL_MINUTES = int(os.getenv("MONITORING_INTERVAL_MINUTES", "60"))
PRINTER_SCAN_TIME_HOURS = int(os.getenv("PRINTER_SCAN_TIME_HOURS", "10"))
PRINTER_CHECK_INTERVAL_MINUTES = int(os.getenv("PRINTER_CHECK_INTERVAL_MINUTES", "30"))

SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "serwis@mpi24.pl")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
ALERT_EMAIL = os.getenv("ALERT_EMAIL", "serwis@mpi24.pl")

RATE_LIMIT_REQUESTS = int(os.getenv("RATE_LIMIT_REQUESTS", "10"))
RATE_LIMIT_PERIOD = int(os.getenv("RATE_LIMIT_PERIOD", "60"))

LOG_LEVEL = os.getenv("LOG_LEVEL", "DEBUG")

# ============================================================================
# LOGGING
# ============================================================================
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ============================================================================
# DATABASE CONNECTION POOL
# ============================================================================
class DatabasePool:
    def __init__(self):
        self.pool = None
    
    def connect(self):
        try:
            import psycopg2.pool
            self.pool = psycopg2.pool.SimpleConnectionPool(1, 5, DATABASE_URL)
            logger.info("✅ Database connection pool initialized")
        except Exception as e:
            logger.error(f"❌ Database connection failed: {e}")
            raise
    
    def get_connection(self):
        if not self.pool:
            self.connect()
        return self.pool.getconn()
    
    def put_connection(self, conn):
        if self.pool:
            self.pool.putconn(conn)
    
    def close_all(self):
        if self.pool:
            self.pool.closeall()
            logger.info("🔌 Database connection pool closed")

db_pool = DatabasePool()

# ============================================================================
# REDIS CONNECTION
# ============================================================================
redis_client = None

def init_redis():
    global redis_client
    try:
        redis_client = redis.from_url(REDIS_URL, decode_responses=True)
        redis_client.ping()
        logger.info("✅ Redis connected")
    except Exception as e:
        logger.error(f"⚠️  Redis connection failed (non-critical): {e}")
        redis_client = None

# ============================================================================
# RATE LIMITING (Token Bucket)
# ============================================================================
class RateLimiter:
    def __init__(self):
        self.requests = defaultdict(list)
    
    def is_allowed(self, ip: str) -> bool:
        if not redis_client:
            return True
        
        key = f"rate_limit:{ip}"
        current_time = time.time()
        
        try:
            count = redis_client.incr(key)
            if count == 1:
                redis_client.expire(key, RATE_LIMIT_PERIOD)
            
            if count > RATE_LIMIT_REQUESTS:
                logger.warning(f"⚠️  Rate limit exceeded for IP: {ip}")
                return False
            return True
        except Exception as e:
            logger.warning(f"Rate limiter error: {e}")
            return True

rate_limiter = RateLimiter()

# ============================================================================
# PYDANTIC MODELS
# ============================================================================
class RegisterPCRequest(BaseModel):
    hwid: str
    api_key: str
    hostname: str
    cpu_model: str
    ram_gb: int
    dysk_c_gb: int
    windows_version: str
    mac_address: Optional[str] = None

class PCStatusUpdate(BaseModel):
    hwid: str
    jwt_token: str
    pc_data: Dict
    printers: Optional[List[Dict]] = []

class ZgloszenieMemo(BaseModel):
    hwid: Optional[str] = None
    drukarka_id: Optional[int] = None
    typ: str
    priorytet: int
    opis: str
    firma_id: int

class ZapotrzebowanieMemo(BaseModel):
    typ: str
    model: Optional[str] = None
    opis: str
    ilosc: int
    firma_id: int
    hwid: Optional[str] = None

# ============================================================================
# JWT FUNCTIONS
# ============================================================================
def create_jwt_token(hwid: str, firma_id: int, hours: int = JWT_EXPIRATION_HOURS) -> tuple:
    """Create JWT token with firma_id embedded"""
    now = datetime.utcnow()
    expiry = now + timedelta(hours=hours)
    
    payload = {
        "hwid": hwid,
        "firma_id": firma_id,
        "iat": int(now.timestamp()),
        "exp": int(expiry.timestamp())
    }
    
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return token, expiry

def verify_jwt_token(token: str) -> Optional[Dict]:
    """Verify JWT token and return payload"""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        logger.warning("⚠️  Token expired")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"⚠️  Invalid token: {e}")
        return None

# ============================================================================
# DATABASE QUERIES
# ============================================================================
def get_firma_by_api_key(api_key_hashed: str) -> Optional[Dict]:
    """Get firma by API key"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM firmy WHERE api_key = %s", (api_key_hashed,))
            return cur.fetchone()
    finally:
        db_pool.put_connection(conn)

def insert_pc(hwid: str, firma_id: int, data: Dict):
    """Insert new PC into database"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO komputery (hwid, firma_id, hostname, cpu_model, ram_gb, dysk_c_gb, windows_version, mac_address, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'online')
                ON CONFLICT (hwid) DO UPDATE SET
                    status = 'online',
                    last_seen = NOW(),
                    updated_at = NOW()
            """, (
                hwid,
                firma_id,
                data.get("hostname"),
                data.get("cpu_model"),
                data.get("ram_gb"),
                data.get("dysk_c_gb"),
                data.get("windows_version"),
                data.get("mac_address")
            ))
            conn.commit()
            logger.info(f"✅ PC registered: {hwid[:8]}... (Firma: {firma_id})")
    except Exception as e:
        conn.rollback()
        logger.error(f"❌ PC insert failed: {e}")
        raise
    finally:
        db_pool.put_connection(conn)

def insert_jwt_token(hwid: str, token: str, expiry: datetime):
    """Insert JWT token into licencje_pc"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO licencje_pc (hwid, jwt_token, issued_at, expires_at, valid, last_refreshed_at)
                VALUES (%s, %s, NOW(), %s, TRUE, NOW())
            """, (hwid, token, expiry))
            conn.commit()
    finally:
        db_pool.put_connection(conn)

def get_pc_by_hwid(hwid: str) -> Optional[Dict]:
    """Get PC info by HWID"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM komputery WHERE hwid = %s", (hwid,))
            return cur.fetchone()
    finally:
        db_pool.put_connection(conn)

def update_monitoring_data(hwid: str, firma_id: int, pc_data: Dict):
    """Update monitoring_cpu table with PC metrics"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO monitoring_cpu (time, hwid, firma_id, cpu_usage, ram_usage_gb, disk_c_free_gb, network_latency_ms)
                VALUES (NOW(), %s, %s, %s, %s, %s, %s)
            """, (
                hwid,
                firma_id,
                pc_data.get("cpu_percent"),
                pc_data.get("ram_used_gb"),
                pc_data.get("disk_c_free_gb"),
                pc_data.get("network_latency_ms")
            ))
            
            # Update last_seen
            cur.execute("""
                UPDATE komputery SET last_seen = NOW(), status = 'online', updated_at = NOW()
                WHERE hwid = %s
            """, (hwid,))
            
            conn.commit()
            logger.debug(f"✅ Monitoring data updated for {hwid[:8]}...")
    except Exception as e:
        conn.rollback()
        logger.error(f"❌ Monitoring update failed: {e}")
    finally:
        db_pool.put_connection(conn)

def check_and_create_alerts(hwid: str, firma_id: int, pc_data: Dict):
    """Check metrics against thresholds and create alerts"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            # CPU Alert
            if pc_data.get("cpu_percent", 0) > 85:
                cur.execute("""
                    INSERT INTO anomaly_alerts (hwid, firma_id, anomaly_type, risk_score, description, email_sent, action_taken)
                    VALUES (%s, %s, 'cpu_high', %s, %s, FALSE, 'alert_pending')
                """, (hwid, firma_id, pc_data.get("cpu_percent"), f"CPU high: {pc_data.get('cpu_percent')}%"))
                logger.warning(f"⚠️  CPU Alert: {hwid[:8]}... - {pc_data.get('cpu_percent')}%")
            
            # RAM Alert
            if pc_data.get("ram_used_gb", 0) > 90:
                cur.execute("""
                    INSERT INTO anomaly_alerts (hwid, firma_id, anomaly_type, risk_score, description, email_sent, action_taken)
                    VALUES (%s, %s, 'ram_high', %s, %s, FALSE, 'alert_pending')
                """, (hwid, firma_id, pc_data.get("ram_used_gb"), f"RAM high: {pc_data.get('ram_used_gb')}%"))
                logger.warning(f"⚠️  RAM Alert: {hwid[:8]}... - {pc_data.get('ram_used_gb')}%")
            
            # Disk Alert
            if pc_data.get("disk_c_free_gb", 0) < 10:
                cur.execute("""
                    INSERT INTO anomaly_alerts (hwid, firma_id, anomaly_type, risk_score, description, email_sent, action_taken)
                    VALUES (%s, %s, 'disk_low', %s, %s, FALSE, 'alert_pending')
                """, (hwid, firma_id, 100 - pc_data.get("disk_c_free_gb"), f"Disk low: {pc_data.get('disk_c_free_gb')}GB free"))
                logger.warning(f"⚠️  Disk Alert: {hwid[:8]}... - {pc_data.get('disk_c_free_gb')}GB free")
            
            conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"❌ Alert creation failed: {e}")
    finally:
        db_pool.put_connection(conn)

def insert_zgloszenie(data: ZgloszenieMemo) -> int:
    """Create new ticket (zgłoszenie)"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO zgloszenia (firma_id, hwid, drukarka_id, typ, priorytet, opis, status)
                VALUES (%s, %s, %s, %s, %s, %s, 'nowe')
                RETURNING zgloszenie_id
            """, (data.firma_id, data.hwid, data.drukarka_id, data.typ, data.priorytet, data.opis))
            
            zgloszenie_id = cur.fetchone()[0]
            conn.commit()
            logger.info(f"✅ Ticket created: {zgloszenie_id} (Firma: {data.firma_id})")
            
            # Log security audit
            log_security_audit(hwid=data.hwid, firma_id=data.firma_id, action="zgloszenie_created", 
                             status_code=201, details={"zgloszenie_id": zgloszenie_id, "typ": data.typ})
            
            return zgloszenie_id
    except Exception as e:
        conn.rollback()
        logger.error(f"❌ Ticket creation failed: {e}")
        raise
    finally:
        db_pool.put_connection(conn)

def insert_zapotrzebowanie(data: ZapotrzebowanieMemo) -> tuple:
    """Create new order (zapotrzebowanie)"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            reference = f"ZAP-{int(datetime.now().timestamp())}"
            
            cur.execute("""
                INSERT INTO zapotrzebowania (firma_id, hwid, typ, model, opis, ilosc, status, reference)
                VALUES (%s, %s, %s, %s, %s, %s, 'oczekuje', %s)
                RETURNING zapotrzebowanie_id
            """, (data.firma_id, data.hwid, data.typ, data.model, data.opis, data.ilosc, reference))
            
            zapotrzebowanie_id = cur.fetchone()[0]
            conn.commit()
            logger.info(f"✅ Order created: {reference} (Firma: {data.firma_id})")
            
            # Log security audit
            log_security_audit(hwid=data.hwid, firma_id=data.firma_id, action="zapotrzebowanie_created",
                             status_code=201, details={"reference": reference, "typ": data.typ})
            
            return zapotrzebowanie_id, reference
    except Exception as e:
        conn.rollback()
        logger.error(f"❌ Order creation failed: {e}")
        raise
    finally:
        db_pool.put_connection(conn)

def log_security_audit(hwid: Optional[str] = None, firma_id: Optional[int] = None, action: str = "", 
                       ip_address: Optional[str] = None, user_agent: Optional[str] = None,
                       status_code: int = 200, details: Optional[Dict] = None):
    """Log all actions to security_audit (immutable)"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO security_audit (hwid, firma_id, action, ip_address, user_agent, status_code, details, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            """, (
                hwid, firma_id, action, ip_address, user_agent, status_code,
                json.dumps(details or {})
            ))
            conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"❌ Security audit log failed: {e}")
    finally:
        db_pool.put_connection(conn)

# ============================================================================
# EMAIL FUNCTIONS
# ============================================================================
def send_email_alert(to_email: str, subject: str, body: str):
    """Send email alert"""
    try:
        msg = MIMEMultipart()
        msg['From'] = SMTP_USER
        msg['To'] = to_email
        msg['Subject'] = subject
        
        msg.attach(MIMEText(body, 'html'))
        
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        
        logger.info(f"✅ Email sent to {to_email}: {subject}")
        return True
    except Exception as e:
        logger.error(f"❌ Email send failed: {e}")
        return False

# ============================================================================
# WEBSOCKET MANAGER (Real-time updates)
# ============================================================================
class WebSocketManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
    
    async def connect(self, hwid: str, websocket: WebSocket):
        await websocket.accept()
        self.active_connections[hwid] = websocket
        logger.info(f"🔌 WebSocket connected: {hwid[:8]}...")
    
    def disconnect(self, hwid: str):
        if hwid in self.active_connections:
            del self.active_connections[hwid]
            logger.info(f"🔌 WebSocket disconnected: {hwid[:8]}...")
    
    async def broadcast_to_hwid(self, hwid: str, data: Dict):
        if hwid in self.active_connections:
            try:
                await self.active_connections[hwid].send_json(data)
            except Exception as e:
                logger.error(f"❌ WebSocket send failed: {e}")
                self.disconnect(hwid)

ws_manager = WebSocketManager()

# ============================================================================
# FASTAPI APP INITIALIZATION
# ============================================================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("🚀 MPI Guard v1.0 - Starting...")
    db_pool.connect()
    init_redis()
    yield
    # Shutdown
    logger.info("🛑 Shutting down...")
    db_pool.close_all()
    if redis_client:
        redis_client.close()

app = FastAPI(
    title="MPI Guard API",
    description="System monitoringu IT dla małych/średnich firm",
    version="1.0.0",
    lifespan=lifespan
)

# ============================================================================
# MIDDLEWARE
# ============================================================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(TrustedHostMiddleware, allowed_hosts=["*"])

# ============================================================================
# ROUTES
# ============================================================================

@app.get("/")
async def root():
    """API health check"""
    return {
        "status": "ok",
        "service": "MPI Guard v1.0",
        "docs": "/docs"
    }

@app.post("/api/v1/register_pc")
async def register_pc(request: RegisterPCRequest):
    """Register new PC with API key"""
    try:
        # Log attempt
        log_security_audit(
            hwid=request.hwid,
            action="register_pc_attempt",
            status_code=200,
            details={"hostname": request.hostname}
        )
        
        # Get firma by API key (assuming it's bcrypt hashed in request)
        firma = get_firma_by_api_key(request.api_key)
        if not firma:
            logger.error(f"❌ Invalid API key: {request.api_key[:10]}...")
            log_security_audit(hwid=request.hwid, action="register_pc_fail_invalid_key", status_code=401)
            raise HTTPException(status_code=401, detail="Invalid API key")
        
        # Check firma status
        if firma['status'] != 'aktywna':
            raise HTTPException(status_code=403, detail="Firma account is not active")
        
        # Check max_stanowisk limit
        conn = db_pool.get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) as count FROM komputery WHERE firma_id = %s", (firma['firma_id'],))
                pc_count = cur.fetchone()[0]
                
                if pc_count >= firma['max_stanowisk']:
                    raise HTTPException(status_code=403, detail="PC limit reached for this firma")
        finally:
            db_pool.put_connection(conn)
        
        # Insert PC
        insert_pc(request.hwid, firma['firma_id'], request.dict())
        
        # Create JWT token
        token, expiry = create_jwt_token(request.hwid, firma['firma_id'])
        insert_jwt_token(request.hwid, token, expiry)
        
        logger.info(f"✅ PC registered successfully: {request.hwid[:8]}...")
        
        return {
            "status": "registered",
            "jwt_token": token,
            "expires_in": JWT_EXPIRATION_HOURS * 3600,
            "firma_id": firma['firma_id']
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Registration failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/v1/status")
async def status_update(request: PCStatusUpdate):
    """PC sends status update (co godzinę)"""
    try:
        # Verify JWT
        payload = verify_jwt_token(request.jwt_token)
        if not payload:
            raise HTTPException(status_code=401, detail="Invalid or expired token")
        
        hwid = payload['hwid']
        firma_id = payload['firma_id']
        
        # Get PC info
        pc = get_pc_by_hwid(hwid)
        if not pc:
            raise HTTPException(status_code=404, detail="PC not found")
        
        # Rate limiting
        if not rate_limiter.is_allowed(hwid):
            raise HTTPException(status_code=429, detail="Too many requests")
        
        # Update monitoring data
        update_monitoring_data(hwid, firma_id, request.pc_data)
        
        # Check alerts
        check_and_create_alerts(hwid, firma_id, request.pc_data)
        
        # Process printers
        if request.printers:
            process_printers(firma_id, request.printers)
        
        # Check if token needs refresh
        new_token = None
        exp_time = datetime.fromtimestamp(payload['exp'])
        if exp_time - datetime.utcnow() < timedelta(hours=1):
            new_token, expiry = create_jwt_token(hwid, firma_id)
            insert_jwt_token(hwid, new_token, expiry)
            logger.info(f"🔄 JWT refreshed for {hwid[:8]}...")
        
        # Log security audit
        log_security_audit(
            hwid=hwid,
            firma_id=firma_id,
            action="status_update",
            status_code=200,
            details={
                "cpu": request.pc_data.get("cpu_percent"),
                "ram": request.pc_data.get("ram_used_gb"),
                "disk": request.pc_data.get("disk_c_free_gb")
            }
        )
        
        # Broadcast to WebSocket
        await ws_manager.broadcast_to_hwid(hwid, {
            "cpu": request.pc_data.get("cpu_percent"),
            "ram": request.pc_data.get("ram_used_gb"),
            "disk": request.pc_data.get("disk_c_free_gb"),
            "status": "online",
            "timestamp": datetime.utcnow().isoformat()
        })
        
        return {
            "status": "received",
            "next_sync": MONITORING_INTERVAL_MINUTES * 60,
            "new_jwt_token": new_token
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Status update failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.websocket("/ws/status/{hwid}")
async def websocket_status(hwid: str, websocket: WebSocket):
    """WebSocket real-time updates (Grafana)"""
    try:
        await ws_manager.connect(hwid, websocket)
        
        while True:
            # Send heartbeat every 30 seconds
            await asyncio.sleep(30)
            
            # Fetch latest data
            conn = db_pool.get_connection()
            try:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute("""
                        SELECT cpu_usage, ram_usage_gb, disk_c_free_gb, time
                        FROM monitoring_cpu
                        WHERE hwid = %s
                        ORDER BY time DESC
                        LIMIT 1
                    """, (hwid,))
                    
                    result = cur.fetchone()
                    if result:
                        # Calculate health score
                        health = 100
                        if result['cpu_usage'] and result['cpu_usage'] > 85:
                            health -= 10
                        if result['ram_usage_gb'] and result['ram_usage_gb'] > 90:
                            health -= 10
                        if result['disk_c_free_gb'] and result['disk_c_free_gb'] < 10:
                            health -= 15
                        
                        await websocket.send_json({
                            "hwid": hwid,
                            "cpu": result['cpu_usage'],
                            "ram": result['ram_usage_gb'],
                            "disk": result['disk_c_free_gb'],
                            "health_score": max(0, health),
                            "status": "online",
                            "timestamp": result['time'].isoformat() if result['time'] else None
                        })
            except Exception as e:
                logger.error(f"❌ WebSocket data fetch failed: {e}")
            finally:
                db_pool.put_connection(conn)
    
    except Exception as e:
        logger.error(f"❌ WebSocket error: {e}")
    finally:
        ws_manager.disconnect(hwid)

@app.post("/api/v1/zgloszenie")
async def create_zgloszenie(data: ZgloszenieMemo):
    """Create new ticket (zgłoszenie)"""
    try:
        zgloszenie_id = insert_zgloszenie(data)
        
        # Send email notification
        subject = f"🎫 Nowe zgłoszenie #{zgloszenie_id}"
        body = f"""
        <h2>Nowe zgłoszenie serwisowe</h2>
        <p><strong>Numer:</strong> {zgloszenie_id}</p>
        <p><strong>Typ:</strong> {data.typ}</p>
        <p><strong>Priorytet:</strong> {data.priorytet}/5</p>
        <p><strong>Opis:</strong> {data.opis}</p>
        """
        send_email_alert(ALERT_EMAIL, subject, body)
        
        return {
            "status": "created",
            "zgloszenie_id": zgloszenie_id
        }
    
    except Exception as e:
        logger.error(f"❌ Ticket creation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/v1/zapotrzebowanie")
async def create_zapotrzebowanie(data: ZapotrzebowanieMemo):
    """Create new order (zapotrzebowanie)"""
    try:
        zapotrzebowanie_id, reference = insert_zapotrzebowanie(data)
        
        # Send email notification
        subject = f"📦 Nowe zamówienie {reference}"
        body = f"""
        <h2>Nowe zapotrzebowanie</h2>
        <p><strong>Numer:</strong> {reference}</p>
        <p><strong>Typ:</strong> {data.typ}</p>
        <p><strong>Model:</strong> {data.model}</p>
        <p><strong>Ilość:</strong> {data.ilosc}</p>
        <p><strong>Opis:</strong> {data.opis}</p>
        """
        send_email_alert(ALERT_EMAIL, subject, body)
        
        return {
            "status": "created",
            "zapotrzebowanie_id": zapotrzebowanie_id,
            "reference": reference
        }
    
    except Exception as e:
        logger.error(f"❌ Order creation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/health")
async def health_check():
    """System health check"""
    try:
        # Check database
        conn = db_pool.get_connection()
        db_status = "ok"
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        except:
            db_status = "error"
        finally:
            db_pool.put_connection(conn)
        
        # Check Redis
        redis_status = "ok"
        if redis_client:
            try:
                redis_client.ping()
            except:
                redis_status = "warning"
        else:
            redis_status = "not_configured"
        
        # Check disk space (RPi)
        import os
        stat = os.statvfs('/')
        disk_free_gb = (stat.f_bavail * stat.f_frsize) / (1024 ** 3)
        
        disk_status = "ok"
        if disk_free_gb < 5:
            disk_status = "critical"
            # Send alert email
            send_email_alert(ALERT_EMAIL, "🔴 ALERT: RPi disk space low!", 
                           f"Free space: {disk_free_gb:.2f}GB (threshold: 5GB)")
        elif disk_free_gb < 10:
            disk_status = "warning"
        
        return {
            "status": "ok",
            "database": db_status,
            "redis": redis_status,
            "disk_free_gb": round(disk_free_gb, 2),
            "disk_status": disk_status,
            "timestamp": datetime.utcnow().isoformat()
        }
    
    except Exception as e:
        logger.error(f"❌ Health check failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

def process_printers(firma_id: int, printers: List[Dict]):
    """Process printer data from client"""
    conn = db_pool.get_connection()
    try:
        with conn.cursor() as cur:
            for printer in printers:
                ip = printer.get("ip")
                model = printer.get("model")
                
                # Check if low toner
                low_toner = False
                if (printer.get("cyan", 100) < 15 or
                    printer.get("magenta", 100) < 15 or
                    printer.get("yellow", 100) < 15 or
                    printer.get("black", 100) < 15):
                    low_toner = True
                
                # Upsert printer
                cur.execute("""
                    INSERT INTO drukarki (firma_id, ip_address, model, cyan_level, magenta_level, yellow_level, black_level, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'online')
                    ON CONFLICT (ip_address) DO UPDATE SET
                        cyan_level = %s,
                        magenta_level = %s,
                        yellow_level = %s,
                        black_level = %s,
                        last_scan = NOW()
                """, (
                    firma_id, ip, model,
                    printer.get("cyan", 100),
                    printer.get("magenta", 100),
                    printer.get("yellow", 100),
                    printer.get("black", 100),
                    printer.get("cyan", 100),
                    printer.get("magenta", 100),
                    printer.get("yellow", 100),
                    printer.get("black", 100)
                ))
                
                # Create auto zapotrzebowanie if low toner
                if low_toner:
                    cur.execute("""
                        SELECT COUNT(*) as count FROM zapotrzebowania
                        WHERE firma_id = %s AND typ = 'Tusze' AND status IN ('oczekuje', 'wysłane')
                        AND DATE(created_at) = CURRENT_DATE
                    """, (firma_id,))
                    
                    existing = cur.fetchone()[0]
                    if existing == 0:  # Don't create duplicate same day
                        reference = f"ZAP-{int(datetime.now().timestamp())}"
                        cur.execute("""
                            INSERT INTO zapotrzebowania (firma_id, typ, model, opis, ilosc, status, reference)
                            VALUES (%s, 'Tusze', %s, %s, 1, 'oczekuje', %s)
                        """, (firma_id, model, f"Auto: Low toner levels", reference))
                        
                        logger.warning(f"⚠️  Low toner detected: {model} ({ip}) - Auto zapotrzebowanie created")
            
            conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"❌ Printer processing failed: {e}")
    finally:
        db_pool.put_connection(conn)

# ============================================================================
# MAIN
# ============================================================================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level=LOG_LEVEL.lower()
    )