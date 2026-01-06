#!/bin/bash
# ============================================================================
# MPI GUARD v1.0 - RPi 5 Deployment Script
# Installation & Configuration for Raspberry Pi 5 8GB
# ============================================================================

set -e

echo "🚀 MPI Guard v1.0 - RPi 5 Deployment"
echo "======================================"

# ============================================================================
# 1. SYSTEM UPDATES
# ============================================================================

echo "📦 Updating system packages..."
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-pip python3-venv postgresql postgresql-contrib redis-server nginx git curl wget

# ============================================================================
# 2. CREATE MPI GUARD USER & DIRECTORIES
# ============================================================================

echo "👤 Creating mpi-guard directory structure..."
sudo mkdir -p /home/pi/mpi-guard
sudo mkdir -p /etc/mpi-guard
sudo mkdir -p /var/log/mpi-guard
sudo chown pi:pi /home/pi/mpi-guard
sudo chown pi:pi /etc/mpi-guard
sudo chown pi:pi /var/log/mpi-guard
chmod 750 /etc/mpi-guard

# ============================================================================
# 3. PYTHON VIRTUAL ENVIRONMENT
# ============================================================================

echo "🐍 Setting up Python virtual environment..."
cd /home/pi/mpi-guard
python3 -m venv venv
source venv/bin/activate

echo "📚 Installing Python dependencies..."
pip install --upgrade pip setuptools wheel
pip install -r requirements.txt

# ============================================================================
# 4. DATABASE SETUP (PostgreSQL)
# ============================================================================

echo "🗄️  Setting up PostgreSQL..."
sudo systemctl start postgresql
sudo systemctl enable postgresql

# Create database and user
sudo -u postgres psql << EOF
CREATE USER serwis WITH PASSWORD 'serwis_db_password';
CREATE DATABASE serwis_db OWNER serwis;
ALTER USER serwis CREATEDB;
GRANT ALL PRIVILEGES ON DATABASE serwis_db TO serwis;
EOF

# Create schema
psql -U serwis -d serwis_db -f schema.sql

echo "✅ PostgreSQL configured"

# ============================================================================
# 5. REDIS SETUP
# ============================================================================

echo "🔴 Setting up Redis..."
sudo systemctl start redis-server
sudo systemctl enable redis-server

echo "✅ Redis configured"

# ============================================================================
# 6. TLS CERTIFICATE GENERATION (Self-signed)
# ============================================================================

echo "🔐 Generating self-signed TLS certificate..."
sudo openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
    -keyout /etc/mpi-guard/key.pem \
    -out /etc/mpi-guard/cert.pem \
    -subj "/C=PL/ST=Mazovia/L=Warsaw/O=MPI/CN=192.168.100.36"

sudo chmod 644 /etc/mpi-guard/cert.pem
sudo chmod 600 /etc/mpi-guard/key.pem

echo "✅ TLS certificate generated"

# ============================================================================
# 7. ENVIRONMENT CONFIGURATION
# ============================================================================

echo "⚙️  Creating .env configuration..."
cat > /etc/mpi-guard/.env << 'EOF'
DATABASE_URL=postgresql://serwis:serwis_db_password@localhost:5432/serwis_db
REDIS_URL=redis://localhost:6379
JWT_SECRET=your-secret-key-change-this
JWT_ALGORITHM=HS256
JWT_EXPIRATION_HOURS=24
MONITORING_INTERVAL_MINUTES=60
PRINTER_SCAN_TIME_HOURS=10
PRINTER_CHECK_INTERVAL_MINUTES=30
TLS_CERT_PATH=/etc/mpi-guard/cert.pem
TLS_KEY_PATH=/etc/mpi-guard/key.pem
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=DEBUG
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=serwis@mpi24.pl
SMTP_PASSWORD=your-app-password
ALERT_EMAIL=serwis@mpi24.pl
RATE_LIMIT_REQUESTS=10
RATE_LIMIT_PERIOD=60
EOF

sudo chmod 640 /etc/mpi-guard/.env
echo "✅ .env configured"

# ============================================================================
# 8. NGINX CONFIGURATION
# ============================================================================

echo "🌐 Configuring Nginx..."
sudo cp nginx.conf /etc/nginx/sites-available/mpi-guard
sudo ln -sf /etc/nginx/sites-available/mpi-guard /etc/nginx/sites-enabled/mpi-guard
sudo rm -f /etc/nginx/sites-enabled/default

# Test Nginx config
sudo nginx -t

# Start Nginx
sudo systemctl start nginx
sudo systemctl enable nginx

echo "✅ Nginx configured"

# ============================================================================
# 9. SYSTEMD SERVICES SETUP
# ============================================================================

echo "⚙️  Installing systemd services..."

# FastAPI service
sudo cp mpi-guard-fastapi.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable mpi-guard-fastapi.service

# PostgreSQL
sudo systemctl enable postgresql.service

# Redis
sudo systemctl enable redis-server.service

# Nginx
sudo systemctl enable nginx.service

echo "✅ Systemd services installed"

# ============================================================================
# 10. LOG ROTATION
# ============================================================================

echo "📝 Setting up log rotation..."
cat > /tmp/mpi-guard-logrotate << 'EOF'
/var/log/mpi-guard/*.log {
    daily
    missingok
    rotate 30
    compress
    delaycompress
    notifempty
    create 0644 pi pi
    sharedscripts
}
EOF

sudo cp /tmp/mpi-guard-logrotate /etc/logrotate.d/mpi-guard
echo "✅ Log rotation configured"

# ============================================================================
# 11. FIREWALL CONFIGURATION (UFW)
# ============================================================================

echo "🔥 Configuring firewall..."
sudo ufw allow 22/tcp      # SSH
sudo ufw allow 8443/tcp    # HTTPS API
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw enable

echo "✅ Firewall configured"

# ============================================================================
# 12. BACKUP SCRIPT
# ============================================================================

echo "💾 Creating backup script..."
cat > /home/pi/mpi-guard/backup.sh << 'EOF'
#!/bin/bash
BACKUP_DIR=/var/backups/mpi-guard
mkdir -p $BACKUP_DIR

# Database backup
pg_dump -U serwis serwis_db | gzip > $BACKUP_DIR/db_$(date +%Y%m%d_%H%M%S).sql.gz

# Keep last 30 days
find $BACKUP_DIR -type f -mtime +30 -delete

echo "✅ Backup completed: $BACKUP_DIR"
EOF

chmod +x /home/pi/mpi-guard/backup.sh

# Add to crontab
(crontab -l 2>/dev/null; echo "0 2 * * * /home/pi/mpi-guard/backup.sh") | crontab -

echo "✅ Backup script installed"

# ============================================================================
# 13. START SERVICES
# ============================================================================

echo "🚀 Starting services..."
sudo systemctl start mpi-guard-fastapi.service
sudo systemctl status mpi-guard-fastapi.service

# ============================================================================
# 14. SUMMARY
# ============================================================================

echo ""
echo "======================================"
echo "✅ MPI GUARD v1.0 - DEPLOYMENT COMPLETE!"
echo "======================================"
echo ""
echo "📋 Summary:"
echo "  • Server: https://192.168.100.36:8443"
echo "  • API Docs: https://192.168.100.36:8443/docs"
echo "  • Database: PostgreSQL (serwis_db)"
echo "  • Cache: Redis"
echo "  • Config: /etc/mpi-guard/.env"
echo "  • Logs: /var/log/mpi-guard/"
echo "  • Backups: /var/backups/mpi-guard/"
echo ""
echo "🔐 IMPORTANT: Change these in /etc/mpi-guard/.env:"
echo "  • JWT_SECRET (generate new random key)"
echo "  • SMTP_PASSWORD (Gmail app password)"
echo ""
echo "📚 Next steps:"
echo "  1. Edit /etc/mpi-guard/.env with real credentials"
echo "  2. Create admin user (POST /api/v1/register_pc with API key)"
echo "  3. Install Windows client on PC machines"
echo "  4. Configure Grafana on http://192.168.100.36:3000"
echo ""
echo "✨ Setup complete!"