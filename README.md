# Analista de Leilões de Imóveis e Veículos

Plataforma SaaS multi-tenant para análise **verificável** de editais e matrículas de leilões: extração por dupla leitura independente (**Google Gemini + OpenAI**), verificação determinística de citações literais no PDF, consulta processual via **DataJud (CNJ)**, motor financeiro 100% determinístico e painel explícito **"O que não sabemos"**.

> **Aviso Legal:** Esta ferramenta gera análise automatizada de apoio à decisão. Não substitui revisão jurídica por advogado nem constitui promessa ou garantia de retorno financeiro.

## Arquitetura do Monorepo

- `apps/api/` — Backend Python (`FastAPI`, SQLAlchemy 2.0 async, Alembic com migration inicial, `PyMuPDF` + OCR via Gemini Vision para matrículas escaneadas, `rapidfuzz`, ARQ worker + execução assíncrona com polling, clientes Gemini, OpenAI, DataJud, Coletor Caixa e RBAC/LGPD `/org`).
- `apps/web/` — Frontend SaaS (`Next.js 15`, React, TypeScript, Tailwind CSS) com Dashboard, Explorador Caixa (`/caixa`), Gestão de Lote e Exclusão LGPD (`/lots/[id]`), Relatório Auditável com Visualizador Nativo de PDF + Exportação/Impressão (`/analysis/[id]`), Link Compartilhável LGPD (`/shared/[token]`) e Configurações/Equipe RBAC (`/settings`).
- `evals/` — Suite de benchmark manual (Golden Set de 20 leilões) para medição de precision/recall e custo real de tokens.
- `infra/` — `docker-compose.yml` com PostgreSQL 16, Redis 7 e MinIO privado.
- `docs/` — Documentação de implementação e arquitetura.

## Quickstart Local

### 1. Infraestrutura (opcional com Docker)
```bash
docker compose -f infra/docker-compose.yml up -d
```

### 2. Backend (`apps/api`)
```bash
cd apps/api
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
cp ../../.env.example ../../.env
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend (`apps/web`)
```bash
cd apps/web
npm install
npm run dev
```

### 4. Testes & Benchmark
```bash
cd apps/api
pytest -v
```
Para rodar o benchmark de acurácia e tokens sobre o Golden Set:
```bash
python evals/run_benchmark.py --dataset evals/golden_set/sample_golden_set.json
```
