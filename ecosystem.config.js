module.exports = {
  apps: [
    {
      name: 'ouija',
      cwd: '/srv/ouija/backend',
      interpreter: '/srv/ouija/venv/bin/python',
      interpreter_args: '-m uvicorn',
      script: 'app.main:app',
      args: '--host 127.0.0.1 --port 8000 --workers 1',
      env_file: '/srv/ouija/.env',
      watch: false,
      max_memory_restart: '400M',
      restart_delay: 3000,
      log_date_format: 'YYYY-MM-DD HH:mm:ss Z',
    },
  ],
}
