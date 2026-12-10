#!/bin/sh
# PostgreSQL 自定义格式备份 + 上传目录打包。在本目录执行：./backup.sh
set -eu
cd "$(dirname "$0")"

if [ ! -f .env ]; then
  echo "缺少 .env，请先 cp .env.example .env 并填写 POSTGRES_PASSWORD" >&2
  exit 1
fi

mkdir -p backups
timestamp=$(date +%Y%m%d-%H%M%S)

if ! docker compose ps -q postgres | grep -q .; then
  echo "PostgreSQL 容器未运行，请先 docker compose up -d" >&2
  exit 1
fi

output="backups/nomi-$timestamp.dump"
docker compose exec -T postgres sh -c \
  'pg_dump --format=custom --no-owner --no-acl --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' \
  > "$output"

if [ ! -s "$output" ]; then
  rm -f "$output"
  echo "pg_dump 输出为空，备份失败" >&2
  exit 1
fi

sha256sum "$output" > "$output.sha256" 2>/dev/null || true

# 附件目录一并归档（NOMI_DATA_DIR 默认 ./data）。
data_dir=$(grep -E '^NOMI_DATA_DIR=' .env | tail -1 | cut -d= -f2- || true)
if [ -z "$data_dir" ]; then
  data_dir="./data"
fi
if [ -d "$data_dir/uploads" ]; then
  tar -czf "backups/uploads-$timestamp.tar.gz" -C "$data_dir" uploads
  echo "附件备份完成：backups/uploads-$timestamp.tar.gz"
else
  echo "未找到 $data_dir/uploads，跳过附件备份" >&2
fi

echo "数据库备份完成：$output"
