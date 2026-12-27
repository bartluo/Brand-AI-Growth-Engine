#!/usr/bin/env bash
# P4-M35-R1：生产 pg_backup 容器入口脚本。
# 容器 environment: 已注入 POSTGRES_* 与 BACKUP_ENCRYPTION_KEY（外部 Secret）。
# cron 不继承容器环境，故本脚本把所需变量持久化到 /etc/cron.env（source 文件），
# cron 作业先 source 再执行，确保加密密钥与数据库口令可用。
set -euo pipefail

apt-get update -qq
apt-get install -y -qq cron openssl > /dev/null

# P4-M35-R1 fail-closed：生产备份必须加密，缺失密钥时拒绝（不明文降级）。
if [ -z "${BACKUP_ENCRYPTION_KEY:-}" ]; then
  echo "[pg_backup] 错误: 缺少 BACKUP_ENCRYPTION_KEY（外部 Secret），拒绝备份，禁止明文降级。" >&2
  exit 9
fi

# 持久化运行时环境（environment: 注入值；仅本脚本需要的变量）
cat > /etc/cron.env <<EOF
export POSTGRES_HOST="$POSTGRES_HOST"
export POSTGRES_USER="$POSTGRES_USER"
export POSTGRES_PASSWORD="$POSTGRES_PASSWORD"
export POSTGRES_DB="$POSTGRES_DB"
export BACKUP_ENCRYPTION_KEY="$BACKUP_ENCRYPTION_KEY"
export RETENTION_DAYS="$RETENTION_DAYS"
EOF
chmod 0600 /etc/cron.env

# 生成 crontab：每天 03:00 UTC 加密备份。
# 关键：\$VAR / \$(date) 转义，使其在「cron 执行时」才展开（而非容器启动时），
# 从而每次备份使用不同的时间戳文件名，且密码/密钥从 source 的 /etc/cron.env 读取。
# 管道 set -o pipefail 使 pg_dump 失败不被 gzip/openssl 成功掩盖。
cat > /etc/cron.d/pg_backup <<'CRON'
0 3 * * * root /bin/bash -lc 'source /etc/cron.env; set -o pipefail; ts=$(date -u +%Y%m%d_%H%M%S); PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -h "$POSTGRES_HOST" -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --clean --if-exists | gzip | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY -out "/backups/${ts}_${POSTGRES_DB}.sql.gz.enc" && sha256sum "/backups/${ts}_${POSTGRES_DB}.sql.gz.enc" > "/backups/${ts}_${POSTGRES_DB}.sql.gz.enc.sha256" && find /backups -name "*.sql.gz.enc" -mtime +"$RETENTION_DAYS" -delete' > /var/log/pg_backup.log 2>&1
CRON
chmod 0644 /etc/cron.d/pg_backup

# 立即执行一次加密备份（容器启动即验证密钥/管道可用，fail-closed）
log() { echo "[pg_backup] $*" >> /var/log/pg_backup.log; }
log "启动首次加密备份（AES-256-CBC，管道 pipefail）..."
source /etc/cron.env
ts=$(date -u +%Y%m%d_%H%M%S)
set -o pipefail
if PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -h "$POSTGRES_HOST" -U "$POSTGRES_USER" \
     -d "$POSTGRES_DB" --no-owner --no-privileges --clean --if-exists \
   | gzip \
   | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
       -out "/backups/${ts}_${POSTGRES_DB}.sql.gz.enc" >> /var/log/pg_backup.log 2>&1 \
   && sha256sum "/backups/${ts}_${POSTGRES_DB}.sql.gz.enc" \
       > "/backups/${ts}_${POSTGRES_DB}.sql.gz.enc.sha256" >> /var/log/pg_backup.log 2>&1; then
  log "首次加密备份完成：${ts}_${POSTGRES_DB}.sql.gz.enc"
else
  log "错误：首次加密备份失败（密钥/管道问题），保持 fail-closed 不落明文。"
fi

cron
tail -f /var/log/pg_backup.log
