# Plano de Implementação — Analista de Leilões de Imóveis e Veículos

> **Baseado em:** [Analista de Leilões de Imóveis e Veículos — Viabilidade e Plano.pdf](file:///C:/Projetos/Analista%20de%20Leilões%20de%20Imóveis%20e%20Veículos/Analista%20de%20Leilões%20de%20Imóveis%20e%20Veículos%20—%20Viabilidade%20e%20Plano.pdf)  
> **Escopo do MVP:** Imóveis da Caixa (1 estado-piloto) + Upload manual de PDFs (edital/matrícula) de qualquer leilão de imóveis  
> **Modelo de Produto:** SaaS Multi-Tenant (workspaces isolados, autenticação completa, cotas/limites prontos para billing)  
> **Stack:** Python (`FastAPI`) + `Next.js` (React/TypeScript) + `PostgreSQL` + `Redis` + `MinIO/S3` | **LLMs:** Google Gemini API + OpenAI API

---

## 1. Visão Geral e Princípios Inegociáveis

A proposta de valor central do produto não é "resumir PDFs com IA", mas entregar uma **análise de risco e viabilidade financeiramente auditável**, onde **nenhuma afirmação crítica é exibida sem evidência verificada no documento original**.

### Os 6 Pilares de Verificabilidade
1. **Citação com localização exata:** Todo risco extraído (ocupação, dívidas, ônus, penhora, usufruto, regras de pagamento) exige `trecho literal + página + cláusula/averbação`. Se não houver evidência, o campo retorna `"não encontrado"` — nunca um palpite.
2. **Verificador determinístico de citações:** Um módulo em Python confere se o trecho citado existe de fato na página indicada antes de liberar o resultado ao usuário.
3. **Cálculo 100% por código (zero matemática por IA):** A IA extrai valores e regras com citações; o motor financeiro determinístico (`Decimal`) calcula custo total, cenários e retorno com parâmetros editáveis por município e edital.
4. **Dupla leitura independente:** Cada documento passa por duas chamadas independentes em provedores distintos (**Google Gemini** e **OpenAI**). Divergências geram alertas explícitos (`CONFLICT_NEEDS_REVIEW`) para revisão humana.
5. **Painel "O que não sabemos":** Lacunas (matrícula ausente, ocupação omitida, dívida sem valor liquidado, processo potencialmente sigiloso, ausência de comparáveis de mercado) são destacadas em painel próprio.
6. **Aviso legal obrigatório:** Em todas as telas e relatórios exportados: *"Análise automatizada de apoio à decisão; não substitui revisão jurídica por advogado nem constitui garantia de retorno financeiro."*

---

## 2. Escopo: MVP (4 Semanas) vs. Pós-MVP (Fase 2)

| Frente | MVP (Semanas 1–4) | Pós-MVP (Fase 2) |
| :--- | :--- | :--- |
| **Ativos** | Imóveis (Caixa + upload manual de qualquer leilão) | Veículos (editais Detran/Receita/leiloeiros + Tabela FIPE) |
| **Coleta automática** | Portal da Caixa (CSV oficial + PDFs) para **1 UF piloto**, com timestamp da coleta | Expansão multi-UF + outros bancos/leiloeiros respeitando `robots.txt` e termos |
| **Ingestão manual** | Upload privado de edital e matrícula (PDF nativo ou escaneado com OCR) | Upload em lote e integração via e-mail/API |
| **Extração & Verificação** | Dupla leitura (Gemini + OpenAI), verificador determinístico de citações, reconciliador de divergências | Passadas especializadas por tipo de cartório/edital judicial |
| **Processos judiciais** | Consulta automatizada via API pública **DataJud (CNJ)** pelo número extraído | Monitoramento contínuo de novas movimentações processuais |
| **Cálculo financeiro** | Custo total + 2 cenários (desocupação rápida vs. demorada) + faixa de mercado editável | Integração opcional com índices públicos (ex.: FipeZap) e histórico de comparáveis |
| **Autenticidade** | Verificador de domínio oficial (allowlist + alertas de domínio suspeito) e registro do leiloeiro | Base atualizada de leiloeiros credenciados por Junta Comercial (JUCESP etc.) |
| **SaaS & LGPD** | Multi-tenant (workspaces isolados), Auth + RBAC, controle de cotas/tokens, exportação com opção de mascaramento LGPD | Billing automatizado (Stripe/Asaas), alertas de oportunidade por perfil (e-mail/WhatsApp) |

---

## 3. Arquitetura do Sistema

### 3.1 Arquitetura Macro

```mermaid
flowchart TD
    User["Usuário (Investidor / Advogado)"] --> Web["Next.js 15 App (TypeScript + Tailwind + shadcn/ui)"]
    Web --> API["FastAPI Backend (Python 3.12)"]

    subgraph DataLayer["Camada de Dados e Isolamento Multi-Tenant"]
        PG["PostgreSQL 16 (Schemas + Tenant Isolation + JSONB)"]
        Redis["Redis (Fila ARQ/Celery + Cache DataJud + Rate Limit)"]
        Storage["Object Storage Privado (MinIO local / S3 ou R2 em prod)"]
    end

    API --> PG
    API --> Redis
    API --> Storage

    subgraph Workers["Workers Assíncronos (Python)"]
        Collector["Coletor Caixa (CSV + PDFs / 1 UF)"]
        Pipeline["Worker do Pipeline Verificável"]
    end

    Redis --> Pipeline
    Redis --> Collector
    Collector --> Caixa["Portal de Imóveis da Caixa"]
    Collector --> PG
    Collector --> Storage

    Pipeline --> Parser["Parser PDF (PyMuPDF + Fallback OCR)"]
    Pipeline --> Gemini["Google Gemini API (Leitura A)"]
    Pipeline --> OpenAI["OpenAI API (Leitura B)"]
    Pipeline --> Verifier["Verificador de Citações + Reconciliador"]
    Pipeline --> DataJud["API Pública DataJud (CNJ)"]
    Pipeline --> Calc["Motor Financeiro Determinístico (Decimal)"]
    Pipeline --> PG
```

### 3.2 Fluxo do Pipeline Verificável (Sequência)

```mermaid
sequenceDiagram
    actor U as Usuário
    participant API as FastAPI
    participant W as Worker Assíncrono
    participant PDF as Parser/OCR
    participant G as Gemini API
    participant O as OpenAI API
    participant V as Verificador & Reconciliador
    participant DJ as DataJud (CNJ)
    participant FIN as Motor Financeiro

    U->>API: Envia PDFs (ou seleciona lote Caixa) + parâmetros
    API->>W: Enfileira job (verifica cota do tenant)
    W->>PDF: Extrai texto página a página (+ fallback OCR se escaneado)
    par Dupla Leitura Independente
        W->>G: Extração estruturada JSON + citações literais
        W->>O: Extração estruturada JSON + citações literais
    end
    G-->>V: JSON A + telemetria de tokens
    O-->>V: JSON B + telemetria de tokens
    V->>V: Checa cada citação no texto da página indicada
    V->>V: Reconcilia campos (VERIFIED / CONFLICT / UNVERIFIED / NOT_FOUND)
    V->>V: Gera itens do painel "O que não sabemos"
    W->>DJ: Consulta metadados pelos números CNJ encontrados
    DJ-->>W: Classe, órgão, movimentações (ou alerta de sigilo/indisponibilidade)
    W->>FIN: Calcula custo total, cenário rápido vs. demorado e faixa de ROI
    W-->>API: Salva AnalysisRun completa + registra consumo de tokens
    API-->>U: Exibe relatório auditável com destaque no PDF e disclaimer
```

---

## 4. Requisitos Funcionais (RF) e Critérios de Aceite

| ID | Requisito Funcional | Critério de Aceite Objetivo |
| :--- | :--- | :--- |
| **RF-01** | **SaaS Multi-Tenant, Auth e Cotas:** Cadastro/login, criação de workspace (`Organization`), convite de membros (`owner`, `analyst`, `viewer`), controle de cotas mensais por plano (`usage_ledger`). | Usuário do Tenant A jamais acessa lotes, PDFs, relatórios ou logs do Tenant B (validado por testes automatizados de isolamento). Execução é bloqueada graciosamente ao atingir o limite do plano. |
| **RF-02** | **Coleta Oficial Caixa (1 UF):** Download periódico da lista CSV oficial da Caixa para a UF configurada, filtragem por município, tipo, desconto mínimo, valor e modalidade, salvando `collected_at` e baixando edital/matrícula quando disponíveis. | Pipeline ingere o CSV oficial sem quebrar em linhas malformadas, deduplica imóveis por código Caixa, registra data/hora exata da coleta e sinaliza imóveis removidos da lista mais recente. |
| **RF-03** | **Upload Manual de Documentos:** Upload privado de PDF de edital e/ou matrícula para qualquer leilão de imóveis, com hash SHA-256, validação de tipo/tamanho e vínculo a um lote do tenant. | Usuário envia 1 ou 2 PDFs (até 50 MB cada), visualiza status de processamento em tempo real e consegue abrir o PDF original no visualizador embutido. |
| **RF-04** | **Extração de Texto Indexada por Página + OCR:** Extração de texto preservando `page_number` e offsets de caracteres (`PyMuPDF`), com detecção automática de páginas escaneadas e fallback de OCR/visão sinalizado (`ocr_used=true`). | 100% das páginas retornam texto indexado ou alerta explícito de página ilegível no painel "O que não sabemos". |
| **RF-05** | **Dupla Leitura Independente (Gemini + OpenAI):** Extração estruturada (JSON Schema estrito) dos campos críticos: ocupação, dívidas (condomínio, IPTU, consumo + responsabilidade), ônus/gravames (penhora, hipoteca, usufruto, alienação fiduciária), modalidade/Lei 9.514/97, regras de pagamento (1º/2º leilão, financiamento, FGTS), prazos e números CNJ. | Ambas as chamadas executam em paralelo, gravam saída bruta e consumo real de tokens (`input_tokens`, `output_tokens`, `estimated_cost_usd`). Se 1 provedor falhar após retry, a análise sinaliza explicitamente `"leitura simples — revisão reforçada necessária"`. |
| **RF-06** | **Verificador Determinístico de Citações e Reconciliador:** Código verifica se `quote_exact` existe na página apontada e compara respostas dos dois modelos. | **0%** das citações inexistentes no documento aparecem como `VERIFIED`. Divergências entre Gemini e OpenAI criam alerta visual `CONFLICT_NEEDS_REVIEW` exibindo ambas as citações lado a lado. |
| **RF-07** | **Consulta de Processos (DataJud/CNJ):** Extração de números no padrão CNJ (`NNNNNNN-DD.AAAA.J.TR.OOOO`) e consulta à API pública do DataJud do tribunal correspondente. | Retorna classe, assunto, órgão julgador, data de ajuizamento, últimas movimentações e `checked_at`. Chave pública configurável via variável de ambiente; ausência de retorno gera aviso explícito de possível segredo de justiça ou cobertura parcial do CNJ. |
| **RF-08** | **Motor Financeiro Determinístico (2 Cenários):** Fórmula auditável em Python (`Decimal`) somando lance, comissão, ITBI, registro/escritura, dívidas, desocupação, reforma e custo mensal de tempo parado nos cenários **Base (rápido)** e **Conservador (demorado)** contra **faixa de valor de mercado** (`mín / base / máx` + fonte). | Alterar qualquer alíquota ou premissa na UI recalcula instantaneamente via API/código determinístico com 100% de cobertura de testes unitários e transparência de cada parcela. |
| **RF-09** | **Painel "O que não sabemos":** Agregação automática de lacunas (matrícula ausente, campo `"não encontrado"`, OCR com baixa confiança, processo sem retorno no DataJud, preço de mercado sem comparáveis). | Todo relatório exibe o painel em destaque antes da nota de risco, impedindo falsa sensação de completude. |
| **RF-10** | **Verificador de Autenticidade (Anti-fraude):** Análise da URL do leilão informada contra allowlist de domínios oficiais (Caixa, tribunais, plataformas reconhecidas) e validação estrutural de dados do leiloeiro. | Domínios fora da allowlist (ou com padrões típicos de typosquatting/domínio suspeito) exibem alerta vermelho de verificação manual obrigatória. |
| **RF-11** | **Relatório Auditável, Comparação e Exportação:** Relatório com nota de risco explicável (baseada em regras, não caixa-preta), clique na citação abrindo a página exata do PDF, comparador de lotes e exportação PDF/HTML com disclaimer fixo e opção de ocultar dados pessoais (LGPD). | Investidor/advogado consegue auditar cada risco em ≤ 2 cliques até o trecho exato no PDF e exportar relatório compartilhável. |
| **RF-12** | **Suite de Benchmark e Telemetria de Tokens:** Runner de avaliação sobre 20 leilões rotulados manualmente medindo precision/recall por risco e custo real de tokens por leilão. | Comando automatizado gera relatório de acurácia e projeção de custo/margem por plano SaaS. |

---

## 5. Requisitos Não-Funcionais, Segurança e LGPD

- **Privacidade e LGPD (Crítico para matrículas e processos):**
  - PDFs armazenados em bucket **estritamente privado** com criptografia server-side e acesso exclusivo via URLs pré-assinadas de curta duração (ex.: 5 min).
  - Isolamento lógico estrito por `organization_id` em todas as queries + suporte a Row-Level Security (RLS) no PostgreSQL.
  - Minimização de dados: nunca indexar publicamente dados de devedores/proprietários; opção de **mascaramento de CPF/nomes** em relatórios exportados; política de retenção configurável (ex.: exclusão definitiva sob demanda ou após *N* dias).
  - Contrato/configuração de API de LLMs com *zero data retention / no training* (Google Gemini Paid Tier e OpenAI API não treinam em dados de API por padrão — documentar na política de privacidade).
- **Determinismo e Auditabilidade:**
  - Toda execução (`analysis_runs`) guarda versão do prompt, versão do schema, modelos utilizados, hashes dos arquivos e timestamps de coleta/consulta.
- **Resiliência e Controle de Custos:**
  - Rate limit por tenant, teto configurável de páginas/tokens por documento e pré-filtro barato (CSV/regras) antes de acionar LLMs em imóveis coletados da Caixa.
- **Conformidade com Termos de Uso:**
  - Coleta da Caixa restrita aos arquivos/endpoints públicos oficiais com identificação clara e cadência controlada (sem simulação agressiva de navegador).

---

## 6. Detalhamento Técnico dos Motores Críticos

### 6.1 Motor de Verificação de Citações (`citation_verifier.py`)
Para evitar falsos negativos por quebras de linha de PDF sem abrir brecha para alucinações:
1. **Normalização controlada:** remove quebras de linha hifenizadas (`-\n` → vazio), normaliza múltiplos espaços/tabs e padroniza aspas tipográficas (`“”` → `""`).
2. **Match Nível 1 (PDF nativo):** busca exata da citação normalizada dentro do texto normalizado da `page_number` informada (e janela de ±1 página caso o cabeçalho/rodapé confunda a numeração). Se encontrar → `VERIFIED` com `char_start` e `char_end`.
3. **Match Nível 2 (apenas quando `ocr_used=true`):** busca fuzzy localizada (`rapidfuzz.fuzz.partial_ratio_alignment`) com limiar rigoroso (`≥ 92%`), armazenando o trecho exato do OCR + flag `VERIFIED_OCR`.
4. **Falha de verificação:** qualquer citação que não passe no Nível 1/2 é rebaixada para `UNVERIFIED` e listada como alerta — jamais apresentada como fato confirmado.

### 6.2 Estratégia de Dupla Leitura e Redução de Tokens
Um edital extenso + matrícula longa pode somar 30–80 páginas. Para equilibrar **precisão** e **custo de tokens**:
- **Passada de triagem/segmentação barata (determinística por código + índice):** separa seções relevantes do edital (objeto, condições de venda, débitos, ocupação, prazos, pagamentos) e todas as averbações/registros da matrícula.
- **Dupla leitura paralela (MVP padrão):**
  - **Leitor A (Gemini):** `gemini-2.5-flash` (baixo custo, janela de contexto longa ideal para matrículas extensas).
  - **Leitor B (OpenAI):** `gpt-4.1-mini` (excelente aderência a Structured Outputs JSON).
  - **Escalonamento seletivo (opcional por plano/conflito):** se houver divergência crítica entre A e B, uma 3ª chamada de desempate opcional ou alerta direto para revisão humana com os dois trechos destacados.
- **Orçamento validado na prática:** o benchmark da Semana 3 com 20 leilões reais fornecerá o custo médio real por leilão (ex.: tokens de entrada/saída por página) antes de definir preços dos planos.

### 6.3 Nota de Risco Explicável (Baseada em Regras)
Em vez de pedir à IA "dê uma nota de 0 a 10", a nota de risco é **100% determinística** a partir dos achados verificados e das lacunas:
- **Risco Baixo / Moderado / Alto / Crítico** calculado por matriz transparente de pesos (ex.: imóvel ocupado +25 pts; matrícula ausente +30 pts; dívida de condomínio/IPTU transferida sem valor liquidado +20 pts; ônus impeditivo/usufruto/penhora +35 pts; divergência não resolvida entre LLMs +15 pts; domínio não verificado = trava de alerta crítico).
- Cada ponto da nota exibe exatamente qual achado (ou lacuna) gerou aquele peso.

---

## 7. Modelo de Dados (PostgreSQL)

```mermaid
erDiagram
    organizations ||--o{ memberships : has
    users ||--o{ memberships : belongs
    organizations ||--o{ usage_ledger : tracks
    organizations ||--o{ auction_lots : owns
    auction_lots ||--o{ documents : attaches
    auction_lots ||--o{ analysis_runs : runs
    analysis_runs ||--o{ extracted_findings : produces
    analysis_runs ||--o{ judicial_processes : queries
    analysis_runs ||--o{ financial_scenarios : computes
    analysis_runs ||--o{ missing_info_items : flags
```

Principais tabelas e colunas-chave:
- **`organizations`**: `id`, `name`, `slug`, `plan_tier`, `monthly_analysis_limit`, `data_retention_days`, `created_at`.
- **`users` / `memberships`**: autenticação, `role` (`owner | analyst | viewer`), vínculo multi-tenant.
- **`usage_ledger`**: `organization_id`, `analysis_run_id`, `provider` (`gemini | openai | datajud`), `model_name`, `input_tokens`, `output_tokens`, `cost_usd`, `created_at`.
- **`caixa_catalog_items`** (catálogo público compartilhado, sem PII): `caixa_id`, `uf`, `city`, `neighborhood`, `appraisal_value`, `min_bid`, `discount_pct`, `modality`, `auction_date`, `edital_url`, `matricula_url`, `collected_at`, `is_active`.
- **`auction_lots`** (escopo do tenant): `id`, `organization_id`, `source_type` (`caixa | manual`), `caixa_item_id`, `title`, `auction_url`, `domain_trust_status`, `status`, `created_at`.
- **`documents`**: `id`, `organization_id`, `lot_id`, `doc_type` (`edital | matricula | outros`), `storage_key`, `sha256`, `page_count`, `ocr_used`, `extracted_pages_jsonb`, `retention_until`.
- **`analysis_runs`**: `id`, `organization_id`, `lot_id`, `status` (`queued | processing | completed | failed`), `prompt_version`, `model_a`, `model_b`, `risk_score`, `risk_level`, `started_at`, `completed_at`.
- **`extracted_findings`**: `id`, `analysis_run_id`, `category` (`occupation | debts | encumbrances | payment | deadlines | cnj`), `field_key`, `normalized_value`, `verification_status` (`VERIFIED | VERIFIED_OCR | CONFLICT | UNVERIFIED | NOT_FOUND`), `quote_exact`, `page_number`, `clause_ref`, `char_start`, `char_end`, `model_a_payload`, `model_b_payload`.
- **`judicial_processes`**: `id`, `analysis_run_id`, `cnj_number`, `tribunal`, `status` (`found | not_found_or_sealed | error`), `classe`, `orgao_julgador`, `filing_date`, `movements_jsonb`, `checked_at`.
- **`financial_scenarios`**: `id`, `analysis_run_id`, `scenario_name` (`base_fast | conservative_slow | custom`), `inputs_jsonb` (lance, comissão %, ITBI %, cartório, dívidas, desocupação, reforma, meses parado, custo mensal, faixa de mercado + fonte), `outputs_jsonb` (custo total, lucro mín/base/máx, ROI %, ROI anualizado).
- **`missing_info_items`**: `id`, `analysis_run_id`, `severity`, `code`, `description`, `recommended_action`.

---

## 8. Estrutura do Repositório (Monorepo)

```text
analista-leiloes/
├── apps/
│   ├── api/                      # FastAPI (Python 3.12)
│   │   ├── app/
│   │   │   ├── api/v1/           # Rotas REST (auth, orgs, caixa, lots, analysis, reports)
│   │   │   ├── core/             # Config, segurança, tenant context, rate limit
│   │   │   ├── db/               # SQLAlchemy 2.0 models + Alembic migrations
│   │   │   ├── collectors/       # Coletor CSV/PDF da Caixa (extensível para outros portais)
│   │   │   ├── pipeline/
│   │   │   │   ├── pdf_parser.py         # PyMuPDF + fallback OCR
│   │   │   │   ├── prompts/              # Prompts e JSON Schemas versionados
│   │   │   │   ├── llm_clients.py        # Adaptadores Gemini + OpenAI + tracking de tokens
│   │   │   │   ├── citation_verifier.py  # Verificador determinístico de citações
│   │   │   │   ├── reconciler.py         # Comparador de dupla leitura + "O que não sabemos"
│   │   │   │   ├── datajud_client.py     # Integração API pública CNJ
│   │   │   │   ├── authenticity.py       # Verificador de domínio/leiloeiro
│   │   │   │   ├── risk_scorer.py        # Nota de risco determinística e explicável
│   │   │   │   └── financial_engine.py   # Calculadora determinística (Decimal)
│   │   │   └── workers/          # ARQ/Celery jobs assíncronos
│   │   └── tests/                # pytest (unitários, isolamento multi-tenant, contrato)
│   └── web/                      # Next.js 15 (App Router + TypeScript + Tailwind + shadcn/ui)
│       └── src/
│           ├── app/              # Rotas (login, dashboard, caixa, lotes/[id], comparar, config)
│           └── components/       # PDFViewer com highlight, Simulador Financeiro, Painel Lacunas
├── evals/
│   ├── golden_set/               # 20 leilões rotulados manualmente (JSON + guia de rotulagem)
│   └── run_benchmark.py          # Mede precision, recall, taxa de conflito e custo de tokens
├── infra/
│   └── docker-compose.yml        # PostgreSQL 16, Redis 7, MinIO
└── docs/
    └── architecture.md
```

---

## 9. Cronograma de Implementação — MVP em 4 Semanas

### Semana 1 — Fundação SaaS, Infraestrutura e Ingestão
- **Infra & Setup:** Estrutura do monorepo, `docker-compose.yml` (Postgres, Redis, MinIO), migrations Alembic, setup `FastAPI` + `Next.js` + `pytest`.
- **Fundação Multi-Tenant:** Auth completa (registro, login, JWT/refresh ou Auth.js), criação de organização, RBAC básico, middleware de contexto do tenant e `usage_ledger`.
- **Coletor Caixa (1 UF):** Parser do CSV oficial da Caixa com filtros (cidade, desconto, modalidade, valor), deduplicação e timestamp `collected_at`.
- **Ingestão de PDFs:** Upload privado para MinIO/S3, cálculo de SHA-256, `pdf_parser.py` com texto por página e detecção automática de necessidade de OCR.
- **Entregável da Semana 1:** Usuário cria conta/workspace, navega imóveis da Caixa da UF piloto filtrados ou sobe PDFs próprios de qualquer leilão e visualiza páginas extraídas.

### Semana 2 — Núcleo Verificável (Dupla Leitura + Citações + Financeiro)
- **Schemas & Prompts v1:** Definição dos campos críticos de Edital e Matrícula com exigência estrita de citação literal + página + cláusula.
- **Dupla Leitura (Gemini + OpenAI):** Execução paralela assíncrona no worker com logging detalhado de tokens/custo.
- **Verificador de Citações & Reconciliador:** Validação determinística de trechos no PDF, geração de alertas de divergência (`CONFLICT_NEEDS_REVIEW`) e construção automática do painel **"O que não sabemos"**.
- **Motor Financeiro Determinístico & Nota de Risco:** Implementação em `Decimal` (cenários Base vs. Conservador + faixa de mercado editável) + matriz explicável de nota de risco + testes unitários exaustivos.
- **Entregável da Semana 2:** Pipeline ponta a ponta funcionando via API/worker, com testes comprovando 0% de citações alucinadas aceitas como `VERIFIED` e 100% de determinismo financeiro.

### Semana 3 — DataJud, Anti-fraude, Frontend Completo e Benchmark de 20 Leilões
- **Integração DataJud (CNJ):** Extração de números CNJ, consulta por tribunal, cache em Redis, tratamento de processos sigilosos e rotação da chave pública via config.
- **Verificador de Autenticidade:** Allowlist de domínios oficiais e alertas de domínio suspeito/não verificado.
- **Interface Web (Next.js):**
  - Tela de exploração Caixa (com data da última coleta e botão "Analisar lote").
  - Tela de Relatório Auditável: cards de risco com selos (`Verificado`, `Divergência entre IAs`, `Não encontrado`), visualizador de PDF integrado saltando direto para a página da citação, painel "O que não sabemos", aba de Processos DataJud e Simulador Financeiro interativo.
  - Aviso legal fixo em todas as visualizações.
- **Benchmark Manual (20 Leilões):** Rotulagem manual de 20 leilões reais da Caixa (edital + matrícula quando disponível), execução do `run_benchmark.py`, medição de acurácia e relatório real de consumo de tokens/custo por análise.
- **Entregável da Semana 3:** Sistema funcional na web + métricas reais de acurácia e custo unitário por leilão.

### Semana 4 — LGPD, Exportação, Comparação, Quotas e Validação Comercial
- **Exportação & LGPD:** Geração de relatório compartilhável (PDF/HTML com link expirável), toggle de anonimização de dados pessoais (CPF/nomes), política de exclusão de documentos.
- **Comparador & Quotas SaaS:** Tela de comparação lado a lado entre leilões analisados; enforcement de limites por plano (Free/Starter/Pro) e estrutura de hooks pronta para checkout (Stripe/Asaas).
- **Hardening & Deploy:** Testes E2E, verificação de isolamento multi-tenant, refinamento de prompts com base nos erros encontrados nos 20 leilões do benchmark e deploy em staging.
- **Validação com 3–4 Investidores/Advogados:** Apresentação dos relatórios reais, roteiro de entrevista de validação e definição de pricing ancorado no custo real de tokens.
- **Entregável da Semana 4:** MVP SaaS pronto para pilotos pagos e decisão embasada para a Fase 2 (veículos/FIPE + novos leiloeiros + alertas).

---

## 10. Metas de Qualidade e Critérios de Sucesso do MVP

| Métrica | Meta no MVP | Como medir |
| :--- | :--- | :--- |
| **Integridade das citações** | **100%** das citações `VERIFIED` existem no PDF | Testes automatizados + auditoria nos 20 leilões |
| **Recall em riscos críticos** (ocupação, dívidas ao arrematante, ônus) | **≥ 95%** | `evals/run_benchmark.py` sobre o Golden Set |
| **Precisão após reconciliação** | **≥ 90%** | `evals/run_benchmark.py` sobre o Golden Set |
| **Acurácia matemática financeira** | **100%** (determinístico) | Suite `pytest` com casos de borda (`Decimal`) |
| **Isolamento multi-tenant** | **100%** (zero vazamento entre orgs) | Testes de integração de segurança em todas as rotas |
| **Custo de tokens por leilão** | Medido e previsível (alvo inicial ≤ US\$ 0,15–0,40/leilão com modelos mini/flash) | `usage_ledger` consolidado nos 20 leilões |

---

## 11. Definições Finais antes de Iniciar o Código

Para começarmos a implementar a **Semana 1** imediatamente, confirme apenas 3 detalhes rápidos:
1. **UF Piloto da Caixa:** Qual estado devemos configurar como padrão inicial do coletor (ex.: `SP`, `RJ`, `MG`, `PR`, `SC`)?
2. **Modelos padrão de LLM para o MVP:** Podemos iniciar com **`gemini-2.5-flash` + `gpt-4.1-mini`** (otimizados para custo em escala e contexto longo, com opção de alternar para `gemini-2.5-pro` / `gpt-4.1` via variável de ambiente)?
3. **Autenticação do SaaS:** Prefere autenticação **própria no backend** (`FastAPI` + JWT/httpOnly cookies + `PostgreSQL`, zero dependência paga de terceiros) ou um provedor gerenciado (ex.: Clerk / Supabase Auth)?
