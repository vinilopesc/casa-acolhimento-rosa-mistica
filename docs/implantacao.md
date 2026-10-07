# Implantação em produção

O sistema guarda dados pessoais sensíveis (prontuários) e financeiros. Em produção ele roda com HTTPS obrigatório, segredos fora do repositório e backup diário. A configuração em `compose.prod.yaml` funciona em qualquer servidor Linux com Docker (VPS).

## O que é necessário

- Um servidor Linux com Docker e Docker Compose (2 GB de RAM são suficientes).
- Um domínio ou subdomínio (ex.: `sistema.casarosamistica.org.br`) apontando para o IP do servidor (registro DNS do tipo A).
- Portas 80 e 443 liberadas no firewall. Não exponha a porta do PostgreSQL.

## Primeira instalação

1. Copie o projeto para o servidor (por `git clone` ou cópia da pasta, sem as planilhas).
2. Crie o arquivo `.env.prod` na raiz, **somente no servidor**:

   ```env
   DOMINIO=sistema.casarosamistica.org.br
   SECRET_KEY=<gere com: python3 -c "import secrets; print(secrets.token_urlsafe(48))">
   POSTGRES_DB=acolhimento
   POSTGRES_USER=acolhimento
   POSTGRES_PASSWORD=<senha forte e exclusiva>
   BACKUP_RETENCAO_DIAS=30
   ```

   Proteja o arquivo: `chmod 600 .env.prod`.
3. Suba os serviços:

   ```bash
   docker compose -f compose.prod.yaml --env-file .env.prod up -d --build
   ```

   O Caddy obtém o certificado HTTPS automaticamente na primeira requisição ao domínio.
4. Crie as contas administradoras (uma por pessoa):

   ```bash
   docker compose -f compose.prod.yaml --env-file .env.prod exec web python manage.py createsuperuser
   ```

   As demais contas são criadas pela própria aplicação, em **Administração → Equipe**.
5. Confira a saúde: `https://<domínio>/saude/` deve responder `{"status": "ok"}`.

## Importar os dados de set/2026

Copie as planilhas para a pasta `importar/` do servidor e rode os comandos do README trocando `docker compose` por `docker compose -f compose.prod.yaml --env-file .env.prod`. Depois apague os arquivos da pasta `importar/`.

## Backups

O serviço `backup` gera um arquivo `backups/acolhimento-AAAA-MM-DD_HHMM.sql.gz` por dia e apaga os mais antigos que `BACKUP_RETENCAO_DIAS`.

- **Copie os backups para fora do servidor** regularmente (outro computador, nuvem com acesso restrito). Um backup que fica só no mesmo servidor não protege contra perda do servidor.
- **Teste a restauração** pelo menos uma vez por semestre.

### Restaurar um backup

```bash
# 1. Pare a aplicação
docker compose -f compose.prod.yaml --env-file .env.prod stop web
# 2. Recrie o banco vazio e restaure
docker compose -f compose.prod.yaml --env-file .env.prod exec db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
gunzip -c backups/acolhimento-AAAA-MM-DD_HHMM.sql.gz | docker compose -f compose.prod.yaml --env-file .env.prod exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
# 3. Suba a aplicação
docker compose -f compose.prod.yaml --env-file .env.prod start web
```

## Atualizar a aplicação

```bash
git pull   # ou copie a nova versão
docker compose -f compose.prod.yaml --env-file .env.prod up -d --build
```

As migrações rodam automaticamente na inicialização do contêiner `web`. Faça um backup manual antes de atualizações grandes:

```bash
docker compose -f compose.prod.yaml --env-file .env.prod exec db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > backups/antes-da-atualizacao.sql.gz
```

## Administração técnica (/admin/)

A equipe é gerida pela própria aplicação (**Administração → Equipe**). O painel técnico do Django em `/admin/` fica **desligado em produção**. Para uma manutenção pontual, acrescente `ADMIN_HABILITADO=true` ao `.env.prod`, recrie o contêiner `web` e remova a variável ao terminar. Mesmo ligado, ele usa o mesmo limite de tentativas de login.

## Proteções adicionais já configuradas

- Registros de auditoria (histórico de alterações, versões de relatório, registro de acessos e trilha financeira) são protegidos por gatilhos no PostgreSQL: nem um `UPDATE`/`DELETE` direto no banco consegue alterá-los.
- O log de acesso do Gunicorn não grava a query string (buscas por nome ou CPF) e os logs do Docker têm rotação (5 × 10 MB por serviço).
- Importações recusam planilhas que descompactam acima de 60 MB e arquivos OFX são lidos em tempo linear.
- O contêiner `web` tem limite de 1 GB de memória.

## Recomendações para o ambiente

- **Backups fora do servidor e criptografados.** Os arquivos `.sql.gz` contêm dados pessoais sensíveis. Ao copiá-los para outro local, criptografe (por exemplo, `gpg --symmetric arquivo.sql.gz`) e guarde a senha separada.
- **Usuário do banco sem privilégio de superusuário (opcional, defesa em profundidade).** A imagem oficial do PostgreSQL cria `POSTGRES_USER` como superusuário. Se houver um DBA disponível, crie um papel próprio para a aplicação, dono do banco, sem `SUPERUSER`, e use-o em `POSTGRES_USER` do serviço `web`.

## Checklist de segurança

- [ ] `.env.prod` existe só no servidor, com `chmod 600`, e nunca entra no git.
- [ ] `SECRET_KEY` e `POSTGRES_PASSWORD` são exclusivos da produção.
- [ ] O site abre somente em `https://` e o navegador mostra o cadeado.
- [ ] Cada pessoa tem sua própria conta; ninguém compartilha senha.
- [ ] Contas de quem deixou a equipe são desativadas em **Equipe**.
- [ ] Os backups são copiados para fora do servidor e a restauração foi testada.
- [ ] O **Registro de acessos** é revisado periodicamente pela gestão.
- [ ] Os dados de demonstração **não** foram carregados na produção (o comando recusa rodar com `DEBUG=false`).
- [ ] `ADMIN_HABILITADO` não está ligado no dia a dia.
