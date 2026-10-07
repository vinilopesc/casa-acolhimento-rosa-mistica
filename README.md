<div align="center">

# Casa de Acolhimento Rosa Mística

**Sistema de gestão para uma casa de acolhimento de mulheres em situação de vulnerabilidade:<br>prontuário das acolhidas e controle financeiro da Casa e da sua Confeitaria.**

Projeto de extensão universitária desenvolvido para a<br>
*Associação Casa de Acolhimento Nossa Senhora Rosa Mística*

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-5.2-092E20?logo=django&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)
![HTMX](https://img.shields.io/badge/HTMX-2-3366CC)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Testes](https://img.shields.io/badge/testes-308%20passando-2e7d5b)
![Cobertura](https://img.shields.io/badge/cobertura-98%25-2e7d5b)
![WCAG](https://img.shields.io/badge/acessibilidade-WCAG%20AA-9c3d62)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-b8892e)

<img src="docs/imagens/painel-1440.png" alt="Painel da Casa: número de mulheres acolhidas hoje, pendências do mês e relatórios" width="900">

</div>

---

## Sumário

- [Sobre o projeto](#sobre-o-projeto)
- [O problema](#o-problema)
- [A solução](#a-solução)
- [Funcionalidades](#funcionalidades)
- [Telas](#telas)
- [Arquitetura e tecnologias](#arquitetura-e-tecnologias)
- [Segurança e privacidade (LGPD)](#segurança-e-privacidade-lgpd)
- [Como executar](#como-executar)
- [Testes e qualidade](#testes-e-qualidade)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Documentação](#documentação)
- [Impacto social](#impacto-social)
- [Licença](#licença)

---

## Sobre o projeto

A **Associação Casa de Acolhimento Nossa Senhora Rosa Mística** é uma instituição de caridade que acolhe mulheres em situação de vulnerabilidade social. Elas são encaminhadas pela rede de assistência (CREAS, CRAS, Conselho Tutelar e outros) e acompanhadas por assistentes sociais até a saída da Casa. Para se manter, a associação também conta com uma **Confeitaria**, cujas vendas ajudam a pagar as despesas.

Este repositório reúne o sistema construído como **projeto de extensão**. O objetivo foi levar a uma organização do terceiro setor uma ferramenta com a qualidade de um produto profissional: segura, acessível, fácil de usar e feita para a rotina real da equipe.

## O problema

Antes do sistema, o trabalho da Casa dependia de papel e de planilhas soltas:

- **Prontuários em papel.** O histórico de cada acolhida ficava espalhado em fichas e cadernos. Era difícil saber quem estava na Casa, há quanto tempo, quais relatórios mensais faltavam e o que mudou em cada registro.
- **Prestação de contas trabalhosa.** Os indicadores pedidos pela rede de assistência e pelos parceiros (entradas, saídas, motivos de saída, perfil das acolhidas) eram contados à mão.
- **Financeiro em planilhas.** Receitas e despesas da Casa e da Confeitaria eram lançadas numa planilha de controle, e a conferência com o extrato bancário era manual, linha por linha.
- **Dados sensíveis sem controle de acesso.** Informações pessoais de mulheres em situação de vulnerabilidade exigem cuidado redobrado, como pede a LGPD.

## A solução

Um sistema web interno, usado no navegador do computador ou do celular, com dois módulos e controle de acesso por pessoa:

| Módulo | Para quem | O que resolve |
|---|---|---|
| **Prontuário** | Coordenação e assistentes sociais | Histórico completo de cada acolhida, relatórios mensais, projeto de vida e indicadores prontos para a prestação de contas |
| **Financeiro** | Coordenação e tesouraria | Receitas e despesas por unidade (Casa e Confeitaria), conciliação com o extrato bancário, relatórios e folha de pagamento |
| **Equipe e segurança** | Administração | Contas individuais, acesso separado por módulo e registro de todos os acessos aos prontuários |

## Funcionalidades

### Prontuário das acolhidas

- **Cadastro da acolhida** com identificação, documentos, família, escolaridade e saúde. O sistema avisa quando há nomes parecidos, para evitar prontuário duplicado.
- **Acolhimentos (passagens pela Casa):** entrada, saída com motivos e retorno. Uma mesma mulher pode ter várias passagens, e cada uma guarda seu próprio histórico.
- **Fio da trajetória:** linha do tempo visual das passagens pela Casa, com os dias de acolhimento.
- **Histórico inicial:** relato da chegada, demanda e encaminhamento.
- **Projeto de vida:** objetivos com acompanhamento e conclusão.
- **Relatórios mensais** com versões: correções não apagam o que foi escrito antes. O painel mostra quem ainda está sem relatório no mês.
- **Histórico de alterações:** quem mudou o quê, quando, e como era antes. Esse histórico não pode ser editado.
- **Indicadores** por período: entradas, saídas, tempo médio de permanência, motivos de saída, faixa etária, escolaridade e forma de encaminhamento, com exportação para Excel.
- **Impressão** do prontuário em A4, para arquivo físico ou PDF.
- **Busca rápida** por nome, CPF ou número do prontuário (atalho `/`).

### Financeiro da Casa e da Confeitaria

- **Lançamentos** de receitas e despesas por unidade, categoria, fornecedor e conta, com situação "pago" ou "a pagar/a receber" e vencimento.
- **Visão geral do mês:** receitas, despesas, resultado, saldos das contas, despesas por categoria e gráfico dos últimos 12 meses.
- **Conciliação bancária:**
  - importa o extrato do banco (planilha `.xlsx` do Sicoob ou arquivo `.ofx`) e não duplica movimentos ao reimportar;
  - confere o saldo final calculado com o saldo informado pelo banco;
  - sugere o lançamento correspondente a cada movimento (mesmo valor, data próxima) e concilia automaticamente quando só existe uma opção;
  - vincula vários PIX a uma única venda e separa a diferença quando parte foi recebida em dinheiro;
  - cria lançamentos a partir do extrato (tarifas, por exemplo) e ignora transferências entre contas próprias;
  - desfaz uma conciliação, devolvendo o lançamento ao estado anterior.
- **Importação da planilha de controle** que a associação já usava, com simulação antes de gravar e conferência dos totais.
- **Relatórios** por categoria no formato da planilha antiga, com exportação para Excel.
- **Folha de pagamento:** custo mensal de cada colaborador com encargos (FGTS, 13º e férias) e geração dos lançamentos do mês.
- **Trilha de auditoria** de toda criação, edição e exclusão de lançamentos.

### Equipe e acesso

- Contas individuais. Cada pessoa vê apenas os módulos liberados para ela.
- Registro de acessos: logins, consultas a prontuários, impressões e exportações.
- Minha conta: troca de senha. A administração redefine senhas e desativa contas.
- **Ajuda e manual** dentro do próprio sistema.

## Telas

> Todas as capturas usam **dados fictícios** de demonstração.

| | |
|---|---|
| <img src="docs/imagens/login-1440.png" alt="Tela de entrada"><br>**Entrada**: conta individual, com bloqueio após tentativas erradas | <img src="docs/imagens/acolhidas-1440.png" alt="Lista de acolhidas"><br>**Acolhidas**: filtros por situação, busca e exportação |
| <img src="docs/imagens/prontuario-1440.png" alt="Prontuário de uma acolhida"><br>**Prontuário**: fio da trajetória e abas do histórico | <img src="docs/imagens/indicadores-1440.png" alt="Indicadores"><br>**Indicadores**: números para a prestação de contas |
| <img src="docs/imagens/financeiro-1440.png" alt="Visão geral do financeiro"><br>**Financeiro**: resultado do mês, contas e gráfico anual | <img src="docs/imagens/conciliacao-1440.png" alt="Conciliação bancária"><br>**Conciliação**: extrato confrontado com os lançamentos |

O layout se adapta ao celular: tabelas viram cartões e o menu lateral vira gaveta.

## Arquitetura e tecnologias

Um **monólito Django** com páginas renderizadas no servidor, escolhido por ser simples de manter por uma equipe pequena e barato de hospedar. As decisões estão registradas em [ADRs](docs/adr/).

| Camada | Tecnologia | Por quê |
|---|---|---|
| Back-end | **Python 3.11+ e Django 5.2** | Maduro, seguro por padrão, com ORM, autenticação e migrações |
| Banco de dados | **PostgreSQL 17** (SQLite no desenvolvimento) | Confiável, com gatilhos que tornam as tabelas de auditoria imutáveis |
| Interface | **Templates Django, HTMX 2 e CSS próprio** | Interatividade sem framework SPA, sem build de front-end e sem CDN |
| Ícones e fontes | **Lucide** (sprite SVG), Cormorant Garamond e Public Sans | Servidos pela própria aplicação, sem depender de terceiros |
| Planilhas | **openpyxl** | Importação do extrato e da planilha de controle, exportações `.xlsx` |
| Senhas | **Argon2** | Algoritmo de hash recomendado atualmente |
| Produção | **Docker Compose, Gunicorn, WhiteNoise e Caddy** | HTTPS automático, backup diário e implantação em um único servidor |

```mermaid
flowchart LR
    U[Equipe da Casa<br>navegador / celular] -->|HTTPS| C[Caddy]
    C --> G[Gunicorn + Django]
    G --> P[(PostgreSQL)]
    B[Backup diário<br>pg_dump] --> P
    subgraph Django
      core[core<br>layout, login, equipe, segurança]
      pront[prontuario<br>acolhidas, relatórios, indicadores]
      fin[financeiro<br>lançamentos, conciliação, folha]
    end
```

O código segue uma separação simples: **models** (regras de integridade), **services** (operações que alteram dados, sempre com auditoria), **selectors** (consultas e indicadores) e **views** finas.

## Segurança e privacidade (LGPD)

Os dados tratados são sensíveis, por isso a segurança faz parte do projeto desde o início:

- **Login obrigatório** em todas as páginas e limite de tentativas com bloqueio temporário (por usuário e por IP).
- **Senhas** com Argon2 e no mínimo 10 caracteres.
- **Sessão** que expira após 2 horas sem uso e ao fechar o navegador. Páginas autenticadas não ficam no cache.
- **Acesso por módulo:** quem cuida do financeiro não vê prontuários, e vice-versa.
- **Registro de acessos imutável:** cada consulta, impressão e exportação de prontuário fica registrada, inclusive com gatilhos no banco que impedem alterar ou apagar esse registro.
- **Content-Security-Policy** estrita, sem scripts inline nem de terceiros, e nenhum recurso externo carregado.
- **Proteções do Django:** CSRF, XSS, clickjacking e cookies `Secure`/`HttpOnly`/`SameSite`.
- **Importadores robustos:** limite de tamanho, proteção contra *zip bomb* e expressões regulares sem risco de ReDoS.
- **Produção:** HTTPS obrigatório com HSTS, contêiner sem root, painel administrativo desligado, logs sem dados de consulta e backup diário com retenção.
- **Nenhum dado real no repositório:** planilhas, extratos e o arquivo `.env` são ignorados pelo git.

## Como executar

### Com Docker (recomendado)

Requisitos: [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
git clone https://github.com/vinilopesc/casa-acolhimento-rosa-mistica.git
cd casa-acolhimento-rosa-mistica
cp .env.example .env   # preencha SECRET_KEY (veja abaixo)
docker compose up --build
```

Para gerar a `SECRET_KEY`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Em outro terminal, crie a conta administradora:

```bash
docker compose exec web python manage.py createsuperuser
```

Abra **http://localhost:8000**. As migrações rodam sozinhas e já cadastram as unidades (Casa e Confeitaria), as categorias financeiras e os motivos de saída.

### Dados de demonstração

Para conhecer o sistema com prontuários e contas **fictícios**:

```bash
docker compose exec web python manage.py carregar_demonstracao
```

O comando cria 8 acolhidas com acolhimentos, relatórios e projetos de vida, além de três contas de teste com a senha `Demonstracao@2026`:

| Usuário | Acesso |
|---|---|
| `coordenacao` | Administradora: prontuário, financeiro e equipe |
| `assistente` | Só o prontuário |
| `tesouraria` | Só o financeiro |

O comando se recusa a rodar com `DEBUG=false`, para que os dados fictícios nunca cheguem à produção.

### Sem Docker

Requisitos: Python 3.11+. Sem `DB_ENGINE=postgres` no `.env`, o sistema usa SQLite.

```bash
python -m venv .venv
.venv/Scripts/pip install -r src/requirements-dev.txt   # Linux/macOS: .venv/bin/pip
cd src
../.venv/Scripts/python manage.py migrate
../.venv/Scripts/python manage.py createsuperuser
../.venv/Scripts/python manage.py runserver
```

### Importar dados financeiros

Coloque os arquivos na pasta `importar/` (ignorada pelo git) e rode:

```bash
# Planilha de controle: simula e mostra os totais; acrescente --confirmar para gravar
docker compose exec web python manage.py importar_planilha_financeira "importar/CONTROLE FINANCEIRO.xlsx" --unidade Confeitaria

# Extrato bancário: na primeira vez, cria a conta com o saldo do dia anterior ao extrato
docker compose exec web python manage.py importar_extrato importar/extrato.xlsx --conta "Banco · c/c 12.345-6" --criar-conta --saldo-inicial 1500.00 --data-saldo 2026-08-31
```

Os extratos dos meses seguintes podem ser importados pela própria tela, em **Conciliação bancária → Importar extrato**.

### Produção

O passo a passo para colocar o sistema no ar está em [docs/implantacao.md](docs/implantacao.md): servidor, domínio, HTTPS com Caddy, backup diário, restauração e atualização.

## Testes e qualidade

```bash
docker compose exec -e TESTING=true web python manage.py test
```

- **308 testes automatizados** e **98% de cobertura**: regras do prontuário, financeiro, importadores, segurança, permissões e telas. Os testes dos gatilhos de auditoria rodam só no PostgreSQL.
- **Testes de ponta a ponta** com Playwright nos fluxos principais (cadastro, saída, relatório, conciliação).
- **Varredura de todas as páginas**, conferindo que nenhuma responde com erro.
- **Acessibilidade** auditada com axe-core: 0 violações WCAG AA, com contraste, foco visível, navegação por teclado e movimento reduzido.
- **Desempenho:** consultas ao banco por página monitoradas para evitar o problema de N+1.
- **Revisões independentes** de segurança e de código, com cada achado coberto por um teste de regressão.

## Estrutura do repositório

```
.
├── src/
│   ├── config/        settings e URLs
│   ├── core/          layout, design system, login, equipe, segurança, registro de acessos
│   ├── prontuario/    acolhidas, acolhimentos, projeto de vida, relatórios, indicadores
│   └── financeiro/    lançamentos, contas, conciliação, importadores, relatórios, folha
├── deploy/            Caddyfile e script de backup (produção)
├── docs/
│   ├── adr/           decisões de arquitetura
│   ├── imagens/       capturas de tela (dados fictícios)
│   ├── implantacao.md
│   └── manual-da-equipe.md
├── importar/          arquivos reais para importação (ignorados pelo git)
├── CONTEXT.md         linguagem do domínio (glossário)
├── compose.yaml       ambiente local
└── compose.prod.yaml  produção
```

## Documentação

- [Manual da equipe](docs/manual-da-equipe.md): como usar o sistema no dia a dia. Também disponível dentro do sistema, em **Ajuda e manual**.
- [Implantação](docs/implantacao.md): como colocar em produção e manter.
- [Linguagem do domínio](CONTEXT.md): o que significa acolhida, acolhimento, egressa, relatório mensal, conciliação etc.
- [Decisões de arquitetura (ADRs)](docs/adr/): histórico por acolhimento, rastreabilidade, monólito Django, acesso por módulo, interface sem terceiros e registro de acessos.

## Impacto social

- **Menos tempo com papel, mais tempo com as acolhidas.** Relatórios, pendências e indicadores ficam a um clique.
- **Prestação de contas confiável** para a rede de assistência, doadores e parceiros, com números exportáveis.
- **Transparência financeira:** cada real da Confeitaria e das doações é conferido com o extrato do banco.
- **Proteção de quem já está vulnerável:** dados pessoais com acesso restrito e rastreado, conforme a LGPD.
- **Custo baixo:** software livre, sem mensalidades, rodando em um único servidor simples.

## Licença

Distribuído sob a licença [MIT](LICENSE). Pode ser usado e adaptado por outras instituições de acolhimento.

---

<div align="center">
<sub>Desenvolvido com carinho por <a href="https://github.com/vinilopesc">Vinicius</a> como projeto de extensão, a serviço da Casa de Acolhimento Rosa Mística.</sub>
</div>
