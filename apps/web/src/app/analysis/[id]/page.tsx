"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, FolderOpen, Loader2 } from "lucide-react";
import { AppHeader } from "@/components/AppShell";
import { AuditReportView } from "@/components/AuditReportView";
import { apiFetch, getAuthToken } from "@/lib/api";
import type { FullReportDTO, UserMeResponse } from "@/lib/types";

export default function AnalysisReportPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [me, setMe] = useState<UserMeResponse | null>(null);
  const [report, setReport] = useState<FullReportDTO | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!getAuthToken()) {
      router.replace("/login");
      return;
    }
    if (!params?.id) return;

    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;

    async function fetchState(initial: boolean) {
      try {
        if (initial) {
          const [meData, reportData] = await Promise.all([
            apiFetch<UserMeResponse>("/auth/me"),
            apiFetch<FullReportDTO>(`/analysis/${params.id}`),
          ]);
          if (cancelled) return;
          setMe(meData);
          setReport(reportData);
          if (reportData.analysis.status === "queued" || reportData.analysis.status === "processing") {
            timer = setTimeout(() => fetchState(false), 2000);
          }
        } else {
          const reportData = await apiFetch<FullReportDTO>(`/analysis/${params.id}`);
          if (cancelled) return;
          setReport(reportData);
          if (reportData.analysis.status === "queued" || reportData.analysis.status === "processing") {
            timer = setTimeout(() => fetchState(false), 2000);
          }
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Erro ao carregar relatório.");
        }
      }
    }

    fetchState(true);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [params?.id, router]);

  const isRunning =
    report?.analysis.status === "queued" || report?.analysis.status === "processing";

  return (
    <div className="min-h-screen bg-slate-50">
      <AppHeader
        orgName={me?.organization.name}
        planTier={me?.organization.plan_tier}
      />
      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6 space-y-4">
        <div className="no-print flex items-center justify-between gap-3">
          <Link
            href="/dashboard"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Voltar ao painel
          </Link>
          {report?.lot.id && (
            <Link
              href={`/lots/${report.lot.id}`}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-800"
            >
              <FolderOpen className="h-3.5 w-3.5" />
              Gerenciar PDFs e histórico deste lote
            </Link>
          )}
        </div>

        {error && (
          <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
            {error}
          </div>
        )}

        {!report && !error ? (
          <div className="p-12 text-center text-sm text-slate-500">
            Carregando relatório auditável...
          </div>
        ) : isRunning ? (
          <div className="bg-white border border-indigo-200 rounded-xl p-10 text-center space-y-3">
            <Loader2 className="h-8 w-8 animate-spin text-indigo-600 mx-auto" />
            <h2 className="text-base font-semibold text-slate-900">
              Análise verificável em andamento ({report?.analysis.status})...
            </h2>
            <p className="text-xs text-slate-600 max-w-md mx-auto">
              Executando dupla leitura independente (Gemini + OpenAI), conferindo cada citação
              literal no PDF, consultando DataJud (CNJ) e calculando cenários financeiros. Esta
              tela atualiza automaticamente.
            </p>
          </div>
        ) : report?.analysis.status === "failed" ? (
          <div className="bg-red-50 border border-red-200 rounded-xl p-6 space-y-2 text-sm text-red-800">
            <div className="font-semibold">A análise falhou durante o processamento.</div>
            <p className="text-xs">{report.analysis.error_message || "Erro interno inesperado."}</p>
          </div>
        ) : (
          report && <AuditReportView report={report} />
        )}
      </main>
    </div>
  );
}
