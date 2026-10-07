from django.urls import include, path

from . import views

equipe_patterns = [
    path("", views.equipe_lista, name="lista"),
    path("nova/", views.equipe_nova, name="nova"),
    path("<int:pk>/editar/", views.equipe_editar, name="editar"),
    path("<int:pk>/senha/", views.equipe_senha, name="senha"),
    path("<int:pk>/situacao/", views.equipe_situacao, name="situacao"),
    path("acessos/", views.equipe_acessos, name="acessos"),
]

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("busca/", views.busca, name="busca"),
    path("minha-conta/", views.minha_conta, name="minha_conta"),
    path("ajuda/", views.ajuda, name="ajuda"),
    path("sessao/manter/", views.manter_sessao, name="manter_sessao"),
    path("equipe/", include((equipe_patterns, "equipe"))),
]
