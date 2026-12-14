#!/bin/bash
# Diegimas: sudo bash install.sh
set -e
apt-get update -q
apt-get install -y -q ffmpeg python3-venv python3-pip debian-keyring debian-archive-keyring apt-transport-https curl

mkdir -p /opt/reels
cp "$(dirname "$0")/server.py" /opt/reels/server.py
cd /opt/reels
[ -f token.txt ] || openssl rand -hex 16 > token.txt
python3 -m venv venv
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q flask waitress yt-dlp faster-whisper

cat > /etc/systemd/system/reels.service <<'UNIT'
[Unit]
Description=Receptai video extractor
After=network.target

[Service]
WorkingDirectory=/opt/reels
ExecStart=/opt/reels/venv/bin/python /opt/reels/server.py
Restart=always
Environment=WHISPER_MODEL=small

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now reels

# Caddy (HTTPS)
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q && apt-get install -y -q caddy
fi
IP=$(curl -s -4 ifconfig.me)
HOST="reels-$(echo "$IP" | tr . -).sslip.io"
BLOCK="
$HOST {
    reverse_proxy 127.0.0.1:8090 {
        transport http {
            read_timeout 600s
        }
    }
}
"
if [ -s /etc/caddy/Caddyfile ] && ! grep -q "$HOST" /etc/caddy/Caddyfile; then
  echo "$BLOCK" >> /etc/caddy/Caddyfile        # Caddy jau naudojamas (pvz. teniso botui) – tik pridedam
elif ! grep -q "$HOST" /etc/caddy/Caddyfile 2>/dev/null; then
  echo "$BLOCK" > /etc/caddy/Caddyfile
fi
systemctl restart caddy
command -v ufw >/dev/null && ufw allow 80/tcp >/dev/null && ufw allow 443/tcp >/dev/null || true

echo
echo "================================================"
echo " Serverio adresas:  https://$HOST"
echo " Serverio raktas:   $(cat /opt/reels/token.txt)"
echo "================================================"
echo "Šiuos du dalykus įvesk Receptai puslapio nustatymuose."
