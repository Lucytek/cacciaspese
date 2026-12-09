#!/usr/bin/env bash
# Installa Caccia Spese come servizio di sistema, crea il primo account e la pubblica in HTTPS
# con Tailscale Funnel sulla porta 10000 (Cacciaprezzi resta com'è sulla 443).
# Uso: sudo bash installa.sh
set -euo pipefail

UTENTE="${SUDO_USER:-$(logname)}"
DIR="/home/$UTENTE/caccia-spese"
PORTA_LOCALE=8789
PORTA_PUBBLICA=10000
if [ "$(id -u)" -ne 0 ]; then echo "Avvialo con sudo"; exit 1; fi
DOMINIO="$(tailscale status --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"

echo "== 1. Dipendenze Python"
[ -x "$DIR/venv/bin/python" ] || sudo -u "$UTENTE" python3 -m venv "$DIR/venv"
sudo -u "$UTENTE" "$DIR/venv/bin/pip" install -q -r "$DIR/requirements.txt"
mkdir -p "$DIR/data" && chown "$UTENTE": "$DIR/data"

echo "== 2. Account dell'app"
cd "$DIR"
if sudo -u "$UTENTE" ./venv/bin/python -c 'from app import auth; import sys; sys.exit(0 if auth.is_configured() else 1)'; then
  echo "Account già presenti: $(sudo -u "$UTENTE" ./venv/bin/python -m app.utenti elenco | tr '\n' ' ')"
else
  read -rp "Nome utente per Caccia Spese (minuscole, es. il tuo nome): " NOME
  sudo -u "$UTENTE" ./venv/bin/python -m app.utenti aggiungi "$NOME"
fi

echo "== 3. Servizio systemd"
cat > /etc/systemd/system/caccia-spese.service <<EOF
[Unit]
Description=Caccia Spese (scadenze e spese fisse)
After=network-online.target
Wants=network-online.target

[Service]
User=$UTENTE
WorkingDirectory=$DIR
ExecStart=$DIR/venv/bin/python -m app.main
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1
Environment=MALLOC_ARENA_MAX=2
Environment=HOST=127.0.0.1
Environment=PORT=$PORTA_LOCALE
Environment=NOTIFY_HOUR=9
Environment=PUSH_CONTACT=https://$DOMINIO:$PORTA_PUBBLICA
# Limiti di sicurezza: non può mai prendersi più di così
MemoryHigh=100M
MemoryMax=200M
CPUQuota=50%
Nice=10
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$DIR/data
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable caccia-spese.service
systemctl restart caccia-spese.service
sleep 3
systemctl is-active caccia-spese.service
STATO=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$PORTA_LOCALE/api/state")
if [ "$STATO" != "401" ]; then echo "Il login non risulta attivo (risposta $STATO). Interrotto per sicurezza."; exit 1; fi
echo "Login attivo: senza password i dati non sono accessibili (risposta 401)."

echo "== 4. Tailscale Funnel sulla porta $PORTA_PUBBLICA (Cacciaprezzi non viene toccata)"
if tailscale funnel --bg --https=$PORTA_PUBBLICA "http://127.0.0.1:$PORTA_LOCALE"; then
  echo
  tailscale funnel status
  echo
  echo "Fatto. Apri dal telefono, anche senza Tailscale: https://$DOMINIO:$PORTA_PUBBLICA"
  echo "(La prima volta l'indirizzo può impiegare qualche minuto a funzionare.)"
else
  echo "Funnel non è riuscito. Controlla in https://login.tailscale.com/admin/acls che sia permesso, poi rilancia lo script."
  exit 1
fi
