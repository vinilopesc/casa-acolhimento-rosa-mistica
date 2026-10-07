from django.urls import path

from . import views

app_name = "financeiro"

urlpatterns = [
    path("", views.painel, name="painel"),
    path("lancamentos/", views.lancamento_lista, name="lancamento_lista"),
    path("lancamentos/exportar/", views.lancamento_exportar, name="lancamento_exportar"),
    path("lancamentos/novo/", views.lancamento_novo, name="lancamento_novo"),
    path("lancamentos/<int:pk>/", views.lancamento_editar, name="lancamento_editar"),
    path("lancamentos/<int:pk>/excluir/", views.lancamento_excluir, name="lancamento_excluir"),
    path("lancamentos/<int:pk>/pagar/", views.lancamento_pagar, name="lancamento_pagar"),
    path("conciliacao/", views.conciliacao, name="conciliacao"),
    path("conciliacao/contas/<int:pk>/automatica/", views.conciliacao_automatica, name="conciliacao_automatica"),
    path("extratos/importar/", views.extrato_importar, name="extrato_importar"),
    path("extratos/<int:pk>/", views.extrato_detalhe, name="extrato_detalhe"),
    path("movimentos/vincular/", views.movimento_vincular, name="movimento_vincular"),
    path("movimentos/escolher-lancamento/", views.movimento_escolher_lancamento, name="movimento_escolher_lancamento"),
    path("movimentos/criar-lancamento/", views.movimento_criar_lancamento, name="movimento_criar_lancamento"),
    path("movimentos/ignorar/", views.movimento_ignorar, name="movimento_ignorar"),
    path("movimentos/<int:pk>/reabrir/", views.movimento_reabrir, name="movimento_reabrir"),
    path("relatorios/", views.relatorio, name="relatorio"),
    path("categorias/", views.categoria_lista, name="categoria_lista"),
    path("categorias/<int:pk>/editar/", views.categoria_editar, name="categoria_editar"),
    path("categorias/<int:pk>/alternar/", views.categoria_alternar, name="categoria_alternar"),
    path("contas/", views.conta_lista, name="conta_lista"),
    path("contas/nova/", views.conta_nova, name="conta_nova"),
    path("contas/<int:pk>/editar/", views.conta_editar, name="conta_editar"),
    path("contas/<int:pk>/alternar/", views.conta_alternar, name="conta_alternar"),
    path("contatos/", views.contato_lista, name="contato_lista"),
    path("contatos/novo/", views.contato_novo, name="contato_novo"),
    path("contatos/<int:pk>/editar/", views.contato_editar, name="contato_editar"),
    path("contatos/<int:pk>/excluir/", views.contato_excluir, name="contato_excluir"),
    path("folha/", views.folha, name="folha"),
    path("folha/gerar/", views.folha_gerar, name="folha_gerar"),
    path("folha/parametros/", views.folha_parametros, name="folha_parametros"),
    path("folha/colaboradores/novo/", views.colaborador_novo, name="colaborador_novo"),
    path("folha/colaboradores/<int:pk>/editar/", views.colaborador_editar, name="colaborador_editar"),
    path("folha/colaboradores/<int:pk>/alternar/", views.colaborador_alternar, name="colaborador_alternar"),
]
