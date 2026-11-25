# Hook: run pytest on backend .py file save

trigger:
  event: file_save
  pattern: "backend/**/*.py"

action: |
  cd /root/ouija/backend && /root/ouija/venv/bin/pytest -q --tb=short --ignore=tests/test_sms_guard.py 2>&1 | tail -20
