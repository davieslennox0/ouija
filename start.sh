#!/bin/bash
cd /srv/ouija/backend
set -a; [ -f /srv/ouija/.env ] && . /srv/ouija/.env; [ -f /srv/ouija/backend/.env ] && . /srv/ouija/backend/.env; set +a
exec /srv/ouija/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
