import logging

# Nos testes, os registros em INFO do logger "acesso" (cada login/consulta) e os avisos
# de 403/405 do "django.request" só poluem a saída.
logging.getLogger("acesso").setLevel(logging.WARNING)
logging.getLogger("django.request").setLevel(logging.ERROR)
