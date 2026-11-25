# Hook: re-run SMS guard property tests when sms-voice.md changes

trigger:
  event: file_save
  pattern: ".kiro/steering/sms-voice.md"

action: |
  cd /root/ouija/backend && /root/ouija/venv/bin/pytest tests/test_sms_guard.py -v 2>&1 | tail -30
