FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Usuário sem privilégios: o processo da aplicação nunca roda como root.
RUN groupadd --system app && useradd --system --gid app --home /app app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app . .

# Arquivos estáticos com hash e compressão (WhiteNoise). A chave é descartável:
# serve apenas para o collectstatic carregar o settings durante o build.
RUN SECRET_KEY=build-somente-para-collectstatic-nao-usada-em-execucao-000000 DEBUG=false \
    python manage.py collectstatic --noinput \
    && chmod +x docker-entrypoint.sh \
    && chown -R app:app /app/staticfiles

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 CMD ["python", "healthcheck.py"]

ENTRYPOINT ["./docker-entrypoint.sh"]
# O log de acesso registra só o caminho (%(U)s), sem a query string: buscas por nome ou
# CPF não devem ficar gravadas nos logs do servidor.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "60", \
     "--access-logfile", "-", "--access-logformat", "%(h)s %(t)s \"%(m)s %(U)s\" %(s)s %(b)s %(L)ss", \
     "--forwarded-allow-ips", "*"]
