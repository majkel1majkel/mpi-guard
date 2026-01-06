# MPI GUARD v1.0 - Przewodnik Instalacji dla Początkujących

## 🚀 Szybki Start

MPI Guard to system monitoringu IT dla małych/średnich firm. Ten przewodnik przeprowadzi Cię przez całą instalację od zera.

---

## 📋 Wymagania

### Serwer (Raspberry Pi 5 8GB)
- Raspberry Pi 5 z 8GB RAM
- Zasilacz 27W USB-C
- Karta SD 64GB+
- Sieć LAN do RPi
- IP stały: `192.168.100.36`

### Klienci (PC Windows)
- Windows 10/11 Pro lub lepiej
- Dostęp administratora (do instalacji)
- Połączenie sieciowe

### Oprogramowanie (zainstalowane przez script)
- Python 3.10+
- PostgreSQL 14
- Redis
- Nginx
- Grafana (opcjonalnie)

---

## 🔧 KROKI INSTALACJI

### **Krok 1: Przygotowanie RPi**

#### 1a. Instalacja Raspberry Pi OS

1. Pobierz [Raspberry Pi Imager](https://www.raspberrypi.com/software/)
2. Wstaw kartę SD do komputera
3. Otwórz Imager i wybierz:
   - OS: **Raspberry Pi OS (64-bit)**
   - Storage: Twoja karta SD
4. Kliknij **Write** i czekaj ~5 minut
5. Włóż kartę do RPi i uruchom

#### 1b. Konfiguracja RPi

```bash
# SSH do RPi
ssh pi@192.168.100.36

# Hasło: raspberry (domyślne)

# Zmień hasło
passwd

# Ustaw IP stały (opcjonalnie, jeśli router to umożliwia)
# Lub ustaw rezerwację w routerze dla MAC adresu RPi
```

---

### **Krok 2: Wdrożenie Serwera**

#### 2a. Pobierz pliki MPI Guard

```bash
# Na RPi
cd /home/pi
git clone https://github.com/yourusername/mpi-guard.git
cd mpi-guard

# Lub kopiuj ręcznie:
# - schema.sql
# - main.py
# - requirements.txt
# - deploy_rpi.sh
# - nginx.conf
# - mpi-guard-fastapi.service
```

#### 2b. Uruchom deployment script

```bash
# Upewnij się że jesteś w /home/pi/mpi-guard
ls -la

# Spraw że skrypt jest executable
chmod +x deploy_rpi.sh

# Uruchom deployment (może trwać ~10-15 minut)
./deploy_rpi.sh

# Skrypt zainstaluje:
# ✅ PostgreSQL
# ✅ Redis
# ✅ Python environment
# ✅ FastAPI serwer
# ✅ Nginx reverse proxy
# ✅ Systemd services
# ✅ TLS certificate
# ✅ Backup automation
```

#### 2c. Konfiguracja .env

```bash
# Edytuj konfigurację
sudo nano /etc/mpi-guard/.env

# Zmień wartości na rzeczywiste:
# - JWT_SECRET: generuj random key (openssl rand -hex 32)
# - SMTP_PASSWORD: Gmail app password (nie zwykłe hasło!)
# - DATABASE_URL: zmień hasło bazy
```

Wygeneruj JWT_SECRET:
```bash
openssl rand -hex 32
# Skopiuj output i wklej do .env
```

#### 2d. Gmail App Password (jeśli używasz Gmaila)

1. Idź do [Google Account Security](https://myaccount.google.com/security)
2. Włącz **2-Step Verification**
3. Przejdź do **App passwords**
4. Wybierz Mail → Windows Computer
5. Skopiuj wygenerowane hasło do .env

#### 2e. Restart serwisów

```bash
# Restart FastAPI
sudo systemctl restart mpi-guard-fastapi.service

# Sprawdzenie status
sudo systemctl status mpi-guard-fastapi.service

# Logi
sudo journalctl -u mpi-guard-fastapi.service -f
```

---

### **Krok 3: Sprawdzenie Serwera**

#### 3a. Test HTTP

```bash
# Z RPi
curl http://localhost:8000/

# Powinno zwrócić JSON:
# {"status":"ok","service":"MPI Guard v1.0","docs":"/docs"}
```

#### 3b. Test HTTPS (Nginx)

```bash
# Z RPi
curl -k https://localhost:8443/

# -k ignoruje self-signed cert warning
```

#### 3c. Test z innego PC w sieci

```bash
# Z PC Windows (PowerShell)
Invoke-WebRequest -Uri "https://192.168.100.36:8443/" -SkipCertificateCheck

# Lub z przeglądarki:
# https://192.168.100.36:8443/docs
# (będzie warning o certyfikacie - to OK)
```

---

### **Krok 4: Swagger API Dokumentacja**

1. Otwórz w przeglądarce: `https://192.168.100.36:8443/docs`
2. Zaakceptuj certyfikat (self-signed warning)
3. Powinieneś zobaczyć Swagger UI z listą wszystkich endpointów

---

### **Krok 5: Tworzenie Pierwszej Firmy**

#### 5a. Wygeneruj API Key dla firmy

```bash
# Na RPi (lub gdziekolwiek z Pythonem)
python3 << 'EOF'
import bcrypt
api_key = "sk_live_example_firma_01"
hashed = bcrypt.hashpw(api_key.encode(), bcrypt.gensalt(12)).decode()
print(f"API Key: {api_key}")
print(f"Hashed: {hashed}")
EOF
```

#### 5b. Dodaj firmę do bazy

```bash
# Zaloguj się do PostgreSQL
psql -U serwis -d serwis_db

# Wklejaj SQL (zamieniając wartości):
INSERT INTO firmy (nazwa, nip, api_key, max_stanowisk, status)
VALUES (
    'Przykładowa Firma Sp. z o.o.',
    '1234567890123',
    '$2b$12$...hashed_key...',  -- Wklej hashed key z kroku 5a
    10,
    'aktywna'
);

# Potem EXIT
\q
```

#### 5c. Sprawdź czy się dodała

```bash
psql -U serwis -d serwis_db -c "SELECT * FROM firmy;"
```

---

### **Krok 6: Instalacja Windows Klienta**

#### 6a. Przygotuj klienta

```bash
# Na PC Windows z dostępem do RPi
# Pobierz client_service.py

# Otwórz PowerShell jako Administrator
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# Przejdź do folderu z plikiem
cd C:\path\to\client_service

# Uruchom setup
python client_service.py setup

# Zostaniesz poproszony o:
# - Server URL: https://192.168.100.36:8443
# - API Key: sk_live_example_firma_01 (z kroku 5a)
# - Monitoring interval: 60 (minut)
# - Printer scan time: 10 (godzina)
```

#### 6b. Zainstaluj jako Windows Service

```bash
# Nadal jako Administrator
python client_service.py install

# Uruchom service
python client_service.py start

# Sprawdź logi
Get-Content "C:\ProgramData\MPI Guard\logs\client.log" -Tail 50
```

#### 6c. Weryfikuj działanie

```bash
# Powinny pojawić się logi w:
# C:\ProgramData\MPI Guard\logs\client.log

# Sprawdź bazy na RPi:
psql -U serwis -d serwis_db -c "SELECT * FROM komputery;"

# Powinien być zarejestrowany PC z HWID
```

---

### **Krok 7: Grafana Dashboard (Opcjonalnie)**

#### 7a. Instalacja Grafana

```bash
# Na RPi
sudo apt install grafana-server

sudo systemctl start grafana-server
sudo systemctl enable grafana-server

# Dostępna na: http://192.168.100.36:3000
```

#### 7b. Konfiguracja Grafana

1. Otwórz `http://192.168.100.36:3000`
2. Login: `admin` / `admin` (zmień hasło!)
3. Dodaj Data Source:
   - Type: PostgreSQL
   - Host: `localhost:5432`
   - Database: `serwis_db`
   - User: `serwis`
   - Password: twoje hasło z .env
4. Importuj dashboard:
   - Configuration → Dashboards → Import
   - Paste JSON z `grafana_dashboard.json`
   - Wybierz Data Source → PostgreSQL
   - Import

---

## 📝 WAŻNE NOTATKI

### Certyfikat TLS (Self-signed)

Instalacja tworzy self-signed certyfikat. W przeglądarce będą ostrzeżenia "Untrusted" - to normalne na dev/test.

Jeśli chcesz prawdziwy certyfikat na produkcji:
```bash
# Let's Encrypt (wymaga domeny)
sudo apt install certbot python3-certbot-nginx
sudo certbot certonly --nginx -d twoja.domena.pl

# Potem update /etc/mpi-guard/.env
```

### Backup bazy danych

Backup automatycznie codziennie o 2:00 AM:
```bash
# Lokalizacja: /var/backups/mpi-guard/
ls -la /var/backups/mpi-guard/

# Ręczny backup:
/home/pi/mpi-guard/backup.sh
```

### Logi

```bash
# FastAPI logi:
sudo journalctl -u mpi-guard-fastapi.service -f

# Nginx logi:
sudo tail -f /var/log/mpi-guard/nginx_error.log

# Client logi (Windows):
Get-Content "C:\ProgramData\MPI Guard\logs\client.log"
```

### Rate Limiting

API jest limitowany do 10 żądań/minutę per IP. Konfigurowalny w `.env`:
```
RATE_LIMIT_REQUESTS=10
RATE_LIMIT_PERIOD=60
```

---

## 🐛 TROUBLESHOOTING

### Problem: "Connection refused" do serwera

```bash
# Sprawdź czy serwis działa
sudo systemctl status mpi-guard-fastapi.service

# Sprawdź porty
sudo netstat -tlnp | grep 8000

# Restart
sudo systemctl restart mpi-guard-fastapi.service
```

### Problem: Klient się nie łączy

```bash
# Sprawdź konfigurację
cat "C:\ProgramData\MPI Guard\config.json"

# Sprawdź logi
Get-Content "C:\ProgramData\MPI Guard\logs\client.log" -Tail 100

# Test conectivity
ping 192.168.100.36
```

### Problem: Baza się nie ładuje

```bash
# Sprawdź PostgreSQL
sudo systemctl status postgresql

# Test połączenia
psql -U serwis -d serwis_db -c "SELECT 1"

# Logi PostgreSQL
sudo tail -f /var/log/postgresql/postgresql*.log
```

---

## 📞 SUPPORT

**Email:** serwis@mpi24.pl

**Issues:** https://github.com/yourusername/mpi-guard/issues

---

## ✅ CHECKLIST - Po Instalacji

- [ ] RPi uruchomiony i dostępny na 192.168.100.36
- [ ] PostgreSQL działa i zawiera bazę `serwis_db`
- [ ] Redis działa
- [ ] FastAPI serwer działa (https://192.168.100.36:8443/docs)
- [ ] Nginx reverse proxy działa (TLS 1.3)
- [ ] Tworzone są TLS certyfikaty
- [ ] .env konfiguracja ustawiona z real credentials
- [ ] Pierwsza firma dodana do bazy
- [ ] Windows client zainstalowany na PC
- [ ] PC zarejestrowany w bazie (widać w komputery)
- [ ] Email alerty wysyłane (test /api/v1/health)
- [ ] Grafana uruchomiona (opcjonalnie)
- [ ] Backupy automatyczne działają

---

## 🎉 Gotowe!

Gratulacje! MPI Guard v1.0 jest zainstalowany i gotowy do pracy.

Zarezerwuj czasowo na szkolenie dla techników:
1. Jak dodawać nowe PC
2. Jak tworzyć zgłoszenia
3. Jak przeglądać alerty

**Happy monitoring! 🚀**