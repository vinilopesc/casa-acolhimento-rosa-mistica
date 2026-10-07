from django.core.exceptions import PermissionDenied

# Política de conteúdo: nenhum script inline nem de terceiros. Estilos inline são
# permitidos apenas para larguras/posições calculadas no servidor (gráficos).
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"

# Cada módulo da aplicação é protegido pelo namespace das URLs, de modo que
# uma view nova herde a regra de acesso sem depender de decorador.
MODULOS_POR_NAMESPACE = {
    "prontuario": "prontuario",
    "financeiro": "financeiro",
    "equipe": "administracao",
}


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and "Cache-Control" not in response.headers:
            # Páginas com dados pessoais não devem ficar no cache do navegador
            # (botão voltar após sair, computador compartilhado).
            response.headers["Cache-Control"] = "no-store, private"
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if match is None or not request.user.is_authenticated:
            return None
        for namespace in match.namespaces:
            modulo = MODULOS_POR_NAMESPACE.get(namespace)
            if modulo and not request.user.tem_acesso(modulo):
                raise PermissionDenied("Seu usuário não tem acesso a esta área.")
        return None
