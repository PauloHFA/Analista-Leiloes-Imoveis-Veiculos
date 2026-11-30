"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  FileText,
  FileUp,
  Play,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { AppHeader } from "@/components/AppShell";
import { apiFetch, formatDateTimeBR, getAuthToken } from "@/lib/api";
import type { UserMeResponse } from "@/lib/types";

interface LotDetailResponse {
  lot: {
    id: string;
    title: string;
    uf: string | null;
    city: string | null;
    source_type: string;
    auction_url: string | null;
    auctioneer_name: string | null;
    auctioneer_registry: string | null;
    domain_trust_status: string;
    domain_trust_details: { warnings?: string[]; recommendations?: string[] } | null;
    collected_at: string | null;
    created_at: string;
  };
  documents: Array<{
    id: string;
    doc_type: string;
    filename: string;
    sha256: string;
    file_size_bytes: number;
    page_count: number;
    ocr_used: boolean;
    low_text_pages: number[];
    retention_until: string | null;
    created_at: string;
  }>;
  analysis_runs: Array<{
    id: string;
    status: string;
    dual_read_mode: string;
    model_a: string | null;
    model_b: string | null;
    risk_score: number | null;
    risk_level: string | null;
    total_tokens: number;
    estimated_cost_usd: string;
    started_at: string;
    completed_at: string | null;
  }>;
}

export default function LotDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [me, setMe] = useState<UserMeResponse | null>(null);
  const [detail, setDetail] = useState<LotDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Upload de documento
  const [docType, setDocType] = useState<"edital" | "matricula" | "outros">("edital");
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);

  // Disparo de análise
  const [bidOverride, setBidOverride] = useState("");
  const [appraisalOverride, setAppraisalOverride] = useState("");
  const [analyzing, setAnalyzing] = useState(false);

  const loadDetail = useCallback(async () => {
    if (!getAuthToken()) {
      router.replace("/login");
      return;
    }
    if (!params?.id) return;
    setLoading(true);
    setError(null);
    try {
      const [meData, lotData] = await Promise.all([
        apiFetch<UserMeResponse>("/auth/me"),
        apiFetch<LotDetailResponse>(`/lots/${params.id}`),
      ]);
      setMe(meData);
      setDetail(lotData);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao carregar lote.");
    } finally {
      setLoading(false);
    }
  }, [params?.id, router]);

  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  async function handleUpload(e: FormEvent) {
    e.preventDefault();
    if (!file || !params?.id) return;
    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      const form = new FormData();
      form.append("doc_type", docType);
      form.append("file", file);
      const res = await apiFetch<{
        filename: string;
        page_count: number;
        ocr_used: boolean;
        low_text_pages: number[];
      }>(`/lots/${params.id}/documents`, {
        method: "POST",
        body: form,
      });
      setFile(null);
      setNotice(
        `Documento '${res.filename}' enviado (${res.page_count} pág.${res.ocr_used ? ", OCR Vision aplicado" : ""}).`
      );
      await loadDetail();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro no upload do PDF.");
    } finally {
      setUploading(false);
    }
  }

  async function handleDeleteDoc(docId: string, filename: string) {
    if (!params?.id) return;
    const ok = window.confirm(
      `Excluir definitivamente '${filename}' do banco e do storage privado (LGPD)? Esta ação não pode ser desfeita.`
    );
    if (!ok) return;
    setError(null);
    try {
      await apiFetch(`/lots/${params.id}/documents/${docId}`, { method: "DELETE" });
      setNotice(`Documento '${filename}' excluído definitivamente (trilha LGPD registrada).`);
      await loadDetail();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao excluir documento.");
    }
  }

  async function handleRunAnalysis() {
    if (!params?.id) return;
    setAnalyzing(true);
    setError(null);
    try {
      const res = await apiFetch<{ analysis: { id: string } }>(
        `/lots/${params.id}/analyze`,
        {
          method: "POST",
          body: JSON.stringify({
            override_bid_amount: bidOverride ? Number(bidOverride) : null,
            override_appraisal_value: appraisalOverride ? Number(appraisalOverride) : null,
            async_mode: true,
          }),
        }
      );
      router.push(`/analysis/${res.analysis.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Falha ao iniciar análise.");
      setAnalyzing(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <AppHeader orgName={me?.organization.name} planTier={me?.organization.plan_tier} />
      <main className="max-w-6xl mx-auto px-4 sm:px-6 py-6 space-y-6">
        <Link
          href="/dashboard"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Voltar para Meus Lotes
        </Link>

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700">
            {error}
          </div>
        )}
        {notice && (
          <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-sm text-emerald-800">
            {notice}
          </div>
        )}

        {loading || !detail ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando lote...</div>
        ) : (
          <>
            {/* Cabeçalho do Lote */}
            <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 text-xs text-slate-500">
                    <span className="uppercase font-semibold bg-indigo-50 text-indigo-700 px-2 py-0.5 rounded">
                      {detail.lot.source_type}
                    </span>
                    <span>
                      {detail.lot.city || "Cidade n/i"}
                      {detail.lot.uf ? `/${detail.lot.uf}` : ""}
                    </span>
                    <span>• Coletado: {formatDateTimeBR(detail.lot.collected_at)}</span>
                  </div>
                  <h1 className="mt-1 text-2xl font-bold text-slate-900">{detail.lot.title}</h1>
                </div>

                {detail.lot.domain_trust_status === "verified_official" ? (
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200">
                    <ShieldCheck className="h-4 w-4" /> Domínio oficial verificado
                  </span>
                ) : detail.lot.domain_trust_status === "suspicious" ? (
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full bg-red-50 text-red-800 border border-red-200">
                    <ShieldAlert className="h-4 w-4" /> Domínio suspeito
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1 rounded-full bg-slate-100 text-slate-700">
                    Domínio: {detail.lot.domain_trust_status}
                  </span>
                )}
              </div>

              {detail.lot.auction_url && (
                <a
                  href={detail.lot.auction_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-indigo-600 hover:underline break-all"
                >
                  {detail.lot.auction_url}
                </a>
              )}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
              {/* Documentos Privados (LGPD) */}
              <div className="lg:col-span-7 bg-white rounded-xl border border-slate-200 p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="font-semibold text-sm text-slate-900 flex items-center gap-2">
                    <FileText className="h-4 w-4 text-indigo-600" />
                    Documentos Privados do Lote ({detail.documents.length})
                  </h2>
                  <span className="text-[11px] text-slate-500">Storage isolado + exclusão LGPD</span>
                </div>

                {detail.documents.length === 0 ? (
                  <p className="text-xs text-slate-500 bg-slate-50 border border-dashed border-slate-300 rounded-lg p-4">
                    Nenhum PDF anexado ainda. Envie abaixo o Edital (obrigatório) e a Matrícula do
                    imóvel (recomendado) para rodar a auditoria verificável.
                  </p>
                ) : (
                  <div className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
                    {detail.documents.map((doc) => (
                      <div key={doc.id} className="p-3 flex items-center justify-between gap-3 text-xs">
                        <div>
                          <div className="font-medium text-slate-900 flex items-center gap-2">
                            <span className="uppercase text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                              {doc.doc_type}
                            </span>
                            <span>{doc.filename}</span>
                          </div>
                          <div className="text-slate-500 mt-0.5 flex flex-wrap items-center gap-2">
                            <span>{doc.page_count} pág.</span>
                            <span>• {(doc.file_size_bytes / 1024).toFixed(0)} KB</span>
                            {doc.ocr_used && (
                              <span className="text-teal-700 font-medium">• OCR Vision aplicado</span>
                            )}
                            {doc.low_text_pages.length > 0 && (
                              <span className="text-amber-700 inline-flex items-center gap-1">
                                <AlertTriangle className="h-3 w-3" />
                                Pág. baixo texto: {doc.low_text_pages.join(", ")}
                              </span>
                            )}
                            {doc.retention_until && (
                              <span>• Retenção até {formatDateTimeBR(doc.retention_until)}</span>
                            )}
                          </div>
                        </div>
                        <button
                          onClick={() => handleDeleteDoc(doc.id, doc.filename)}
                          className="p-1.5 text-slate-400 hover:text-red-600 hover:bg-red-50 rounded"
                          title="Excluir documento definitivamente (LGPD)"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <form
                  onSubmit={handleUpload}
                  className="pt-3 border-t border-slate-100 space-y-3"
                >
                  <div className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
                    <FileUp className="h-4 w-4 text-indigo-600" />
                    Anexar novo PDF (Edital ou Matrícula)
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <select
                      value={docType}
                      onChange={(e) =>
                        setDocType(e.target.value as "edital" | "matricula" | "outros")
                      }
                      className="px-3 py-2 text-xs border border-slate-300 rounded-lg bg-white"
                    >
                      <option value="edital">Edital</option>
                      <option value="matricula">Matrícula do Imóvel</option>
                      <option value="outros">Outros anexos</option>
                    </select>
                    <input
                      type="file"
                      accept="application/pdf"
                      required
                      onChange={(e) => setFile(e.target.files?.[0] || null)}
                      className="sm:col-span-2 text-xs text-slate-600 file:mr-2 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:bg-indigo-50 file:text-indigo-700 file:font-medium"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={uploading || !file}
                    className="px-4 py-2 text-xs font-medium bg-slate-900 hover:bg-slate-800 disabled:opacity-50 text-white rounded-lg"
                  >
                    {uploading ? "Processando PDF / OCR..." : "Enviar PDF para o Lote"}
                  </button>
                </form>
              </div>

              {/* Executar Análise & Histórico */}
              <div className="lg:col-span-5 space-y-4">
                <div className="bg-white rounded-xl border border-indigo-200 p-5 space-y-3">
                  <h2 className="font-semibold text-sm text-slate-900 flex items-center gap-2">
                    <Play className="h-4 w-4 text-indigo-600" />
                    Executar Análise Verificável (Assíncrona)
                  </h2>
                  <p className="text-xs text-slate-600">
                    Executa dupla leitura independente (Gemini + OpenAI), verificador de citações,
                    consulta DataJud e cálculo financeiro determinístico em segundo plano.
                  </p>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block text-[11px] text-slate-600 mb-0.5">
                        Lance estimado (R$, opcional)
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        value={bidOverride}
                        onChange={(e) => setBidOverride(e.target.value)}
                        className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] text-slate-600 mb-0.5">
                        Mercado base (R$, opcional)
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        value={appraisalOverride}
                        onChange={(e) => setAppraisalOverride(e.target.value)}
                        className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg"
                      />
                    </div>
                  </div>
                  <button
                    onClick={handleRunAnalysis}
                    disabled={analyzing || detail.documents.length === 0}
                    className="w-full py-2.5 text-sm font-medium bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg"
                  >
                    {analyzing ? "Enfileirando análise..." : "Iniciar Nova Análise"}
                  </button>
                </div>

                <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
                  <h3 className="font-semibold text-sm text-slate-900">
                    Histórico de Execuções ({detail.analysis_runs.length})
                  </h3>
                  {detail.analysis_runs.length === 0 ? (
                    <p className="text-xs text-slate-500">Nenhuma análise executada ainda.</p>
                  ) : (
                    <div className="divide-y divide-slate-100">
                      {detail.analysis_runs.map((run) => (
                        <div key={run.id} className="py-2.5 flex items-center justify-between text-xs">
                          <div>
                            <div className="font-medium text-slate-900">
                              {run.status === "completed"
                                ? `Risco ${run.risk_level?.toUpperCase()} (${run.risk_score}/100)`
                                : `Status: ${run.status}`}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              {formatDateTimeBR(run.started_at)} • {run.total_tokens} tokens
                            </div>
                          </div>
                          <Link
                            href={`/analysis/${run.id}`}
                            className="inline-flex items-center gap-1 text-indigo-600 hover:text-indigo-800 font-medium"
                          >
                            Abrir
                            <ArrowRight className="h-3.5 w-3.5" />
                          </Link>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
