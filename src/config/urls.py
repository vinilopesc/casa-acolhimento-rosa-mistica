from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from core import views as core_views

urlpatterns = [
    path("entrar/", core_views.EntrarView.as_view(), name="login"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path("saude/", core_views.saude, name="saude"),
    path("favicon.ico", core_views.favicon),
    path("financeiro/", include("financeiro.urls")),
    path("", include("prontuario.urls")),
    path("", include("core.urls")),
]

if settings.ADMIN_HABILITADO:
    urlpatterns.insert(0, path("admin/", admin.site.urls))

handler403 = "core.views.erro_403"
handler404 = "core.views.erro_404"
