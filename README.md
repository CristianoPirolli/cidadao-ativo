# Cidadão Ativo

**Plataforma de participação cidadã para registrar e acompanhar problemas urbanos com geolocalização.**

Cidadãos abrem chamados (iluminação, vias, água e esgoto, limpeza…) com foto e localização GPS; o órgão público do município recebe, atualiza o status e responde; a comunidade prioriza os chamados com votos de urgência e participa da ouvidoria municipal.

Projeto desenvolvido no PRATIC IV — UNOESC. Os materiais acadêmicos estão em [`docs/pratic-iv`](docs/pratic-iv).

---

## Sumário

- [Funcionalidades](#funcionalidades)
- [Stack](#stack)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Executando com Docker](#executando-com-docker)
- [Primeiros passos](#primeiros-passos)
- [Desenvolvimento local](#desenvolvimento-local)
- [Testes e qualidade](#testes-e-qualidade)
- [Variáveis de ambiente](#variáveis-de-ambiente)
- [API](#api)
- [Modelo de dados](#modelo-de-dados)
- [Perfis de usuário](#perfis-de-usuário)
- [App no celular (PWA)](#app-no-celular-pwa)
- [Privacidade (LGPD) e acessibilidade](#privacidade-lgpd-e-acessibilidade)
- [Colocando em produção](#colocando-em-produção)
- [Segurança](#segurança)

---

## Funcionalidades

**Cidadão**
- Cadastro com CPF e comprovante de residência (aprovado pelo órgão do seu município)
- Abertura de chamados com foto, categoria e localização (GPS ou clique no mapa)
- Opção de abrir o chamado anonimamente (só o dono da plataforma consulta o autor, pelo `/django-admin/`)
- Detecção automática do município pela coordenada (geocodificação reversa + IBGE)
- Voto de urgência em chamados próximos (até 200 m, configurável)
- Aviso por e-mail quando o órgão muda o status ou comenta o chamado (e motivo, em caso de cadastro recusado)
- Fotos reduzidas no próprio celular antes do envio (menos dados móveis)
- Ouvidoria municipal
- Recuperação de senha por e-mail ("Esqueci minha senha", informando CPF ou e-mail)

**Órgão público (prefeitura)**
- Painel com mapa, mapa de calor e regiões com mais ocorrências
- Atualização de status, comentários e histórico completo do chamado
- Métricas de tempo de resolução
- Aprovação ou rejeição de cadastros de cidadãos do município

**Administrador / dono da plataforma (SaaS)**
- Aprovação de órgãos, gestão de usuários e de administradores
- Moderação da ouvidoria
- Estatísticas gerais da plataforma

## Stack

| Camada | Tecnologia |
|---|---|
| Backend | Python 3.12, Django 5.2 |
| Banco de dados | PostgreSQL 16 (driver psycopg 3) |
| Frontend | Templates Django, Bootstrap 5, Leaflet; mobile-first, acessível (WCAG 2.2 AA) e instalável (PWA) |
| Servidor | Gunicorn + Nginx, WhiteNoise para estáticos |
| Infra | Docker / Docker Compose, Redis (cache compartilhado) |
| Qualidade | pytest + pytest-django, Ruff, GitHub Actions |

## Estrutura do projeto

```
cidadao-ativo/
├── backend/                     # Aplicação Django
│   ├── config/                  # Projeto Django
│   │   ├── settings/
│   │   │   ├── base.py          # Configurações comuns
│   │   │   ├── development.py   # Desenvolvimento local
│   │   │   ├── production.py    # Produção (Docker)
│   │   │   └── test.py          # Suíte de testes
│   │   ├── urls.py
│   │   ├── wsgi.py
│   │   └── asgi.py
│   ├── apps/
│   │   ├── core/                # Páginas públicas, healthcheck, validações (CPF, CNPJ, arquivos), e-mail
│   │   ├── accounts/            # Usuário customizado, login, cadastro, aprovações
│   │   ├── reports/             # Chamados, histórico, votos de urgência, API
│   │   ├── ouvidoria/           # Mural de mensagens por município
│   │   ├── dashboards/          # Painéis por perfil
│   │   └── locations/           # Municípios (IBGE) e geocodificação
│   ├── requirements/
│   │   ├── base.txt             # Produção
│   │   └── dev.txt              # Testes e lint
│   ├── conftest.py
│   ├── pyproject.toml           # pytest, Ruff, coverage
│   └── manage.py
├── frontend/
│   ├── templates/               # Templates organizados por app
│   └── static/                  # CSS, JavaScript, ícones do app e bibliotecas (vendor/)
├── docker/
│   ├── backend/                 # Dockerfile e entrypoint
│   └── nginx/                   # Configuração do proxy reverso
├── docs/
│   ├── modelo-er.mmd            # Diagrama entidade-relacionamento (Mermaid)
│   └── pratic-iv/               # Relatório, diagnóstico e apresentação
├── docker-compose.yml           # Stack completa (db + redis + backend + nginx)
├── docker-compose.dev.yml       # Sobrescrita para desenvolvimento
└── .env.example
```

Cada app segue a mesma organização: `models.py`, `views.py`, `urls.py`, `admin.py`, `services/` (regras de negócio, sem dependência de request) e `tests/`.

## Executando com Docker

Pré-requisito: Docker com o plugin Compose.

```bash
cp .env.example .env
# edite .env: defina DJANGO_SECRET_KEY e POSTGRES_PASSWORD

docker compose up -d --build
```

Acesse **http://localhost:8000**. O Compose sobe quatro containers (PostgreSQL, Redis, Django/Gunicorn e Nginx); as migrações e o `collectstatic` rodam automaticamente na subida do backend.

Criar o primeiro administrador:

```bash
docker compose exec backend python manage.py createsuperuser
```

Para gerar uma `DJANGO_SECRET_KEY`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Comandos úteis:

```bash
docker compose logs -f backend         # logs da aplicação
docker compose exec db psql -U cidadao_ativo cidadao_ativo
docker compose down                    # para os containers (mantém os dados)
docker compose down -v                 # para e apaga os volumes (banco e uploads)
```

**Modo desenvolvimento no Docker** (código montado como volume, recarga automática, Postgres exposto na porta 5432):

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
# runserver em http://localhost:8001
```

## Primeiros passos

Depois de subir a aplicação, siga esta ordem. O cidadão só consegue se cadastrar em municípios que já têm um órgão aprovado.

1. **Defina o dono da plataforma** no `.env` (`PLATFORM_OWNER_EMAIL`) e crie o primeiro administrador com esse mesmo e-mail:

   ```bash
   docker compose exec backend python manage.py createsuperuser
   ```

   Ao entrar, ele vê o painel administrativo e o painel do dono (gestão de órgãos e de outros administradores).
2. **Cadastre o órgão público** do município em `/register` (opção "Órgão público", com CNPJ e e-mail institucional).
3. **Aprove o órgão** pelo painel do dono (aba "Órgãos pendentes") ou pelo painel administrativo.
4. **Cidadãos se cadastram** em `/register` com CPF e comprovante de residência; o órgão do município aprova cada cadastro no painel dele.

Na primeira busca de municípios, a aplicação baixa a lista do IBGE (é preciso acesso à internet) e a guarda em cache em `/vol/data` (ou `backend/var/` fora do Docker).

## Desenvolvimento local

Pré-requisitos: Python 3.12+ e PostgreSQL 16 (local ou via Docker).

```bash
# 1. Banco de dados (se não tiver Postgres instalado)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db   # expõe a porta 5432

# 2. Ambiente Python
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements/dev.txt

# 3. Configuração
cp ../.env.example ../.env         # ajuste POSTGRES_* se necessário

# 4. Banco e servidor
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Por padrão o `manage.py` usa `config.settings.development` (DEBUG ligado, e-mails no console, uploads servidos pelo Django).

O Redis é opcional em desenvolvimento: sem `REDIS_URL`, o cache fica em arquivos em `backend/var/cache`. Para usar o Redis local, rode `redis-server` e defina `REDIS_URL=redis://localhost:6379/0` no `.env`.

Para testar o app instalável e o GPS no celular durante o desenvolvimento, é preciso HTTPS (exceto em `localhost`); uma opção é expor o servidor local com um túnel HTTPS.

## Testes e qualidade

Os testes rodam contra PostgreSQL, que precisa estar rodando com as credenciais do `.env` (o pytest-django cria o banco `test_cidadao_ativo` automaticamente). Os testes usam cache em memória e não precisam de Redis nem de acesso à internet.

```bash
cd backend
pytest                    # suíte completa
pytest --cov              # com cobertura
ruff check .              # lint
python manage.py makemigrations --check --dry-run
```

O workflow em `.github/workflows/ci.yml` executa lint, verificação de migrações, testes e o build da imagem Docker a cada push e pull request.

## Variáveis de ambiente

Todas ficam no arquivo `.env` na raiz do projeto (modelo em [`.env.example`](.env.example)).

**Django e segurança**

| Variável | Padrão | Descrição |
|---|---|---|
| `DJANGO_SECRET_KEY` | — | Chave secreta. **Obrigatória em produção** |
| `DJANGO_DEBUG` | `false` | `true` apenas em desenvolvimento |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Domínios aceitos, separados por vírgula (ex.: `cidadaoativo.com.br`) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `http://localhost:8000,…` | Origens com esquema (ex.: `https://cidadaoativo.com.br`) |
| `DJANGO_SECURE_SSL_REDIRECT` | `false` | Redireciona HTTP para HTTPS (ative atrás de HTTPS) |
| `DJANGO_SECURE_COOKIES` | `false` | Cookies de sessão e CSRF só por HTTPS |
| `DJANGO_SECURE_HSTS_SECONDS` | `0` | Ativa HSTS (ex.: `31536000`) quando o HTTPS estiver estável |
| `DJANGO_LOG_LEVEL` | `INFO` | Nível dos logs |

**Banco de dados e cache**

| Variável | Padrão | Descrição |
|---|---|---|
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `cidadao_ativo` | Banco e credenciais (as mesmas variáveis criam o container do banco). **Troque a senha** |
| `POSTGRES_HOST`, `POSTGRES_PORT` | `localhost`, `5432` | Endereço do banco (no Docker já é `db`) |
| `POSTGRES_CONN_MAX_AGE` | `60` | Segundos que uma conexão com o banco é reaproveitada |
| `REDIS_URL` | — | Cache compartilhado (limite de tentativas, geocodificação). Já definido no Docker Compose; sem ele, usa cache em arquivo |

**E-mail**

| Variável | Padrão | Descrição |
|---|---|---|
| `EMAIL_HOST`, `EMAIL_PORT` | `smtp.gmail.com`, `587` | Servidor SMTP |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | — | Credenciais SMTP. **Sem `EMAIL_HOST_USER`, nenhum e-mail é enviado** (aparecem só no log) |
| `EMAIL_USE_TLS`, `EMAIL_USE_SSL` | `true`, `false` | Criptografia da conexão SMTP |
| `DEFAULT_FROM_EMAIL` | `noreply@cidadaoativo.com` | Remetente dos e-mails |

Os e-mails enviados são: cadastro aprovado, cadastro recusado (com o motivo), atualização de chamado e recuperação de senha.

**Regras de negócio, privacidade e interface**

| Variável | Padrão | Descrição |
|---|---|---|
| `PLATFORM_OWNER_EMAIL` | — | E-mail do dono da plataforma (acesso ao painel do dono) |
| `URGENCY_VOTE_MAX_DISTANCE_METERS` | `200` | Distância máxima do local para votar urgência |
| `REPORT_LIMIT_PER_HOUR` | `5` | Chamados que um cidadão pode abrir por hora (`0` desliga) |
| `PRIVACY_CONTROLLER_NAME` | `Cidadão Ativo` | Controlador dos dados, exibido em `/privacidade` |
| `PRIVACY_CONTACT_EMAIL` | `DEFAULT_FROM_EMAIL` | Contato para pedidos dos titulares (LGPD) |
| `RESIDENCE_PROOF_RETENTION_DAYS` | `90` | Dias que o comprovante é guardado após a decisão do cadastro |
| `VLIBRAS_ENABLED` | `true` | Exibe o tradutor de Libras (VLibras) |
| `MAP_TILE_URL`, `MAP_TILE_ATTRIBUTION`, `MAP_TILE_MAX_ZOOM` | Esri World Street Map | Provedor do mapa base (ex.: MapTiler, com chave) |
| `APP_PORT` | `8000` | Porta pública do Nginx no Docker |

**Avançadas** (já definidas pelo Dockerfile; normalmente não precisam ser alteradas): `DJANGO_STATIC_ROOT`, `DJANGO_MEDIA_ROOT`, `DJANGO_DATA_DIR` (pastas de estáticos, uploads e dados), `DJANGO_SERVE_MEDIA` (o Django serve `/uploads/`, útil sem Nginx), `EMAIL_BACKEND`, `DJANGO_MIGRATE` e `DJANGO_COLLECTSTATIC` (rodar migrações e `collectstatic` na subida do container).

## API

Todas as rotas retornam JSON no formato `{"success": bool, "data": ..., "error": ...}`. Rotas que alteram dados exigem sessão autenticada e o token CSRF no cabeçalho `X-CSRFToken` (disponível na meta tag `csrf-token` das páginas).

| Método | Rota | Acesso | Descrição |
|---|---|---|---|
| GET | `/api/reports` | autenticado | Lista paginada (`page`, `per_page`, `status`, `category`), ordenada por votos de urgência, restrita aos chamados que o usuário pode ver |
| POST | `/api/reports/create` | autenticado | Cria chamado (multipart: `title`, `description`, `category`, `lat`, `lng`, `image`, `anonymous`); o município é definido pelas coordenadas |
| GET | `/api/reports/<id>` | autenticado | Detalhe do chamado |
| POST | `/api/reports/<id>/update` | órgão / admin | Altera status (`{"status": "...", "comment": "..."}`) |
| POST | `/api/reports/<id>/comment` | órgão | Adiciona comentário |
| POST | `/api/reports/<id>/vote` | cidadão | Voto de urgência (`{"lat": ..., "lng": ...}`) |
| GET | `/api/reports/<id>/history` | autenticado | Histórico do chamado |
| POST/DELETE | `/api/reports/<id>/delete` | admin | Remove chamado |
| GET | `/api/stats` | público | Totais por status e categoria |
| GET | `/api/municipios?q=&uf=` | público | Busca de municípios (IBGE) |
| GET | `/api/municipios/com-orgaos` | público | Municípios com órgão cadastrado |
| POST | `/api/geocode` | público (CSRF) | Município a partir de `lat`/`lng` |
| GET | `/health` | público | Healthcheck da aplicação e do banco |

Status de chamado: `aberto`, `visualizado`, `em_andamento` (alias `em_execucao`), `resolvido`, `rejeitado`.
Categorias: `iluminacao`, `via_publica`, `agua_esgoto`, `limpeza`, `outros`.

## Modelo de dados

Diagrama entidade-relacionamento das tabelas do banco (PostgreSQL), gerado a partir dos models de `accounts`, `reports` e `ouvidoria`. O arquivo-fonte fica em [`docs/modelo-er.mmd`](docs/modelo-er.mmd); ao alterar um model, atualize os dois.

```mermaid
erDiagram
    USER {
        bigint id PK
        varchar name
        varchar email UK
        varchar password
        varchar user_type
        varchar cpf UK
        varchar cnpj UK
        varchar telefone
        varchar orgao_nome
        varchar residence_proof_path
        varchar residence_proof_type
        int municipio_ibge_id
        varchar municipio_nome
        varchar municipio_uf
        int municipio_origem_id
        varchar municipio_origem_nome
        varchar municipio_origem_uf
        boolean is_active
        boolean is_admin
        boolean is_approved
        bigint approved_by_id FK
        timestamptz approved_at
        timestamptz privacy_accepted_at
        timestamptz created_at
        timestamptz last_login
    }
    APPROVAL_REQUEST {
        bigint id PK
        bigint user_id FK
        bigint agency_id FK
        varchar status
        text rejection_reason
        timestamptz requested_at
        timestamptz resolved_at
    }
    REPORT {
        bigint id PK
        varchar title
        text description
        varchar category
        float lat
        float lng
        varchar image_path
        varchar status
        timestamptz created_at
        timestamptz updated_at
        timestamptz viewed_at
        timestamptz completed_at
        int municipio_ibge_id
        varchar municipio_nome
        varchar municipio_uf
        bigint user_id FK
        bigint assigned_to FK
    }
    REPORT_HISTORY {
        bigint id PK
        bigint report_id FK
        bigint user_id FK
        varchar action
        varchar old_status
        varchar new_status
        text comment
        timestamptz created_at
    }
    REPORT_URGENCY_VOTE {
        bigint id PK
        bigint report_id FK "UK com user_id"
        bigint user_id FK "UK com report_id"
        timestamptz created_at
    }
    OUVIDORIA_MESSAGE {
        bigint id PK
        bigint user_id FK
        int municipio_ibge_id
        varchar municipio_nome
        varchar municipio_uf
        text content
        timestamptz created_at
        boolean is_active
        bigint moderated_by FK
        timestamptz moderated_at
    }

    USER |o--o{ USER : "aprova"
    USER ||--o{ APPROVAL_REQUEST : "solicita"
    USER |o--o{ APPROVAL_REQUEST : "decide (órgão)"
    USER |o--o{ REPORT : "abre"
    USER |o--o{ REPORT : "é responsável"
    REPORT ||--o{ REPORT_HISTORY : "tem"
    USER ||--o{ REPORT_HISTORY : "registra"
    REPORT ||--o{ REPORT_URGENCY_VOTE : "recebe"
    USER ||--o{ REPORT_URGENCY_VOTE : "vota"
    USER ||--o{ OUVIDORIA_MESSAGE : "escreve"
    USER |o--o{ OUVIDORIA_MESSAGE : "modera"
```

Um único modelo `User` representa cidadãos, órgãos e administradores (campo `user_type`). Os dados de município (`municipio_ibge_id`, `municipio_nome`, `municipio_uf`) vêm da API do IBGE e ficam gravados em cada tabela, sem tabela própria.

## Perfis de usuário

| Perfil | Como é criado | Quem aprova |
|---|---|---|
| Cidadão | Cadastro público com CPF e comprovante | Órgão do município |
| Órgão | Cadastro público com CNPJ | Administrador |
| Administrador | `createsuperuser` ou promoção pelo dono | — |
| Dono da plataforma | Usuário cujo e-mail é `PLATFORM_OWNER_EMAIL` | — |

O Django Admin fica em `/django-admin/`.

## App no celular (PWA)

O frontend é pensado primeiro para o celular: navegação inferior para usuários logados, tabelas que viram cartões em telas pequenas, botões de no mínimo 44px e campos com teclado adequado (numérico para CPF/CNPJ, e-mail etc.).

O Cidadão Ativo também pode ser instalado na tela inicial do celular ("Adicionar à tela inicial"):

- `/manifest.webmanifest`: nome, cores e ícones do app (`frontend/static/icons/`)
- `/sw.js`: service worker que guarda os arquivos estáticos no aparelho, para abrir rápido e mostrar a página `/offline` sem conexão. Páginas com dados do usuário **nunca** são armazenadas no aparelho.
- Sem internet, o formulário de novo chamado guarda um rascunho no aparelho e avisa o cidadão; o envio é feito quando a conexão voltar.

Bootstrap, Bootstrap Icons e Leaflet ficam em `frontend/static/vendor/` (sem CDN), para funcionarem com o app instalado e sem depender de terceiros.

> A instalação do app e o GPS do navegador só funcionam em **HTTPS** (ou em `localhost`). Em produção, coloque a aplicação atrás de um certificado TLS e ative `DJANGO_SECURE_SSL_REDIRECT` e `DJANGO_SECURE_COOKIES`.

## Privacidade (LGPD) e acessibilidade

- Política de privacidade em `/privacidade`, com controlador, contato e prazo de guarda vindos de `PRIVACY_CONTROLLER_NAME`, `PRIVACY_CONTACT_EMAIL` e `RESIDENCE_PROOF_RETENTION_DAYS`. **O texto é um modelo: revise com o jurídico antes de publicar.**
- O cadastro exige o aceite da política, e a data do aceite fica registrada (`User.privacy_accepted_at`). Quem já tinha conta é levado a uma tela de aceite no próximo acesso.
- Comprovantes de residência são apagados depois do prazo de guarda pelo comando abaixo. Agende a execução diária (cron do servidor, por exemplo):

```bash
docker compose exec backend python manage.py purge_residence_proofs           # use --dry-run para só listar
```

- Fotos de chamados enviadas antes da limpeza automática ainda podem ter a localização de quem as tirou. Rode uma vez, depois de fazer uma cópia (os arquivos são substituídos; apague a cópia depois de conferir):

```bash
docker compose cp backend:/vol/media ./copia-fotos
docker compose exec backend python manage.py strip_photo_metadata --dry-run  # só lista
docker compose exec backend python manage.py strip_photo_metadata
```

- Tradutor de Libras [VLibras](https://www.gov.br/governodigital/pt-br/vlibras), do governo federal, em todas as páginas. Desligue com `VLIBRAS_ENABLED=false`.

## Colocando em produção

1. **Servidor com Docker** e um domínio apontando para ele.
2. **`.env` de produção**: `DJANGO_SECRET_KEY` nova, `POSTGRES_PASSWORD` forte, `DJANGO_ALLOWED_HOSTS` e `DJANGO_CSRF_TRUSTED_ORIGINS` com o domínio (`https://…`), `PLATFORM_OWNER_EMAIL`, SMTP e os dados de privacidade.
3. **HTTPS** (obrigatório para instalar o app e usar o GPS). Com o Caddy, já incluído como opção, defina `DOMINIO=cidadao.seudominio.com.br` no `.env`, aponte o domínio para o servidor, libere as portas 80 e 443 e suba assim:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
   ```

   O Caddy emite e renova o certificado, e o redirecionamento e os cookies seguros são ativados sozinhos. Use os dois `-f` também ao atualizar (requer Docker Compose 2.24.4 ou mais novo). Para testar no próprio computador, use `DOMINIO=localhost` (o navegador vai avisar que o certificado é local).

   Se preferir outro proxy (Traefik, Nginx com Certbot, balanceador do provedor), ele precisa repassar os cabeçalhos `X-Forwarded-Proto` e `X-Forwarded-For` (sem o segundo, o limite de tentativas de login passa a valer para todos juntos). Depois ative `DJANGO_SECURE_SSL_REDIRECT=true` e `DJANGO_SECURE_COOKIES=true`.
4. **Subir**: `docker compose up -d --build` (aplica migrações automaticamente) e criar o administrador (veja [Primeiros passos](#primeiros-passos)).
5. **Agendar tarefas** no cron do servidor:

   ```cron
   # Apaga comprovantes de residência vencidos (LGPD), todo dia às 3h
   0 3 * * * cd /caminho/cidadao-ativo && docker compose exec -T backend python manage.py purge_residence_proofs
   # Backup diário do banco
   30 3 * * * cd /caminho/cidadao-ativo && docker compose exec -T db pg_dump -U cidadao_ativo cidadao_ativo | gzip > /backups/cidadao-$(date +\%F).sql.gz
   ```

6. **Conferir**: `curl https://seu-dominio/health` deve responder `{"status": "ok", "database": "ok"}`. Teste num celular o cadastro, um chamado com foto e a instalação do app.

Para atualizar a versão: `git pull && docker compose up -d --build` (com o Caddy, inclua os dois `-f`).

## Segurança

- Senhas com hash do Django (PBKDF2) e validadores de senha
- Proteção CSRF em todos os formulários e chamadas da API
- Ações que alteram dados aceitam apenas `POST`
- Limite de tentativas de login e cadastro por IP (django-ratelimit)
- Proteção contra *open redirect* no parâmetro `next` do login
- Comprovantes de residência nunca são servidos publicamente (bloqueados no Nginx; acesso somente pela view autenticada, restrita ao órgão do município)
- Validação de imagens/documentos (extensão, MIME, tamanho e conteúdo via Pillow) e nomes de arquivo gerados com UUID
- Container executando com usuário sem privilégios; `SECRET_KEY` obrigatória em produção
