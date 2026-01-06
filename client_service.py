# ============================================================================
# MPI GUARD v1.0 - Windows Desktop Service Client
# Zbiera dane z PC i wysyła na serwer
# ============================================================================

import psutil
import os
import json
import requests
import hashlib
import uuid
import subprocess
import time
import threading
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional, List
import socket
from pathlib import Path
import keyring
import sys

# Windows-specific imports
try:
    import wmi
    import win32api
    import win32con
    import win32serviceutil
    import win32event
    import win32evtlogutil
    import servicemanager
    import socket
except ImportError:
    pass

# ============================================================================
# CONFIGURATION
# ============================================================================

SERVICE_NAME = "MPIGuardClient"
CACHE_DIR = Path(r"C:\ProgramData\MPI Guard\cache")
LOG_FILE = Path(r"C:\ProgramData\MPI Guard\logs\client.log")
CONFIG_FILE = Path(r"C:\ProgramData\MPI Guard\config.json")

# Create directories
CACHE_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

# ============================================================================
# LOGGING
# ============================================================================

logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ============================================================================
# HWID GENERATION
# ============================================================================

def generate_hwid() -> str:
    """Generate unique HWID based on hardware fingerprint"""
    try:
        # MAC Address
        mac = hex(uuid.getnode())[2:].zfill(12)
        
        # CPU Serial
        try:
            c = wmi.WMI()
            cpu_serial = c.Win32_Processor()[0].ProcessorId.strip()
        except:
            cpu_serial = "UNKNOWN"
        
        # Motherboard Serial
        try:
            c = wmi.WMI()
            bios_serial = c.Win32_BIOS()[0].SerialNumber.strip()
        except:
            bios_serial = "UNKNOWN"
        
        # Disk Serial
        try:
            disks = psutil.disk_partitions()
            disk_serial = disks[0].device.split('\\')[-1] if disks else "UNKNOWN"
        except:
            disk_serial = "UNKNOWN"
        
        # Windows Product ID
        try:
            windows_id = subprocess.check_output(
                "wmic os get SerialNumber",
                shell=True
            ).decode().split('\n')[1].strip()
        except:
            windows_id = "UNKNOWN"
        
        # Combine and hash
        combined = f"{mac}{cpu_serial}{bios_serial}{disk_serial}{windows_id}"
        hwid = hashlib.sha256(combined.encode()).hexdigest()
        
        logger.info(f"✅ HWID Generated: {hwid[:16]}...")
        return hwid
    
    except Exception as e:
        logger.error(f"❌ HWID generation failed: {e}")
        raise

# ============================================================================
# HARDWARE INFO COLLECTION
# ============================================================================

def get_pc_info() -> Dict:
    """Collect PC hardware information"""
    try:
        c = wmi.WMI()
        
        # CPU
        cpu_info = c.Win32_Processor()[0]
        cpu_model = cpu_info.Name.strip()
        cpu_serial = cpu_info.ProcessorId.strip()
        
        # RAM
        mem = psutil.virtual_memory()
        ram_gb = int(mem.total / (1024**3))
        
        # Disk C:
        disk = psutil.disk_usage('C:')
        dysk_c_gb = int(disk.total / (1024**3))
        
        # Windows Version
        try:
            version_info = subprocess.check_output(
                "ver",
                shell=True
            ).decode().strip()
            windows_version = version_info.split('\n')[0]
        except:
            windows_version = sys.platform
        
        # MAC Address
        mac_address = ':'.join(['{:02x}'.format((uuid.getnode() >> ele) & 0xff)
                                for ele in range(0, 48, 8)][::-1])
        
        # Motherboard Serial
        try:
            bios = c.Win32_BIOS()[0]
            motherboard_serial = bios.SerialNumber.strip()
        except:
            motherboard_serial = "UNKNOWN"
        
        # Hostname
        hostname = socket.gethostname()
        
        return {
            "hostname": hostname,
            "cpu_model": cpu_model,
            "cpu_serial": cpu_serial,
            "ram_gb": ram_gb,
            "dysk_c_gb": dysk_c_gb,
            "windows_version": windows_version,
            "mac_address": mac_address,
            "motherboard_serial": motherboard_serial
        }
    
    except Exception as e:
        logger.error(f"❌ PC info collection failed: {e}")
        return {}

# ============================================================================
# MONITORING DATA COLLECTION
# ============================================================================

def get_system_metrics() -> Dict:
    """Collect real-time system metrics"""
    try:
        # CPU
        cpu_percent = psutil.cpu_percent(interval=2)
        
        # RAM
        mem = psutil.virtual_memory()
        ram_used_gb = mem.used / (1024**3)
        ram_percent = mem.percent
        
        # Disk C:
        disk = psutil.disk_usage('C:')
        disk_c_free_gb = disk.free / (1024**3)
        disk_c_percent = disk.percent
        
        # Network latency (ping google.com)
        latency_ms = 0
        try:
            response = os.system("ping -n 1 8.8.8.8 >nul 2>&1")
            if response == 0:
                latency_ms = 0  # Placeholder, would need icmplib for actual RTT
        except:
            latency_ms = -1  # No internet
        
        # Antivirus Status
        try:
            av = wmi.WMI(moniker="winmgmts:")
            av_status = av.ExecQuery("Select * from AntiVirusProduct")
            av_enabled = len(av_status) > 0
        except:
            av_enabled = False
        
        # Firewall
        try:
            fw = subprocess.check_output(
                "netsh advfirewall show allprofiles state",
                shell=True
            ).decode()
            firewall_enabled = "ON" in fw
        except:
            firewall_enabled = False
        
        return {
            "cpu_percent": round(cpu_percent, 2),
            "ram_used_gb": round(ram_used_gb, 2),
            "ram_percent": round(ram_percent, 2),
            "disk_c_free_gb": round(disk_c_free_gb, 2),
            "disk_c_percent": round(disk_c_percent, 2),
            "network_latency_ms": latency_ms,
            "av_status": "enabled" if av_enabled else "disabled",
            "firewall_enabled": firewall_enabled,
            "timestamp": datetime.utcnow().isoformat()
        }
    
    except Exception as e:
        logger.error(f"❌ Metrics collection failed: {e}")
        return {}

# ============================================================================
# PRINTER DISCOVERY (SNMP)
# ============================================================================

def discover_printers() -> List[Dict]:
    """Discover network printers via SNMP"""
    try:
        logger.info("🖨️  Starting printer network scan...")
        
        from pysnmp.hlapi import *
        
        printers = []
        network = "192.168.100"  # Local network range
        
        # Quick SNMP scan on common printer ports
        for i in range(1, 255):
            ip = f"{network}.{i}"
            
            try:
                # SNMP sysDescr OID
                errorIndication, errorStatus, errorIndex, varBinds = next(
                    getCmd(SnmpEngine(),
                           CommunityData('public'),
                           UdpTransportTarget((ip, 161), timeout=0.5, retries=0),
                           ContextData(),
                           ObjectType(ObjectIdentity('1.3.6.1.2.1.1.1.0')))
                )
                
                if not errorIndication and varBinds:
                    sys_desc = str(varBinds[0][1])
                    
                    # Check if it's a printer
                    if any(x in sys_desc.lower() for x in ['printer', 'epson', 'hp', 'brother', 'canon']):
                        
                        # Extract model
                        model = sys_desc.split()[0:3]
                        model_str = ' '.join(model) if model else "Unknown"
                        
                        # Get toner levels
                        toner_data = get_printer_toner_levels(ip)
                        
                        printers.append({
                            "ip": ip,
                            "model": model_str,
                            "cyan": toner_data.get("cyan", 100),
                            "magenta": toner_data.get("magenta", 100),
                            "yellow": toner_data.get("yellow", 100),
                            "black": toner_data.get("black", 100),
                            "status": "online"
                        })
                        
                        logger.debug(f"✅ Printer found: {model_str} ({ip})")
            
            except Exception as e:
                pass  # Not a printer or unreachable
        
        logger.info(f"✅ Printer scan completed. Found {len(printers)} printers")
        return printers
    
    except Exception as e:
        logger.error(f"❌ Printer discovery failed: {e}")
        return []

def get_printer_toner_levels(ip: str) -> Dict:
    """Get toner levels from printer via SNMP"""
    try:
        from pysnmp.hlapi import *
        
        levels = {"cyan": 100, "magenta": 100, "yellow": 100, "black": 100}
        
        # Common OIDs for toner levels (varies by manufacturer)
        oids = {
            "cyan": "1.3.6.1.2.1.43.11.1.1.9.1.1",
            "magenta": "1.3.6.1.2.1.43.11.1.1.9.1.2",
            "yellow": "1.3.6.1.2.1.43.11.1.1.9.1.3",
            "black": "1.3.6.1.2.1.43.11.1.1.9.1.4"
        }
        
        for color, oid in oids.items():
            try:
                errorIndication, errorStatus, errorIndex, varBinds = next(
                    getCmd(SnmpEngine(),
                           CommunityData('public'),
                           UdpTransportTarget((ip, 161), timeout=1),
                           ContextData(),
                           ObjectType(ObjectIdentity(oid)))
                )
                
                if not errorIndication and varBinds:
                    levels[color] = int(varBinds[0][1])
            except:
                pass
        
        return levels
    
    except Exception as e:
        logger.error(f"❌ Get toner levels failed for {ip}: {e}")
        return {"cyan": 100, "magenta": 100, "yellow": 100, "black": 100}

# ============================================================================
# SERVER COMMUNICATION
# ============================================================================

class APIClient:
    def __init__(self, server_url: str, api_key: str):
        self.server_url = server_url.rstrip('/')
        self.api_key = api_key
        self.jwt_token = None
        self.token_expiry = None
        self.hwid = generate_hwid()
        
        self.session = requests.Session()
        self.session.verify = False  # Ignore self-signed cert warning
        
        logger.info(f"🔌 APIClient initialized with server: {server_url}")
    
    def register_pc(self) -> bool:
        """Register PC with server"""
        try:
            pc_info = get_pc_info()
            
            payload = {
                "hwid": self.hwid,
                "api_key": self.api_key,
                **pc_info
            }
            
            logger.info("📝 Registering PC with server...")
            response = self.session.post(
                f"{self.server_url}/api/v1/register_pc",
                json=payload,
                timeout=30
            )
            
            if response.status_code == 200:
                data = response.json()
                self.jwt_token = data['jwt_token']
                self.token_expiry = datetime.utcnow() + timedelta(seconds=data['expires_in'])
                
                # Save token to Windows Credential Manager
                keyring.set_password(SERVICE_NAME, "jwt_token", self.jwt_token)
                keyring.set_password(SERVICE_NAME, "token_expiry", self.token_expiry.isoformat())
                
                logger.info(f"✅ PC registered successfully")
                return True
            else:
                logger.error(f"❌ Registration failed: {response.status_code} - {response.text}")
                return False
        
        except Exception as e:
            logger.error(f"❌ Registration error: {e}")
            return False
    
    def send_status_update(self) -> bool:
        """Send status update to server"""
        try:
            if not self.jwt_token:
                logger.warning("⚠️  No JWT token. Registering...")
                if not self.register_pc():
                    return False
            
            # Collect data
            pc_data = get_system_metrics()
            printers = discover_printers() if should_scan_printers() else []
            
            payload = {
                "hwid": self.hwid,
                "jwt_token": self.jwt_token,
                "pc_data": pc_data,
                "printers": printers
            }
            
            logger.debug(f"📤 Sending status update...")
            response = self.session.post(
                f"{self.server_url}/api/v1/status",
                json=payload,
                timeout=30
            )
            
            if response.status_code == 200:
                data = response.json()
                
                # Update token if new one received
                if 'new_jwt_token' in data and data['new_jwt_token']:
                    self.jwt_token = data['new_jwt_token']
                    keyring.set_password(SERVICE_NAME, "jwt_token", self.jwt_token)
                    logger.debug("🔄 JWT token refreshed")
                
                logger.debug(f"✅ Status update sent")
                return True
            else:
                logger.error(f"❌ Status update failed: {response.status_code}")
                return False
        
        except Exception as e:
            logger.error(f"❌ Status update error: {e}")
            return False
    
    def create_zgloszenie(self, typ: str, priorytet: int, opis: str, hwid: Optional[str] = None) -> bool:
        """Create new ticket"""
        try:
            payload = {
                "hwid": hwid or self.hwid,
                "typ": typ,
                "priorytet": priorytet,
                "opis": opis,
                "firma_id": 1  # Placeholder, should come from config
            }
            
            response = self.session.post(
                f"{self.server_url}/api/v1/zgloszenie",
                json=payload,
                timeout=30
            )
            
            if response.status_code == 200:
                logger.info(f"✅ Ticket created: {response.json()}")
                return True
            else:
                logger.error(f"❌ Ticket creation failed: {response.status_code}")
                return False
        
        except Exception as e:
            logger.error(f"❌ Ticket creation error: {e}")
            return False
    
    def create_zapotrzebowanie(self, typ: str, model: str, opis: str, ilosc: int, firma_id: int) -> bool:
        """Create new order"""
        try:
            payload = {
                "typ": typ,
                "model": model,
                "opis": opis,
                "ilosc": ilosc,
                "firma_id": firma_id
            }
            
            response = self.session.post(
                f"{self.server_url}/api/v1/zapotrzebowanie",
                json=payload,
                timeout=30
            )
            
            if response.status_code == 200:
                logger.info(f"✅ Order created: {response.json()}")
                return True
            else:
                logger.error(f"❌ Order creation failed: {response.status_code}")
                return False
        
        except Exception as e:
            logger.error(f"❌ Order creation error: {e}")
            return False

# ============================================================================
# CONFIGURATION MANAGEMENT
# ============================================================================

def load_config() -> Dict:
    """Load configuration from file"""
    try:
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, 'r') as f:
                return json.load(f)
    except Exception as e:
        logger.error(f"❌ Config load failed: {e}")
    
    return {
        "server_url": "https://192.168.100.36:8443",
        "api_key": "",
        "monitoring_interval_minutes": 60,
        "printer_scan_hour": 10,
        "printer_check_interval_minutes": 30
    }

def save_config(config: Dict):
    """Save configuration to file"""
    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_FILE, 'w') as f:
            json.dump(config, f, indent=2)
        logger.info(f"✅ Config saved")
    except Exception as e:
        logger.error(f"❌ Config save failed: {e}")

# ============================================================================
# SCHEDULER
# ============================================================================

def should_scan_printers() -> bool:
    """Check if it's time to scan printers"""
    config = load_config()
    scan_hour = config.get("printer_scan_hour", 10)
    
    now = datetime.now()
    return now.hour == scan_hour and now.minute < 5

def monitor_loop(client: APIClient, interval_minutes: int):
    """Main monitoring loop"""
    logger.info(f"🔄 Starting monitor loop (interval: {interval_minutes} min)")
    
    while True:
        try:
            client.send_status_update()
            time.sleep(interval_minutes * 60)
        except Exception as e:
            logger.error(f"❌ Monitor loop error: {e}")
            time.sleep(60)

# ============================================================================
# WINDOWS SERVICE
# ============================================================================

class MPIGuardService(win32serviceutil.ServiceFramework):
    _svc_name_ = SERVICE_NAME
    _svc_display_name_ = "MPI Guard Client"
    _svc_description_ = "IT Monitoring Client Service"
    
    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.is_alive = True
        self.monitor_thread = None
    
    def SvcStop(self):
        logger.info("🛑 Service stopping...")
        self.is_alive = False
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
    
    def SvcDoRun(self):
        logger.info("🚀 Service starting...")
        
        config = load_config()
        client = APIClient(config['server_url'], config['api_key'])
        
        # Start monitor loop
        self.monitor_thread = threading.Thread(
            target=monitor_loop,
            args=(client, config.get("monitoring_interval_minutes", 60)),
            daemon=True
        )
        self.monitor_thread.start()
        
        # Keep service alive
        while self.is_alive:
            time.sleep(1)
        
        logger.info("✅ Service stopped")

# ============================================================================
# COMMAND-LINE INTERFACE
# ============================================================================

def setup_interactive():
    """Interactive setup mode"""
    logger.info("🔧 MPI Guard Client - Setup Mode")
    
    server_url = input("Server URL (default: https://192.168.100.36:8443): ").strip()
    if not server_url:
        server_url = "https://192.168.100.36:8443"
    
    api_key = input("API Key (from serwis@mpi24.pl): ").strip()
    if not api_key:
        logger.error("❌ API key is required")
        return
    
    monitoring_interval = input("Monitoring interval (minutes, default: 60): ").strip()
    if not monitoring_interval:
        monitoring_interval = "60"
    
    printer_scan_hour = input("Printer scan time (hour, default: 10): ").strip()
    if not printer_scan_hour:
        printer_scan_hour = "10"
    
    config = {
        "server_url": server_url,
        "api_key": api_key,
        "monitoring_interval_minutes": int(monitoring_interval),
        "printer_scan_hour": int(printer_scan_hour),
        "printer_check_interval_minutes": 30
    }
    
    save_config(config)
    logger.info("✅ Configuration saved")

def check_updates(client: APIClient, version: str = "1.0.0") -> bool:
    """Check for client updates"""
    try:
        response = client.session.get(
            f"{client.server_url}/api/v1/latest_version",
            timeout=10
        )
        
        if response.status_code == 200:
            data = response.json()
            new_version = data.get('version')
            
            if new_version and new_version > version:
                logger.info(f"🔄 New version available: {new_version}")
                download_url = data.get('download_url')
                if download_url:
                    # Download and restart
                    logger.info(f"📥 Downloading update from {download_url}")
                    return True
        
        return False
    except Exception as e:
        logger.warning(f"⚠️  Update check failed: {e}")
        return False

# ============================================================================
# MAIN
# ============================================================================

if __name__ == "__main__":
    if len(sys.argv) > 1:
        if sys.argv[1] == 'setup':
            setup_interactive()
        elif sys.argv[1] == 'install':
            win32serviceutil.InstallService(
                MPIGuardService,
                SERVICE_NAME,
                displayName="MPI Guard Client"
            )
            logger.info("✅ Service installed")
        elif sys.argv[1] == 'start':
            win32serviceutil.StartService(SERVICE_NAME)
            logger.info("✅ Service started")
        elif sys.argv[1] == 'stop':
            win32serviceutil.StopService(SERVICE_NAME)
            logger.info("✅ Service stopped")
        elif sys.argv[1] == 'remove':
            win32serviceutil.RemoveService(SERVICE_NAME)
            logger.info("✅ Service removed")
        else:
            MPIGuardService.HandleCommandLine(sys.argv)
    else:
        # Run in console mode
        config = load_config()
        client = APIClient(config['server_url'], config['api_key'])
        
        if not client.jwt_token:
            if not client.register_pc():
                logger.error("❌ Registration failed")
                sys.exit(1)
        
        monitor_loop(client, config.get("monitoring_interval_minutes", 60))