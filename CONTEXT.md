# Gestão da Casa de Acolhimento

Este contexto define a linguagem do sistema da Casa de Acolhimento Rosa Mística e organiza o acompanhamento das mulheres atendidas ao longo de suas passagens pela instituição.

## Pessoas e acolhimentos

**Acolhida**:
Mulher atendida pela instituição. A mesma acolhida pode ter vários acolhimentos ao longo do tempo.
_Evitar_: tratar cada retorno como uma nova pessoa.

**Acolhimento**:
Uma passagem da acolhida pela casa, iniciada na entrada e encerrada na saída. No MVP, a entrada exige somente a data e o histórico inicial da assistente social. Quando a acolhida retorna, o acolhimento anterior já está encerrado e um novo acolhimento é criado, preservando o histórico dos anteriores.
_Evitar_: passagem, internação.

**Saída**:
Encerramento de um acolhimento, sempre associado à data e a pelo menos um motivo, com observações opcionais.
_Evitar_: alta.

## Prontuário e acompanhamento

**Prontuário**:
Conjunto organizado de informações e registros relacionados a uma acolhida e aos seus acolhimentos, incluindo histórico inicial, projeto de vida, relatórios mensais e histórico de alterações.

**Identificação da acolhida**:
Localização do prontuário pelo nome informado pela equipe. O nome é o dado usado para encontrar a acolhida no retorno; o identificador próprio do cadastro também aparece na busca para diferenciar registros.

**Histórico inicial**:
Registro produzido pela assistente social para documentar a situação da acolhida. Ele pertence ao prontuário da acolhida, combina campos estruturados e observações, e é atualizado quando ela retorna, sem criar outro registro de histórico inicial.

**Projeto de vida**:
Plano estruturado e completo, elaborado pela instituição para orientar o acompanhamento e a reconstrução da vida da acolhida. Existe um projeto de vida por acolhida e ele pode ser atualizado ao longo da trajetória. O plano pode ficar em rascunho e é marcado manualmente como completo por qualquer administrador. Ele contém vários objetivos; no MVP, cada objetivo é uma descrição com um checkbox de concluído e, depois de concluído, não é reaberto: uma nova necessidade gera outro objetivo. Mesmo completo, o projeto pode receber novos objetivos.

**Relatório mensal**:
Resumo periódico da situação e do acompanhamento de cada acolhida no respectivo mês, combinando campos estruturados e resumo textual. Os relatórios são preservados, podem ser corrigidos com histórico de versões e podem ser consultados para uma acolhida específica ou de forma geral, usando filtros por período e acolhida.

**Indicador**:
Medida consolidada, calculada automaticamente a partir dos registros do sistema, usada pela instituição para acompanhar o perfil das acolhidas, as entradas, as saídas e outras condições relevantes, como a ausência de documentos. Pode ser individual, filtrada por uma acolhida, ou geral, consolidada para várias acolhidas.

**Motivo de saída**:
Uma ou mais opções cadastradas, editadas ou desativadas pelos usuários e selecionadas no registro de saída para classificar as circunstâncias que encerraram um acolhimento, sem prioridade entre elas. Motivos já utilizados permanecem válidos no histórico.

**Histórico de alterações**:
Registro de cada alteração feita no prontuário, identificando quando ocorreu, qual usuário a realizou e quais eram os valores anterior e novo.

**Registro de acessos**:
Registro imutável de quem entrou no sistema, quem consultou, imprimiu ou exportou dados de prontuário e quem alterou contas da equipe. Complementa o histórico de alterações, que registra o que mudou.

**Pendência do mês**:
O que falta registrar para as acolhidas com acolhimento aberto: relatório mensal do mês corrente, documentação parcial ou ausente e projeto de vida sem objetivos.

## Equipe e acesso

**Função da equipe**:
Papel exercido pelo usuário na instituição, como assistente social ou gestora, usado para identificar a autoria dos registros. A função não altera as permissões.

**Acesso por módulo**:
Liberação de cada conta para o prontuário (liberado por padrão) e para o financeiro (liberado explicitamente). Independe da função da equipe.

**Administrador**:
Usuário da gestão autorizado a administrar os usuários do sistema, acessar todos os módulos, consultar o registro de acessos, marcar projeto de vida como completo e desfazer uma saída registrada por engano. No início, haverá três administradores.

## Financeiro

**Unidade**:
Centro de resultado com controle financeiro próprio: a Casa de Acolhimento e a Confeitaria. Relatórios podem ser lidos por unidade ou consolidados.

**Lançamento**:
Registro de uma receita ou despesa de uma unidade, com data, valor, categoria, forma de pagamento e, quando houver, fornecedor ou contato e conta. Fica **pago/recebido** ou **pendente** (a pagar ou a receber, com vencimento). Corresponde a uma linha da planilha de controle financeiro.
_Evitar_: transação, movimento (reservado ao extrato).

**Categoria**:
Classificação do lançamento como receita ou despesa — o "tipo de pagamento" da planilha (Matéria-prima, Vendas na igreja, Energia elétrica...).

**Conta**:
Onde o dinheiro está: conta bancária, caixa em dinheiro ou cartão de crédito. Tem saldo inicial ancorado em uma data.

**Movimento bancário**:
Linha do extrato importado do banco (crédito ou débito). Não é um lançamento: precisa ser conciliado.

**Conciliação**:
Conferência entre o extrato e os lançamentos. Cada movimento fica **conciliado** (vinculado a um lançamento existente ou a um criado a partir dele), **ignorado** (não é receita nem despesa, como transferência entre contas próprias) ou **pendente**.

**Parte separada**:
Lançamento criado na conciliação com a diferença entre um lançamento e os movimentos do extrato vinculados a ele — por exemplo, a parte de uma venda recebida em dinheiro quando o restante entrou por PIX. Fica sem conta bancária e ligado ao lançamento original; se mais movimentos da mesma venda chegarem depois, o valor volta ao original.

**Folha**:
Custo mensal de cada colaborador com encargos, calculado pela fórmula da planilha FOPAG, que gera um lançamento a pagar por colaborador e mês.
