# Manual da equipe

Guia rápido do sistema da Casa de Acolhimento Rosa Mística. Cada pessoa entra com a própria conta: assim o sistema registra quem fez cada alteração.

## Entrar e sair

- Acesse o endereço do sistema e entre com usuário e senha. Troque a senha inicial em **Minha conta** (clique no seu nome, no canto inferior do menu).
- Depois de 5 tentativas erradas, a conta fica bloqueada por 15 minutos.
- A sessão termina após 2 horas sem uso ou ao fechar o navegador. Em computador compartilhado, use **Sair do sistema**.
- Atalho: aperte **/** em qualquer tela para buscar uma acolhida pelo nome ou pelo número do prontuário.

---

## Prontuário

### Painel

Mostra quantas mulheres estão na Casa hoje — cada círculo é uma acolhida (passe o mouse para ver o nome). O círculo com ponto dourado ainda não tem o relatório do mês. Abaixo ficam as **pendências do mês**: relatórios, documentação e projetos de vida a completar.

### Cadastrar uma acolhida

1. **Antes, procure pelo nome** na busca. Se ela já passou pela Casa, não crie outro prontuário: abra o existente e use **Registrar retorno**.
2. Clique em **Cadastrar acolhida** e preencha:
   - **Identificação** — dados pessoais. Se não souber a data de nascimento, informe só a idade.
   - **Entrada e atendimento** — data de entrada (obrigatória), encaminhamento, documentação.
   - **Histórico inicial** — o relato da assistente social (obrigatório).
3. Salve. O prontuário abre com o acolhimento em andamento.

### Lista de acolhidas

Em **Acolhidas**, filtre por quem está **na Casa** ou é **egressa**, busque por nome, nome social, CPF ou número do prontuário e use **Exportar planilha** para a lista com os filtros aplicados (a exportação fica registrada).

### O prontuário

No topo fica o **fio da trajetória**: cada passagem pela Casa é um trecho entre a entrada (círculo cheio) e a saída (círculo vazado). O círculo dourado é hoje. Abaixo, as abas:

| Aba | Para quê |
|---|---|
| Resumo | Visão geral, situação atual, projeto de vida e últimos registros |
| Histórico inicial | Relato completo; use **Atualizar** quando a situação mudar |
| Acolhimentos | Todas as passagens, com dados de entrada e saída. Corrija datas pelo menu “…” |
| Projeto de vida | Objetivos combinados com a acolhida |
| Relatórios | Relatórios mensais |
| Alterações | Tudo que mudou no prontuário: quem, quando, antes e depois |

Use **Imprimir** para gerar a versão em folha A4 (ou salvar em PDF). A impressão fica registrada.

### Registrar a saída

No prontuário, **Registrar saída** → informe a data, marque um ou mais motivos e, se quiser, observações. A saída encerra o acolhimento. Errou algum dado? Em **Acolhimentos**, menu “…” → **Corrigir saída**. Se a saída foi registrada na pessoa errada, uma administradora pode **Desfazer saída**.

### Registrar o retorno

No prontuário de quem já saiu, **Registrar retorno**: abre um novo acolhimento e permite atualizar o histórico inicial. As passagens anteriores continuam guardadas.

### Projeto de vida

Na aba **Projeto de vida**, escreva cada objetivo e clique em **Adicionar**. Quando for alcançado, **Concluir** — objetivo concluído não é reaberto; se surgir nova necessidade, crie outro objetivo. Uma administradora marca o projeto como **completo**; ele continua aceitando objetivos.

### Relatórios mensais

- No prontuário, **Novo relatório** (um por mês). Só o **resumo** é obrigatório. O relatório do mês anterior aparece ao lado para consulta.
- Para corrigir, abra o relatório → **Corrigir**. A versão anterior fica guardada no histórico de correções.
- Em **Relatórios mensais** (menu), veja todos por período ou acolhida, e **Relatórios de <mês>** para saber quem ainda está pendente. **Exportar planilha** gera o arquivo para prestação de contas.

### Indicadores

Números calculados dos prontuários, por período e por acolhida: quem está na Casa, entradas, saídas, retornos, permanência média, documentação pendente e o perfil (faixa etária, escolaridade, encaminhamento...). Cada número diz se conta **acolhidas** (pessoas) ou **acolhimentos** (passagens). Pode ser exportado ou impresso.

### Motivos de saída

Em **Cadastros → Motivos de saída**, crie, renomeie ou desative motivos. Saídas antigas mantêm o texto usado na época.

---

## Financeiro

Visível para quem tem acesso ao financeiro.

### Lançar uma despesa ou receita

**Novo → Despesa** (ou **Receita**): valor, data, categoria, unidade (Casa ou Confeitaria), fornecedor e forma de pagamento. Escolha:

- **Pago / Recebido** — já aconteceu.
- **A pagar / A receber** — conta futura (por exemplo, venda fiada); informe o vencimento. Ela aparece em **A pagar e a receber** na visão geral e pode ser marcada como paga pelo menu “…” da lista.

O fornecedor digitado pela primeira vez é cadastrado automaticamente. **Repetir no mês seguinte** (menu “…”) copia contas mensais como luz e internet.

### Conciliação bancária

1. Baixe o extrato do Sicoob (planilha .xlsx no layout usado em set/2026, ou arquivo .ofx do internet banking).
2. **Conciliação bancária → Importar extrato**. O sistema confere o saldo final com o do banco e não duplica movimentos já importados.
3. Para cada movimento pendente:
   - **Sugestão** — se existir lançamento com o mesmo valor e data próxima, clique nele para vincular.
   - **Criar lançamento** — marque um ou vários movimentos (por exemplo, todos os PIX de uma venda no mesmo dia, usando o filtro por dia) e crie um único lançamento com a soma.
   - **Ignorar** — para o que não é receita nem despesa (transferência entre contas da associação, estorno).
4. **Conciliar automaticamente** vincula de uma vez os movimentos que têm exatamente um lançamento correspondente.

Quando tudo estiver conciliado, o saldo no sistema bate com o saldo do banco.

### Relatórios

Resumo por categoria (como a tabela dinâmica da planilha), por unidade, por forma de pagamento, pendentes e evolução mensal. **Exportar planilha** gera o arquivo no mesmo formato da planilha de controle.

### Folha de pagamento

Cadastre cada colaborador(a) com o salário-base e a unidade. O sistema calcula o custo com encargos pela fórmula da planilha FOPAG (FGTS, 13º e férias). **Gerar folha do mês** cria um lançamento “a pagar” por pessoa, sem duplicar.

---

## Administração (administradoras)

- **Equipe** — crie contas, defina função e módulos (prontuário, financeiro), redefina senhas e desative contas de quem saiu. Os registros feitos pela pessoa continuam preservados.
- **Registro de acessos** — quem entrou, tentativas recusadas, consultas e impressões de prontuários, exportações e mudanças na equipe.
