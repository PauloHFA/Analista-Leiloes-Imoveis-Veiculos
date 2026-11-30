"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileUp,
  GitCompare,
  Plus,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { AppHeader } from "@/components/AppShell";
import { apiFetch, formatDateTimeBR, getAuthToken } from "@/lib/api";
import type { LotSummary, UserMeResponse } from "@/lib/types";

const RISK_BADGE: Record<string, string> = {
  baixo: "bg-emerald-100 text-emerald-800",
  moderado: "bg-amber-100 text-amber-800",
  alto: "bg-orange-100 text-orange-800",
  critico: "bg-red-100 text-red-800",
};

export default function DashboardPage() {
  const router = useRouter();
  const [me, setMe] = useState<UserMeResponse | null>(null);
  const [lots, setLots] = useState<LotSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Form Novo Lote + Upload + Análise
  const [showCreate, setShowCreate] = useState(false);
  const [title, setTitle] = useState("");
  const [uf, setUf] = useState("SP");
  const [city, setCity] = useState("");
  const [auctionUrl, setAuctionUrl] = useState("");
  const [auctioneerName, setAuctioneerName] = useState("");
  const [editalFile, setEditalFile] = useState<File | null>(null);
  const [matriculaFile, setMatriculaFile] = useState<File | null>(null);
  const [bidOverride, setBidOverride] = useState("");
  const [appraisalOverride, setAppraisalOverride] = useState("");
  const [submitting, setSubmitting] = useState(false);

  // Comparação lado a lado
  const [selectedCompare, setSelectedCompare] = useState<string[]>([]);
  const [compareResult, setCompareResult] = useState<Array<Record<string, unknown>> | null>(null);

  const loadData = useCallback(async () => {
    if (!getAuthToken()) {
      router.replace("/login");
      return;
    }
    try {
      const [meData, lotsData] = await Promise.all([
        apiFetch<UserMeResponse>("/auth/me"),
        apiFetch<{ lots: LotSummary[] }>("/lots"),
      ]);
      setMe(meData);
      setLots(lotsData.lots);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao carregar workspace.");
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleCreateAndAnalyze(e: FormEvent) {
    e.preventDefault();
    if (!editalFile) {
      setError("Anexe pelo menos o PDF do edital para rodar a análise verificável.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const created = await apiFetch<{ id: string }>("/lots", {
        method: "POST",
        body: JSON.stringify({
          title,
          uf: uf || null,
          city: city || null,
          auction_url: auctionUrl || null,
          auctioneer_name: auctioneerName || null,
        }),
      });

      const editalForm = new FormData();
      editalForm.append("doc_type", "edital");
      editalForm.append("file", editalFile);
      await apiFetch(`/lots/${created.id}/documents`, {
        method: "POST",
        body: editalForm,
      });

      if (matriculaFile) {
        const matForm = new FormData();
        matForm.append("doc_type", "matricula");
        matForm.append("file", matriculaFile);
        await apiFetch(`/lots/${created.id}/documents`, {
          method: "POST",
          body: matForm,
        });
      }

      const report = await apiFetch<{ analysis: { id: string } }>(
        `/lots/${created.id}/analyze`,
        {
          method: "POST",
          body: JSON.stringify({
            override_bid_amount: bidOverride ? Number(bidOverride) : null,
            override_appraisal_value: appraisalOverride ? Number(appraisalOverride) : null,
            async_mode: true,
          }),
        }
      );

      router.push(`/analysis/${report.analysis.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao analisar lote.");
      setSubmitting(false);
    }
  }

  function toggleCompare(lotId: string) {
    setSelectedCompare((prev) =>
      prev.includes(lotId)
        ? prev.filter((id) => id !== lotId)
        : prev.length < 4
          ? [...prev, lotId]
          : prev
    );
  }

  async function runCompare() {
    if (selectedCompare.length < 2) return;
    try {
      const res = await apiFetch<{ comparisons: Array<Record<string, unknown>> }>(
        `/lots/compare?lot_ids=${selectedCompare.join(",")}`
      );
      setCompareResult(res.comparisons);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao comparar lotes.");
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <AppHeader
        orgName={me?.organization.name}
        planTier={me?.organization.plan_tier}
        usageText={
          me
            ? `${me.usage_this_month.analyses_used}/${me.usage_this_month.analyses_limit} análises no mês`
            : undefined
        }
      />

      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">Painel de Análises</h1>
            <p className="text-sm text-slate-600">
              Suba editais e matrículas em PDF ou importe oportunidades oficiais da Caixa.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {selectedCompare.length >= 2 && (
              <button
                onClick={runCompare}
                className="px-3.5 py-2 text-sm font-medium bg-white border border-slate-300 rounded-lg hover:bg-slate-50 flex items-center gap-1.5"
              >
                <GitCompare className="h-4 w-4 text-indigo-600" />
                Comparar ({selectedCompare.length})
              </button>
            )}
            <button
              onClick={() => setShowCreate((v) => !v)}
              className="px-4 py-2 text-sm font-medium bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg flex items-center gap-1.5"
            >
              <Plus className="h-4 w-4" />
              Analisar PDF Manual
            </button>
          </div>
        </div>

        {/* KPIs SaaS */}
        {me && (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="bg-white p-4 rounded-xl border border-slate-200">
              <div className="text-xs text-slate-500">Cota mensal do workspace</div>
              <div className="mt-1 text-2xl font-bold text-slate-900">
                {me.usage_this_month.analyses_used} / {me.usage_this_month.analyses_limit}
              </div>
              <div className="text-xs text-slate-500 mt-1">
                Plano <span className="uppercase font-semibold">{me.organization.plan_tier}</span>
              </div>
            </div>
            <div className="bg-white p-4 rounded-xl border border-slate-200">
              <div className="text-xs text-slate-500">Lotes privados no workspace</div>
              <div className="mt-1 text-2xl font-bold text-slate-900">{lots.length}</div>
              <div className="text-xs text-slate-500 mt-1">
                Retenção LGPD: {me.organization.data_retention_days} dias
              </div>
            </div>
            <div className="bg-white p-4 rounded-xl border border-slate-200">
              <div className="text-xs text-slate-500">Consumo de tokens (mês)</div>
              <div className="mt-1 text-2xl font-bold text-slate-900">
                {me.usage_this_month.total_tokens.toLocaleString("pt-BR")}
              </div>
              <div className="text-xs text-slate-500 mt-1">
                Custo est.: US$ {Number(me.usage_this_month.estimated_cost_usd).toFixed(4)}
              </div>
            </div>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700">
            {error}
          </div>
        )}

        {/* Formulário de Upload & Análise Manual */}
        {showCreate && (
          <form
            onSubmit={handleCreateAndAnalyze}
            className="bg-white p-6 rounded-xl border border-indigo-200 shadow-sm space-y-4"
          >
            <div className="flex items-center gap-2 font-semibold text-slate-900">
              <FileUp className="h-5 w-5 text-indigo-600" />
              <span>Novo Lote — Upload Privado de Edital e Matrícula</span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="md:col-span-2">
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Identificação do imóvel / lote *
                </label>
                <input
                  required
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Ex.: Apto 72m² Pinheiros — Edital Caixa 004/2026"
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">UF</label>
                  <input
                    maxLength={2}
                    value={uf}
                    onChange={(e) => setUf(e.target.value.toUpperCase())}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg uppercase"
                  />
                </div>
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-700 mb-1">Cidade</label>
                  <input
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    placeholder="São Paulo"
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                  />
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  URL oficial do leilão (checagem anti-fraude)
                </label>
                <input
                  type="url"
                  value={auctionUrl}
                  onChange={(e) => setAuctionUrl(e.target.value)}
                  placeholder="https://venda-imoveis.caixa.gov.br/..."
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Leiloeiro (opcional)
                </label>
                <input
                  value={auctioneerName}
                  onChange={(e) => setAuctioneerName(e.target.value)}
                  placeholder="Nome do leiloeiro oficial"
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  PDF do Edital *
                </label>
                <input
                  type="file"
                  accept="application/pdf"
                  required
                  onChange={(e) => setEditalFile(e.target.files?.[0] || null)}
                  className="block w-full text-xs text-slate-600 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:bg-indigo-50 file:text-indigo-700 file:font-medium"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  PDF da Matrícula (recomendado — ausência entra em &quot;O que não sabemos&quot;)
                </label>
                <input
                  type="file"
                  accept="application/pdf"
                  onChange={(e) => setMatriculaFile(e.target.files?.[0] || null)}
                  className="block w-full text-xs text-slate-600 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:bg-slate-100 file:text-slate-700 file:font-medium"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Lance estimado (R$, opcional)
                </label>
                <input
                  type="number"
                  step="0.01"
                  value={bidOverride}
                  onChange={(e) => setBidOverride(e.target.value)}
                  placeholder="Ex.: 220000"
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Avaliação / Valor de mercado base (R$, opcional)
                </label>
                <input
                  type="number"
                  step="0.01"
                  value={appraisalOverride}
                  onChange={(e) => setAppraisalOverride(e.target.value)}
                  placeholder="Ex.: 360000"
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="px-4 py-2 text-sm text-slate-600 hover:bg-slate-100 rounded-lg"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="px-5 py-2 text-sm font-medium bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white rounded-lg"
              >
                {submitting ? "Executando leitura verificável..." : "Enviar e Analisar Agora"}
              </button>
            </div>
          </form>
        )}

        {/* Comparação lado a lado */}
        {compareResult && (
          <div className="bg-white p-5 rounded-xl border border-indigo-200 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-slate-900">Comparação Lado a Lado</h2>
              <button
                onClick={() => setCompareResult(null)}
                className="text-xs text-slate-500 hover:text-slate-900"
              >
                Fechar
              </button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-4">Lote</th>
                    <th className="py-2 pr-4">Risco</th>
                    <th className="py-2 pr-4">Lacunas</th>
                    <th className="py-2 pr-4">Custo Caixa (Base)</th>
                    <th className="py-2 pr-4">ROI Base (%)</th>
                  </tr>
                </thead>
                <tbody>
                  {compareResult.map((row) => {
                    const fin = (row.base_financial || {}) as Record<string, string>;
                    return (
                      <tr key={String(row.lot_id)} className="border-b border-slate-100">
                        <td className="py-2 pr-4 font-medium text-slate-900">{String(row.title)}</td>
                        <td className="py-2 pr-4 uppercase">{String(row.risk_level ?? "—")} ({String(row.risk_score ?? "—")})</td>
                        <td className="py-2 pr-4">{String(row.missing_info_count ?? 0)}</td>
                        <td className="py-2 pr-4">R$ {fin.total_cash_cost ?? "—"}</td>
                        <td className="py-2 pr-4 font-semibold">{fin.base_roi_pct ? `${fin.base_roi_pct}%` : "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Lista de Lotes */}
        <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
            <h2 className="font-semibold text-sm text-slate-900">Lotes no Workspace</h2>
            <Link
              href="/caixa"
              className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              Explorar catálogo oficial da Caixa →
            </Link>
          </div>

          {loading ? (
            <div className="p-8 text-center text-sm text-slate-500">Carregando lotes...</div>
          ) : lots.length === 0 ? (
            <div className="p-10 text-center space-y-2">
              <p className="text-sm font-medium text-slate-700">Nenhum lote analisado ainda.</p>
              <p className="text-xs text-slate-500">
                Clique em &quot;Analisar PDF Manual&quot; acima ou importe um imóvel da aba Imóveis Caixa.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {lots.map((lot) => (
                <div
                  key={lot.id}
                  className="px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50"
                >
                  <div className="flex items-start gap-3">
                    <input
                      type="checkbox"
                      checked={selectedCompare.includes(lot.id)}
                      onChange={() => toggleCompare(lot.id)}
                      className="mt-1 rounded border-slate-300"
                      title="Selecionar para comparar"
                    />
                    <div>
                      <Link
                        href={`/lots/${lot.id}`}
                        className="font-medium text-sm text-slate-900 hover:text-indigo-700 hover:underline"
                      >
                        {lot.title}
                      </Link>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        <span>
                          {lot.city || "Cidade n/i"}
                          {lot.uf ? `/${lot.uf}` : ""}
                        </span>
                        <span>• {lot.documents_count} PDF(s)</span>
                        {!lot.has_matricula && (
                          <span className="inline-flex items-center gap-1 text-amber-700 bg-amber-50 px-2 py-0.5 rounded-full">
                            <AlertTriangle className="h-3 w-3" /> Sem matrícula
                          </span>
                        )}
                        {lot.domain_trust_status === "verified_official" && (
                          <span className="inline-flex items-center gap-1 text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full">
                            <ShieldCheck className="h-3 w-3" /> Domínio oficial
                          </span>
                        )}
                        {lot.domain_trust_status === "suspicious" && (
                          <span className="inline-flex items-center gap-1 text-red-700 bg-red-50 px-2 py-0.5 rounded-full font-semibold">
                            <ShieldAlert className="h-3 w-3" /> Domínio suspeito
                          </span>
                        )}
                        <span>• {formatDateTimeBR(lot.created_at)}</span>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    {lot.latest_analysis ? (
                      <>
                        {lot.latest_analysis.risk_level && (
                          <span
                            className={`text-xs font-semibold px-2.5 py-1 rounded-full uppercase ${
                              RISK_BADGE[lot.latest_analysis.risk_level] || "bg-slate-100 text-slate-700"
                            }`}
                          >
                            Risco {lot.latest_analysis.risk_level} ({lot.latest_analysis.risk_score})
                          </span>
                        )}
                        <Link
                          href={`/analysis/${lot.latest_analysis.id}`}
                          className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-800 px-3 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50/50"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Ver Relatório
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Link>
                      </>
                    ) : (
                      <Link
                        href={`/lots/${lot.id}`}
                        className="inline-flex items-center gap-1 text-xs font-medium text-slate-700 hover:text-indigo-700 px-3 py-1.5 rounded-lg border border-slate-300 bg-white"
                      >
                        Gerenciar PDFs
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
