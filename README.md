# Analista de Leilões de Imóveis e Veículos

> **Plataforma SaaS multi-tenant para análise auditável e verificável de editais e matrículas de leilões no Brasil.**  
> Extrai riscos jurídicos e financeiros com **dupla leitura independente por IA (Google Gemini + OpenAI)**, valida cada citação **por código no PDF original**, consulta processos judiciais no **DataJud (CNJ)**, calcula custo total e retorno de forma **100% determinística** e expõe explicitamente o que falta no painel **"O que não sabemos"**.

> **Aviso Legal:** Esta ferramenta gera análise automatizada de apoio à decisão. Não constitui parecer jurídico, não substitui revisão por advogado e não representa promessa ou garantia de retorno financeiro.

---

## O que é este projeto e qual problema ele resolve?

Comprar imóveis em leilão (como os da Caixa Econômica Federal, bancos privados ou leilões judiciais) exige cruzar dezenas de páginas de **editais**, **matrículas cartorárias** (muitas vezes escaneadas como imagem) e **processos judiciais**. Um único detalhe perdido — imóvel ocupado, dívida de condomínio transferida ao arrematante, usufruto vitalício ou um site falso de leilão — pode transformar um aparente desconto em prejuízo severo.

O maior risco de usar IA generativa comum nessa análise é a **alucinação**: um modelo inventar que o imóvel está "desocupado" ou errar uma soma financeira. Este projeto foi desenhado em torno de uma regra central: **nenhuma afirmação crítica é exibida como fato confirmado sem prova literal conferida por código no documento original.**

---

## Os 6 Pilares de Verificabilidade

| Pilar | Como funciona na prática |
| :--- | :--- |
| **1. Citação literal com localização** | Todo risco extraído (ocupação, dívidas, ônus, modalidade, pagamento, FGTS, prazos) exige `trecho literal + página + cláusula/averbação`. Se não constar no documento, vira `nao_encontrado` — nunca um palpite. |
| **2. Verificador determinístico por código** | Antes de exibir qualquer achado, `citation_verifier.py` confere se o trecho existe de fato no texto extraído da página indicada (tratando quebras de linha hifenizadas de PDF e OCR controlado via `rapidfuzz`). Se falhar, o campo é bloqueado como `UNVERIFIED`. |
| **3. Dupla leitura independente (Gemini + OpenAI)** | O mesmo documento é lido em paralelo por dois provedores distintos (`gemini-2.5-flash` e `gpt-4.1-mini`). Qualquer divergência vira alerta explícito `CONFLICT_NEEDS_REVIEW` exibindo ambas as leituras lado a lado para revisão humana. |
| **4. Cálculo 100% por código (`Decimal`)** | Zero matemática feita por IA. `financial_engine.py` soma lance, comissão do leiloeiro, ITBI, registro/escritura, condomínio, IPTU, desocupação, reforma e tempo parado em **dois cenários** (*Desocupação Rápida* e *Demorada*) + simulador interativo contra uma **faixa de valor de mercado** (`mín / base / máx`) com fonte explícita. |
| **5. Painel "O que não sabemos"** | Em vez de esconder lacunas, o relatório destaca no topo o que está ausente: matrícula não enviada, páginas escaneadas ilegíveis, campos não encontrados, divergências entre IAs, processos potencialmente sigilosos e ausência de comparáveis de mercado. |
| **6. Anti-fraude, LGPD e Aviso Legal** | Checagem de domínio oficial/suspeito (typosquatting de bancos/órgãos), workspaces isolados multi-tenant, storage privado, retenção configurável (7–365 dias), exclusão definitiva de PDFs com `AuditLog` e anonimização de CPF/e-mail/telefone em links compartilháveis. |

---

## Arquitetura do Sistema

```mermaid
flowchart TD
    User["Investidor / Advogado"] --> Web["Frontend SaaS — Next.js 15 (TypeScript + Tailwind)"]
    Web --> API["Backend REST — FastAPI (Python 3.12)"]

    subgraph Data["Dados, Fila e Storage Privado (LGPD)"]
        PG["PostgreSQL 16 (Multi-Tenant + JSONB + Alembic)"]
        Redis["Redis 7 (Worker ARQ + Cache)"]
        Storage["Storage Privado (MinIO local / S3 ou R2)"]
    end

    API --> PG
    API --> Redis
    API --> Storage

    subgraph Pipeline["Pipeline Verificável de Análise"]
        Parser["Parser PDF (PyMuPDF) + Fallback OCR (Gemini Vision)"]
        Gemini["Google Gemini API (Leitura A)"]
        OpenAI["OpenAI API (Leitura B)"]
        Verifier["Verificador de Citações + Reconciliador"]
        DataJud["API Pública DataJud (CNJ)"]
        Fin["Motor Financeiro Determinístico (Decimal)"]
        Risk["Nota de Risco Explicável (Regras)"]
    end

    API --> Pipeline
    Redis --> Pipeline
    Collector["Coletor Oficial Caixa (CSV por UF)"] --> PG
```

---

## Funcionalidades Implementadas (MVP Completo)

- **SaaS Multi-Tenant & RBAC (`/login`, `/settings`):** cadastro/login JWT + `bcrypt`, workspaces isolados por `organization_id`, papéis (`owner`, `analyst`, `viewer`), controle de cotas mensais e telemetria de tokens/custo USD por plano (`UsageLedger`), configuração de retenção LGPD e gestão de membros.
- **Catálogo Oficial da Caixa (`/caixa`):** sincronização do CSV oficial por UF (padrão `SP`) com download direto ou upload de CSV, filtros por cidade, desconto mínimo, valor máximo e modalidade, registro obrigatório de `collected_at` e desativação de imóveis removidos da lista.
- **Gestão de Lotes & PDFs (`/dashboard`, `/lots/[id]`):** upload privado de editais e matrículas (de qualquer leilão ou lotes importados da Caixa), hash SHA-256, OCR automático via Gemini Vision para páginas escaneadas, histórico de análises, comparação lado a lado de 2 a 4 lotes e exclusão definitiva de documentos (LGPD).
- **Relatório Auditável (`/analysis/[id]`, `/shared/[token]`):**
  - Execução assíncrona com polling automático (worker ARQ/Redis com fallback `BackgroundTasks`).
  - Nota de risco determinística (`0–100`) com composição transparente ponto a ponto.
  - Card de autenticidade do domínio/leiloeiro (anti-fraude).
  - Painel **"O que não sabemos"** em destaque.
  - **Split View Auditável:** clique no risco abre o texto destacado **ou** o **PDF original renderizado** saltando direto para `#page=N`.
  - Consulta de processos judiciais via **DataJud (CNJ)** com mapeamento automático de TJs, TRFs e TRTs.
  - **Simulador Financeiro Interativo** com parâmetros editáveis por município/edital.
  - **Exportação PDF/Impressão** limpa e **link compartilhável expirável** com anonimização LGPD de dados pessoais.
- **Suite de Benchmark (`evals/`):** script automatizado para rodar contra o Golden Set de 20 leilões rotulados manualmente e medir acurácia, taxa de conflito e custo médio real de tokens por leilão.

---

## Stack Tecnológica

| Camada | Tecnologias | Papel no Projeto |
| :--- | :--- | :--- |
| **Frontend** | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS, Lucide Icons | Interface SaaS responsiva, visualizador nativo de PDF, simulador financeiro e modo impressão/PDF |
| **Backend API** | Python 3.12, FastAPI, Pydantic v2, Uvicorn | API REST multi-tenant, contratos estritos, RBAC e orquestração do pipeline |
| **Banco & Migrations** | PostgreSQL 16, SQLAlchemy 2.0 (async), `asyncpg`, Alembic (`aiosqlite` para dev/testes) | Persistência relacional + JSONB, isolamento por tenant e schema versionado |
| **Assincronia & Fila** | ARQ, Redis 7, FastAPI `BackgroundTasks` | Execução assíncrona das análises longas sem bloquear requisições HTTP |
| **Storage Privado** | MinIO (Docker local) / AWS S3 / Cloudflare R2 (`boto3`) + fallback local isolado | Guarda privada de editais e matrículas com exclusão definitiva (LGPD) |
| **PDF, OCR & Verificação** | PyMuPDF (`pymupdf`), Gemini Vision (OCR fallback), `rapidfuzz` | Extração indexada por página, OCR de matrículas escaneadas e conferência literal de citações |
| **LLMs (Dupla Leitura)** | Google GenAI SDK (`gemini-2.5-flash`) + OpenAI SDK (`gpt-4.1-mini`) | Leituras estruturadas independentes (JSON Schema) com tracking de tokens e custo USD |
| **Fontes Externas** | Portal Oficial da Caixa (CSV público), API Pública DataJud (CNJ) via `httpx` | Captação de imóveis e consulta de metadados/movimentações processuais |
| **Qualidade & Segurança** | `pytest`, `pytest-asyncio`, `ruff`, `pyjwt`, `bcrypt` | Testes E2E de isolamento multi-tenant, determinismo financeiro, lint e autenticação |

---

## Estrutura do Monorepo

```text
.
├── apps/
│   ├── api/                           # Backend FastAPI (Python 3.12)
│   │   ├── alembic/                   # Migrations versionadas (0001_initial_schema.py)
│   │   ├── app/
│   │   │   ├── api/v1/                # Rotas REST: auth, org, caixa, lots, analysis
│   │   │   ├── collectors/            # Coletor CSV oficial da Caixa (por UF)
│   │   │   ├── core/                  # Config, JWT/bcrypt/LGPD, RBAC/cotas, storage privado
│   │   │   ├── db/                    # Modelos SQLAlchemy 2.0 e sessão async
│   │   │   ├── pipeline/              # Parser/OCR, prompts, Gemini+OpenAI, verificador,
│   │   │   │                          # reconciliador, DataJud, anti-fraude, risco e financeiro
│   │   │   └── workers/               # Worker assíncrono ARQ (Redis)
│   │   └── tests/                     # Testes unitários, E2E multi-tenant, OCR, RBAC e Alembic
│   └── web/                           # Frontend Next.js 15 (TypeScript + Tailwind)
│       └── src/
│           ├── app/                   # /login, /dashboard, /caixa, /lots/[id],
│           │                          # /analysis/[id], /settings, /shared/[token]
│           ├── components/            # AppShell, AuditReportView (PDF + Simulador)
│           └── lib/                   # Cliente HTTP autenticado e tipos TypeScript
├── evals/                             # Golden Set (benchmark 20 leilões) + run_benchmark.py
├── infra/                             # docker-compose.yml (PostgreSQL 16, Redis 7, MinIO)
├── docs/                              # Documentação completa de implementação e arquitetura
├── .env.example                       # Modelo de variáveis de ambiente
└── README.md
```

---

## Como Rodar Localmente

### Pré-requisitos
- **Python 3.11+** (testado em 3.12)
- **Node.js 20+** (testado em 24)
- **Docker** (opcional — necessário apenas se quiser rodar PostgreSQL 16, Redis 7 e MinIO localmente; sem Docker, a API funciona com SQLite async + storage local + `BackgroundTasks`)

### 1. Configurar variáveis de ambiente
Copie o arquivo de exemplo na raiz do projeto:
```powershell
Copy-Item .env.example .env
```
Principais variáveis no `.env`:
- `GEMINI_API_KEY` e `OPENAI_API_KEY` — ativam a **dupla leitura independente** e o **OCR via Vision** (sem essas chaves, o sistema roda em modo demonstração local com extração heurística citável e alerta explícito no relatório).
- `DATAJUD_API_KEY` — chave pública vigente da API do CNJ (consulte `https://datajud-wiki.cnj.jus.br/`).
- `CAIXA_DEFAULT_UF` — estado padrão do explorador Caixa (padrão: `SP`).
- `DATABASE_URL` — PostgreSQL (`postgresql+asyncpg://...`) ou SQLite local (`sqlite+aiosqlite:///./local_dev.db`).

### 2. Subir infraestrutura (opcional com Docker)
```powershell
docker compose -f infra/docker-compose.yml up -d
```

### 3. Backend (`apps/api`)
```powershell
cd apps\api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Aplicar migrations (PostgreSQL ou SQLite)
alembic upgrade head

# Subir API FastAPI
uvicorn app.main:app --reload --port 8000

# (Opcional com Redis) Subir worker ARQ em outro terminal:
# arq app.workers.arq_worker.WorkerSettings
```
Documentação interativa da API (Swagger/OpenAPI): `http://localhost:8000/docs`

### 4. Frontend (`apps/web`)
```powershell
cd apps\web
npm install
npm run dev
```
Acesse a aplicação em: `http://localhost:3000`

---

## Testes, Lint e Benchmark

### Backend (`pytest` + `ruff`)
```powershell
cd apps\api
.\.venv\Scripts\ruff.exe check app tests alembic
.\.venv\Scripts\pytest.exe -v
```
A suíte valida: verificador determinístico de citações (inclusive bloqueio de alucinação e hifenização de PDF), OCR Vision em PDF escaneado, divergências entre LLMs, cálculo financeiro em `Decimal`, anti-fraude, parser CSV Caixa, resolução DataJud, execução assíncrona, RBAC/cotas, isolamento multi-tenant, anonimização/exclusão LGPD e migration inicial do Alembic.

### Frontend (`Next.js build + TypeScript`)
```powershell
cd apps\web
npm run build
```

### Benchmark do Golden Set (20 leilões)
Preencha [evals/golden_set/sample_golden_set.json](evals/golden_set/sample_golden_set.json) com 20 editais reais rotulados manualmente e execute:
```powershell
.\apps\api\.venv\Scripts\python.exe evals\run_benchmark.py --dataset evals\golden_set\sample_golden_set.json
```

---

## Roadmap (Pós-MVP / Fase 2)

- **Veículos + Tabela FIPE:** suporte a editais de Detran, Receita Federal e leiloeiros automotivos com consulta FIPE, sinistro/monta e débitos de IPVA/multas.
- **Novos coletores:** integração com outros bancos e leiloeiros oficiais (sempre respeitando termos de uso e `robots.txt`).
- **Monitoramento & Alertas:** filtros salvos por perfil de investidor com disparo por e-mail/WhatsApp quando surgir oportunidade aderente.
- **Billing automatizado:** checkout e webhooks de assinatura (Stripe / Asaas) conectados ao `UsageLedger`.

---

## Documentação Adicional

- [Plano Completo de Implementação e Arquitetura](docs/plano-de-implementacao.md)
- [Documento Original — Viabilidade e Plano (PDF)](Analista%20de%20Leil%C3%B5es%20de%20Im%C3%B3veis%20e%20Ve%C3%ADculos%20%E2%80%94%20Viabilidade%20e%20Plano.pdf)
