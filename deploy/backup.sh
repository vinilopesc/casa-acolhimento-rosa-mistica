#!/bin/sh
# Backup diário do PostgreSQL com retenção. Roda dentro do serviço "backup" do compose.prod.yaml.
# Restauração: veja docs/implantacao.md ("Restaurar um backup").
set -eu

RETENCAO_DIAS="${RETENCAO_DIAS:-30}"
mkdir -p /backups

while true; do
  ARQUIVO="/backups/acolhimento-$(date +%Y-%m-%d_%H%M).sql.gz"
  if pg_dump --no-owner --no-privileges | gzip -9 > "$ARQUIVO.tmp"; then
    mv "$ARQUIVO.tmp" "$ARQUIVO"
    echo "$(date '+%F %T') backup concluído: $ARQUIVO"
  else
    rm -f "$ARQUIVO.tmp"
    echo "$(date '+%F %T') ERRO: falha no backup" >&2
  fi
  find /backups -name 'acolhimento-*.sql.gz' -mtime "+$RETENCAO_DIAS" -delete
  sleep 86400
done
