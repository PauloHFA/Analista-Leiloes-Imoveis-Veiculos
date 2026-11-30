"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertOctagon,
  AlertTriangle,
  Calculator,
  CheckCircle2,
  FileText,
  Gavel,
  HelpCircle,
  Printer,
  Share2,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { API_URL, apiFetch, formatBRL, formatDateTimeBR, getAuthToken } from "@/lib/api";
import type { FinancialScenarioDTO, FindingDTO, FullReportDTO } from "@/lib/types";

const STATUS_STYLE: Record<string, { label: string; cls: string }> = {
  VERIFIED: { label: "Verificado no PDF", cls: "bg-emerald-100 text-emerald-800" },
  VERIFIED_OCR: { label: "Verificado (OCR)", cls: "bg-teal-100 text-teal-800" },
  CONFLICT_NEEDS_REVIEW: {
    label: "Divergência entre IAs — Revisar",
    cls: "bg-orange-100 text-orange-900",
  },
  UNVERIFIED: { label: "Citação não confirmada", cls: "bg-red-100 text-red-800" },
  NOT_FOUND: { label: "Não encontrado", cls: "bg-slate-100 text-slate-600" },
};

const RISK_COLOR: Record<string, string> = {
  baixo: "border-emerald-300 bg-emerald-50 text-emerald-900",
  moderado: "border-amber-300 bg-amber-50 text-amber-900",
  alto: "border-orange-300 bg-orange-50 text-orange-900",
  critico: "border-red-300 bg-red-50 text-red-900",
};

export function AuditReportView({
  report,
  readOnly = false,
}: {
  report: FullReportDTO;
  readOnly?: boolean;
}) {
  const [selectedFinding, setSelectedFinding] = useState<FindingDTO | null>(
    report.findings.find((f) => f.quote_exact && f.page_number) || null
  );
  const [scenarios, setScenarios] = useState<FinancialScenarioDTO[]>(report.financial_scenarios);
  const [activeScenarioName, setActiveScenarioName] = useState<string>(
    report.financial_scenarios[0]?.scenario_name || "base_fast"
  );

  // Estado editável para recálculo determinístico
  const baseScen = scenarios.find((s) => s.scenario_name === activeScenarioName) || scenarios[0];
  const [simInputs, setSimInputs] = useState<Record<string, string | number>>(
    baseScen?.inputs || {}
  );
  const [simLoading, setSimLoading] = useState(false);
  const [simError, setSimError] = useState<string | null>(null);

  // Compartilhamento LGPD
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [anonymizeShare, setAnonymizeShare] = useState(true);

  // Visualizador de página: texto verificado vs PDF original nativo
  const [viewerMode, setViewerMode] = useState<"text" | "pdf">("text");
  const [selectedDocId, setSelectedDocId] = useState<string>(report.documents[0]?.id || "");
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);

  const allPages = useMemo(() => {
    const flattened: Array<{
      globalPage: number;
      localPage: number;
      docId: string;
      docName: string;
      text: string;
    }> = [];
    let offset = 0;
    for (const doc of report.documents) {
      for (const p of doc.pages) {
        flattened.push({
          globalPage: offset + p.page_number,
          localPage: p.page_number,
          docId: doc.id,
          docName: doc.filename,
          text: p.text,
        });
      }
      offset += doc.pages.length;
    }
    return flattened;
  }, [report.documents]);

  const currentPageObj = useMemo(() => {
    if (!allPages.length) return null;
    if (selectedFinding?.page_number) {
      return (
        allPages.find((p) => p.globalPage === selectedFinding.page_number) || allPages[0]
      );
    }
    return allPages[0];
  }, [allPages, selectedFinding]);

  const activeDocId = currentPageObj?.docId || selectedDocId || report.documents[0]?.id || "";
  const activePdfPage = currentPageObj?.localPage || 1;

  useEffect(() => {
    if (readOnly || viewerMode !== "pdf" || !activeDocId) return;
    let cancelled = false;
    let objectUrl: string | null = null;

    async function fetchPrivatePdf() {
      setPdfLoading(true);
      try {
        const token = getAuthToken();
        const res = await fetch(
          `${API_URL}/lots/${report.lot.id}/documents/${activeDocId}/file`,
          {
            headers: token ? { Authorization: `Bearer ${token}` } : {},
          }
        );
        if (!res.ok) throw new Error("Falha ao carregar PDF privado.");
        const blob = await res.blob();
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setPdfBlobUrl(objectUrl);
      } catch {
        if (!cancelled) setPdfBlobUrl(null);
      } finally {
        if (!cancelled) setPdfLoading(false);
      }
    }

    fetchPrivatePdf();
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [readOnly, viewerMode, activeDocId, report.lot.id]);

  function selectScenarioTab(name: string) {
    setActiveScenarioName(name);
    const found = scenarios.find((s) => s.scenario_name === name);
    if (found) setSimInputs(found.inputs);
  }

  async function handleRecalculate() {
    if (readOnly) return;
    setSimLoading(true);
    setSimError(null);
    try {
      const res = await apiFetch<FinancialScenarioDTO>(
        `/analysis/${report.analysis.id}/simulate`,
        {
          method: "POST",
          body: JSON.stringify(simInputs),
        }
      );
      setScenarios((prev) => {
        const filtered = prev.filter((s) => s.scenario_name !== "custom");
        return [...filtered, { ...res, id: "custom" }];
      });
      setActiveScenarioName("custom");
    } catch (err) {
      setSimError(err instanceof Error ? err.message : "Erro ao recalcular cenário.");
    } finally {
      setSimLoading(false);
    }
  }

  async function handleShare() {
    if (readOnly) return;
    try {
      const res = await apiFetch<{ share_path: string }>(
        `/analysis/${report.analysis.id}/share`,
        {
          method: "POST",
          body: JSON.stringify({ anonymize_pii: anonymizeShare, expires_hours: 72 }),
        }
      );
      setShareUrl(`${window.location.origin}${res.share_path}`);
    } catch (err) {
      setSimError(err instanceof Error ? err.message : "Erro ao gerar link.");
    }
  }

  function renderHighlightedPageText(text: string, quote: string | null) {
    if (!quote) return <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-700">{text}</pre>;
    const idx = text.toLowerCase().indexOf(quote.toLowerCase());
    if (idx === -1) {
      return (
        <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-700">
          {text}
        </pre>
      );
    }
    const before = text.slice(0, idx);
    const match = text.slice(idx, idx + quote.length);
    const after = text.slice(idx + quote.length);
    return (
      <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-700">
        {before}
        <mark className="bg-yellow-200 text-slate-950 px-1 rounded font-medium">{match}</mark>
        {after}
      </pre>
    );
  }

  const displayedScenario =
    scenarios.find((s) => s.scenario_name === activeScenarioName) || scenarios[0];

  return (
    <div className="space-y-6">
      {/* Cabeçalho do Lote + Nota de Risco Explicável */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-4">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span className="uppercase font-semibold text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded">
                {report.lot.source_type}
              </span>
              <span>
                {report.lot.city || "Cidade n/i"}
                {report.lot.uf ? `/${report.lot.uf}` : ""}
              </span>
              <span>• Coletado: {formatDateTimeBR(report.lot.collected_at)}</span>
              <span>• Modo: {report.analysis.dual_read_mode}</span>
              <span>
                • Modelos: {report.analysis.model_a} + {report.analysis.model_b}
              </span>
            </div>
            <h1 className="mt-1.5 text-2xl font-bold text-slate-900">{report.lot.title}</h1>
            <div className="mt-1 text-xs text-slate-500">
              Tokens utilizados: {report.analysis.telemetry.total_tokens.toLocaleString("pt-BR")} (custo est.: US$
              {" "}
              {Number(report.analysis.telemetry.estimated_cost_usd).toFixed(4)})
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => window.print()}
              className="no-print px-3 py-2 text-xs font-medium bg-white border border-slate-300 hover:bg-slate-50 rounded-lg flex items-center gap-1.5"
              title="Exportar PDF ou imprimir relatório"
            >
              <Printer className="h-3.5 w-3.5" />
              Exportar PDF
            </button>
            {!readOnly && (
              <div className="no-print flex items-center gap-2">
                <label className="text-xs text-slate-600 flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={anonymizeShare}
                    onChange={(e) => setAnonymizeShare(e.target.checked)}
                  />
                  Ocultar PII (LGPD)
                </label>
                <button
                  onClick={handleShare}
                  className="px-3 py-2 text-xs font-medium bg-white border border-slate-300 hover:bg-slate-50 rounded-lg flex items-center gap-1.5"
                >
                  <Share2 className="h-3.5 w-3.5" />
                  Compartilhar
                </button>
              </div>
            )}
            <div
              className={`px-4 py-2.5 rounded-xl border text-center min-w-[140px] ${
                RISK_COLOR[report.analysis.risk_level || "moderado"] || "border-slate-200"
              }`}
            >
              <div className="text-[11px] uppercase font-semibold">Nota de Risco</div>
              <div className="text-2xl font-bold leading-tight">
                {report.analysis.risk_score ?? "—"}
                <span className="text-xs font-normal">/100</span>
              </div>
              <div className="text-xs uppercase font-bold">{report.analysis.risk_level}</div>
            </div>
          </div>
        </div>

        {shareUrl && (
          <div className="p-3 rounded-lg bg-indigo-50 border border-indigo-200 text-xs text-indigo-900 flex items-center justify-between gap-2">
            <span>
              Link compartilhável (expira em 72h, LGPD {anonymizeShare ? "anonimizado" : "completo"}):{" "}
              <a href={shareUrl} className="underline font-medium" target="_blank" rel="noreferrer">
                {shareUrl}
              </a>
            </span>
          </div>
        )}

        {/* Composição explicável da nota de risco */}
        {report.analysis.risk_breakdown.length > 0 && (
          <div className="pt-3 border-t border-slate-100">
            <div className="text-xs font-semibold text-slate-700 mb-2">
              Composição determinística da nota de risco:
            </div>
            <div className="flex flex-wrap gap-2">
              {report.analysis.risk_breakdown.map((b, i) => (
                <span
                  key={i}
                  className="text-xs bg-slate-100 text-slate-700 px-2.5 py-1 rounded-md"
                >
                  <strong>+{b.points} pts</strong> — {b.reason}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Card Anti-Fraude */}
      <div
        className={`rounded-xl border p-4 flex items-start gap-3 ${
          report.lot.domain_trust_status === "suspicious"
            ? "bg-red-50 border-red-300 text-red-950"
            : report.lot.domain_trust_status === "verified_official"
              ? "bg-emerald-50 border-emerald-200 text-emerald-950"
              : "bg-slate-50 border-slate-200 text-slate-800"
        }`}
      >
        {report.lot.domain_trust_status === "verified_official" ? (
          <ShieldCheck className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
        ) : (
          <ShieldAlert className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
        )}
        <div className="text-xs space-y-1">
          <div className="font-semibold text-sm">
            Autenticidade do Domínio:{" "}
            <span className="uppercase">{report.lot.domain_trust_status}</span>
            {report.lot.domain_trust_details?.domain && (
              <span className="font-normal text-slate-600">
                {" "}
                ({report.lot.domain_trust_details.domain})
              </span>
            )}
          </div>
          {report.lot.domain_trust_details?.warnings?.map((w, idx) => (
            <p key={idx}>• {w}</p>
          ))}
          {report.lot.domain_trust_details?.recommendations?.map((r, idx) => (
            <p key={idx} className="text-slate-600">
              Recomendação: {r}
            </p>
          ))}
        </div>
      </div>

      {/* Painel "O que não sabemos" */}
      <div className="bg-amber-50/70 rounded-xl border border-amber-300 p-5 space-y-3">
        <div className="flex items-center gap-2 font-bold text-amber-950">
          <HelpCircle className="h-5 w-5 text-amber-700" />
          <span>Painel &quot;O que não sabemos&quot; ({report.missing_info_panel.length} lacuna(s))</span>
        </div>
        {report.missing_info_panel.length === 0 ? (
          <p className="text-xs text-emerald-800">
            Nenhuma lacuna crítica detectada nos documentos enviados.
          </p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {report.missing_info_panel.map((item) => (
              <div
                key={item.id}
                className="bg-white rounded-lg border border-amber-200 p-3 text-xs space-y-1"
              >
                <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                  {item.severity === "high" ? (
                    <AlertOctagon className="h-4 w-4 text-red-600 shrink-0" />
                  ) : (
                    <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
                  )}
                  <span>{item.title}</span>
                </div>
                <p className="text-slate-600">{item.description}</p>
                <p className="text-indigo-700 font-medium">Ação: {item.recommended_action}</p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Split View Auditável: Achados + Inspetor de Página */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 bg-white rounded-xl border border-slate-200 overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-200 font-semibold text-sm text-slate-900 flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            Riscos e Condições Extraídos com Citação Verificada
          </div>
          <div className="divide-y divide-slate-100">
            {report.findings.map((f) => {
              const badge = STATUS_STYLE[f.verification_status] || STATUS_STYLE.NOT_FOUND;
              const isSelected = selectedFinding?.id === f.id;
              return (
                <div
                  key={f.id}
                  onClick={() => setSelectedFinding(f)}
                  className={`p-4 cursor-pointer transition space-y-2 ${
                    isSelected ? "bg-indigo-50/50" : "hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-xs text-slate-500">{f.label}</div>
                      <div className="text-sm font-semibold text-slate-900 mt-0.5">
                        {f.normalized_value}
                      </div>
                    </div>
                    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full shrink-0 ${badge.cls}`}>
                      {badge.label}
                    </span>
                  </div>

                  {f.quote_exact && (
                    <blockquote className="text-xs text-slate-700 bg-slate-50 border-l-2 border-indigo-400 pl-2.5 py-1.5 rounded-r">
                      &ldquo;{f.quote_exact}&rdquo;
                      <div className="mt-1 text-[11px] text-indigo-700 font-medium">
                        {f.page_number ? `Página ${f.page_number}` : "Página n/i"}
                        {f.clause_ref ? ` • ${f.clause_ref}` : ""}
                        {f.match_score ? ` • Match ${f.match_score}%` : ""}
                      </div>
                    </blockquote>
                  )}

                  {f.verification_status === "CONFLICT_NEEDS_REVIEW" && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] bg-orange-50 border border-orange-200 rounded p-2">
                      <div>
                        <strong>Leitura A:</strong> {String(f.model_a_payload?.value ?? "—")} (
                        {String(f.model_a_payload?.model ?? "")})
                      </div>
                      <div>
                        <strong>Leitura B:</strong> {String(f.model_b_payload?.value ?? "—")} (
                        {String(f.model_b_payload?.model ?? "")})
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Inspetor da Página Citada (Texto Verificado ou PDF Original Nativo) */}
        <div className="lg:col-span-5 bg-white rounded-xl border border-slate-200 overflow-hidden flex flex-col max-h-[760px] print-expand">
          <div className="px-4 py-3 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2 bg-slate-50">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-800">
              <FileText className="h-4 w-4 text-indigo-600" />
              <span>
                {currentPageObj
                  ? `${currentPageObj.docName} — Pág. ${currentPageObj.localPage}`
                  : "Visualizador de Citação"}
              </span>
            </div>
            {!readOnly && !report.anonymized_lgpd && report.documents.length > 0 && (
              <div className="no-print flex items-center gap-1 bg-slate-200/70 p-0.5 rounded-md text-[11px]">
                <button
                  type="button"
                  onClick={() => setViewerMode("text")}
                  className={`px-2 py-0.5 rounded font-medium ${
                    viewerMode === "text" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
                  }`}
                >
                  Texto Destacado
                </button>
                <button
                  type="button"
                  onClick={() => setViewerMode("pdf")}
                  className={`px-2 py-0.5 rounded font-medium ${
                    viewerMode === "pdf" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
                  }`}
                >
                  PDF Original
                </button>
              </div>
            )}
          </div>
          {!readOnly && viewerMode === "pdf" && report.documents.length > 1 && (
            <div className="no-print px-4 py-2 border-b border-slate-100 bg-slate-50/50 text-xs flex items-center gap-2">
              <span className="text-slate-500">Documento:</span>
              <select
                value={activeDocId}
                onChange={(e) => setSelectedDocId(e.target.value)}
                className="px-2 py-1 text-xs border border-slate-300 rounded bg-white"
              >
                {report.documents.map((d) => (
                  <option key={d.id} value={d.id}>
                    [{d.doc_type.toUpperCase()}] {d.filename}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="p-4 overflow-y-auto flex-1 print-expand">
            {report.anonymized_lgpd ? (
              <p className="text-xs text-slate-500">
                Texto integral das páginas e PDF original ocultados neste link compartilhado por proteção LGPD.
              </p>
            ) : viewerMode === "pdf" && !readOnly ? (
              pdfLoading ? (
                <p className="text-xs text-slate-500">Carregando PDF privado...</p>
              ) : pdfBlobUrl ? (
                <iframe
                  key={`${activeDocId}-${activePdfPage}`}
                  src={`${pdfBlobUrl}#page=${activePdfPage}`}
                  title="Visualizador nativo do PDF original"
                  className="w-full h-[640px] border border-slate-200 rounded-lg"
                />
              ) : (
                <p className="text-xs text-slate-500">
                  Não foi possível renderizar o PDF nativo neste navegador. Use a aba &quot;Texto Destacado&quot;.
                </p>
              )
            ) : currentPageObj ? (
              renderHighlightedPageText(currentPageObj.text, selectedFinding?.quote_exact || null)
            ) : (
              <p className="text-xs text-slate-500">
                Clique em um achado à esquerda para inspecionar a página literal do documento.
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Processos Judiciais (DataJud / CNJ) */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
        <div className="flex items-center gap-2 font-semibold text-slate-900">
          <Gavel className="h-5 w-5 text-indigo-600" />
          <span>Processos Judiciais Consultados (DataJud / CNJ)</span>
        </div>
        {report.judicial_processes.length === 0 ? (
          <p className="text-xs text-slate-500">
            Nenhum número de processo no padrão CNJ foi identificado nos documentos enviados.
          </p>
        ) : (
          <div className="space-y-3">
            {report.judicial_processes.map((proc) => (
              <div key={proc.id} className="border border-slate-200 rounded-lg p-3.5 text-xs space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-slate-900">{proc.cnj_number}</span>
                  <div className="flex items-center gap-2">
                    {proc.tribunal && (
                      <span className="px-2 py-0.5 bg-slate-100 rounded font-medium">
                        {proc.tribunal}
                      </span>
                    )}
                    <span className="px-2 py-0.5 bg-indigo-50 text-indigo-700 rounded uppercase font-semibold">
                      {proc.status}
                    </span>
                  </div>
                </div>
                {proc.classe && (
                  <div>
                    <strong>Classe:</strong> {proc.classe} • <strong>Órgão:</strong>{" "}
                    {proc.orgao_julgador || "—"}
                  </div>
                )}
                {proc.source_note && <p className="text-slate-600">{proc.source_note}</p>}
                {proc.movements.length > 0 && (
                  <div className="pt-1">
                    <div className="font-semibold text-slate-700 mb-1">Últimas movimentações:</div>
                    <ul className="list-disc pl-4 space-y-0.5 text-slate-600">
                      {proc.movements.slice(0, 5).map((m, i) => (
                        <li key={i}>
                          {m.data_hora ? formatDateTimeBR(m.data_hora) : "—"} — {m.nome}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Motor Financeiro Determinístico (Zero IA) */}
      {displayedScenario && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center gap-2 font-semibold text-slate-900">
              <Calculator className="h-5 w-5 text-indigo-600" />
              <span>Simulador Financeiro Determinístico (Cálculo 100% por Código)</span>
            </div>
            <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-lg text-xs">
              {scenarios.map((sc) => (
                <button
                  key={sc.scenario_name}
                  onClick={() => selectScenarioTab(sc.scenario_name)}
                  className={`px-3 py-1 rounded-md font-medium transition ${
                    activeScenarioName === sc.scenario_name
                      ? "bg-white shadow text-slate-900"
                      : "text-slate-600"
                  }`}
                >
                  {sc.scenario_name === "base_fast"
                    ? "Desocupação Rápida"
                    : sc.scenario_name === "conservative_slow"
                      ? "Desocupação Demorada"
                      : "Personalizado"}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            {/* Parâmetros Editáveis */}
            <div className="lg:col-span-5 space-y-3 border border-slate-200 rounded-lg p-4 bg-slate-50/50">
              <div className="text-xs font-semibold text-slate-800">
                Parâmetros Editáveis (alíquotas variam por município e edital)
              </div>
              <div className="grid grid-cols-2 gap-2.5 text-xs">
                {[
                  ["bid_amount", "Lance (R$)"],
                  ["auctioneer_commission_pct", "Comissão (%)"],
                  ["itbi_pct", "ITBI (%)"],
                  ["registry_and_deed_cost", "Registro/Escritura (R$)"],
                  ["condo_debt", "Dívida Condomínio (R$)"],
                  ["iptu_debt", "Dívida IPTU (R$)"],
                  ["eviction_cost", "Desocupação (R$)"],
                  ["renovation_cost", "Reforma (R$)"],
                  ["holding_months", "Tempo parado (meses)"],
                  ["monthly_condo", "Condomínio mensal (R$)"],
                  ["market_value_min", "Mercado Mín (R$)"],
                  ["market_value_base", "Mercado Base (R$)"],
                  ["market_value_max", "Mercado Máx (R$)"],
                ].map(([key, label]) => (
                  <div key={key}>
                    <label className="block text-[11px] text-slate-600 mb-0.5">{label}</label>
                    <input
                      type="number"
                      step="0.01"
                      disabled={readOnly}
                      value={simInputs[key] ?? ""}
                      onChange={(e) =>
                        setSimInputs((prev) => ({ ...prev, [key]: e.target.value }))
                      }
                      className="w-full px-2 py-1 text-xs bg-white border border-slate-300 rounded"
                    />
                  </div>
                ))}
              </div>
              {simError && <p className="text-xs text-red-600">{simError}</p>}
              {!readOnly && (
                <button
                  onClick={handleRecalculate}
                  disabled={simLoading}
                  className="w-full py-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium rounded-lg"
                >
                  {simLoading ? "Recalculando..." : "Recalcular Cenário Personalizado"}
                </button>
              )}
            </div>

            {/* Resultados Determinísticos */}
            <div className="lg:col-span-7 space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-200">
                  <div className="text-xs text-slate-500">Custo Total de Caixa</div>
                  <div className="text-xl font-bold text-slate-900 mt-0.5">
                    {formatBRL(displayedScenario.outputs.total_cash_cost)}
                  </div>
                </div>
                <div className="p-3.5 rounded-lg bg-slate-50 border border-slate-200">
                  <div className="text-xs text-slate-500">Custo Econômico (+ Oportunidade)</div>
                  <div className="text-xl font-bold text-slate-900 mt-0.5">
                    {formatBRL(displayedScenario.outputs.total_economic_cost)}
                  </div>
                </div>
              </div>

              <div className="text-xs text-slate-500">
                <strong>Fonte da faixa de mercado:</strong>{" "}
                {displayedScenario.outputs.market_value_source}
              </div>

              <div className="overflow-x-auto border border-slate-200 rounded-lg">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                    <tr>
                      <th className="py-2 px-3">Faixa de Mercado</th>
                      <th className="py-2 px-3">Preço de Venda</th>
                      <th className="py-2 px-3">Lucro Líquido Est.</th>
                      <th className="py-2 px-3">ROI (%)</th>
                      <th className="py-2 px-3">ROI Anualizado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(["min", "base", "max"] as const).map((band) => {
                      const row = displayedScenario.outputs.returns_by_market_band[band];
                      const positive = Number(row.net_profit) >= 0;
                      return (
                        <tr key={band}>
                          <td className="py-2 px-3 font-semibold uppercase">{band}</td>
                          <td className="py-2 px-3">{formatBRL(row.sale_price)}</td>
                          <td
                            className={`py-2 px-3 font-semibold ${
                              positive ? "text-emerald-700" : "text-red-700"
                            }`}
                          >
                            {formatBRL(row.net_profit)}
                          </td>
                          <td className="py-2 px-3 font-semibold">{row.roi_pct}%</td>
                          <td className="py-2 px-3">{row.annualized_roi_pct}% a.a.</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
