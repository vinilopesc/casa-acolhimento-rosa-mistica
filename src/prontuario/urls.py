from django.urls import path

from . import views

app_name = "prontuario"

urlpatterns = [
    path("painel/", views.painel, name="painel"),
    path("acolhidas/", views.acolhida_lista, name="acolhida_lista"),
    path("acolhidas/nova/", views.acolhida_nova, name="acolhida_nova"),
    path("acolhidas/exportar/", views.acolhida_exportar, name="acolhida_exportar"),
    path("acolhidas/<int:pk>/", views.acolhida_detalhe, name="acolhida_detalhe"),
    path("acolhidas/<int:pk>/editar/", views.acolhida_editar, name="acolhida_editar"),
    path("acolhidas/<int:pk>/imprimir/", views.acolhida_imprimir, name="acolhida_imprimir"),
    path("acolhidas/<int:pk>/historico-inicial/", views.historico_inicial_editar, name="historico_inicial_editar"),
    path("acolhidas/<int:pk>/retorno/", views.acolhimento_entrada, name="acolhimento_entrada"),
    path("acolhidas/<int:pk>/objetivos/", views.objetivo_adicionar, name="objetivo_adicionar"),
    path("acolhidas/<int:pk>/relatorios/novo/", views.relatorio_novo, name="relatorio_novo"),
    path("acolhimentos/<int:pk>/saida/", views.acolhimento_saida, name="acolhimento_saida"),
    path("acolhimentos/<int:pk>/saida/corrigir/", views.acolhimento_saida_editar, name="acolhimento_saida_editar"),
    path("acolhimentos/<int:pk>/saida/desfazer/", views.acolhimento_desfazer_saida, name="acolhimento_desfazer_saida"),
    path("acolhimentos/<int:pk>/entrada/corrigir/", views.acolhimento_editar, name="acolhimento_editar"),
    path("objetivos/<int:pk>/concluir/", views.objetivo_concluir, name="objetivo_concluir"),
    path("projetos/<int:pk>/concluir/", views.projeto_concluir, name="projeto_concluir"),
    path("relatorios/", views.relatorio_lista, name="relatorio_lista"),
    path("relatorios/exportar/", views.relatorio_exportar, name="relatorio_exportar"),
    path("relatorios/<int:pk>/", views.relatorio_detalhe, name="relatorio_detalhe"),
    path("relatorios/<int:pk>/corrigir/", views.relatorio_editar, name="relatorio_editar"),
    path("indicadores/", views.indicadores, name="indicadores"),
    path("indicadores/exportar/", views.indicadores_exportar, name="indicadores_exportar"),
    path("motivos-de-saida/", views.motivo_lista, name="motivo_lista"),
    path("motivos-de-saida/<int:pk>/editar/", views.motivo_editar, name="motivo_editar"),
    path("motivos-de-saida/<int:pk>/alternar/", views.motivo_alternar, name="motivo_alternar"),
]
