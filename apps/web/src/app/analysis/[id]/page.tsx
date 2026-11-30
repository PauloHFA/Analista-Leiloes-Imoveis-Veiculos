"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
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
    Promise.all([
      apiFetch<UserMeResponse>("/auth/me"),
      apiFetch<FullReportDTO>(`/analysis/${params.id}`),
    ])
      .then(([meData, reportData]) => {
        setMe(meData);
        setReport(reportData);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Erro ao carregar relatório.");
      });
  }, [params?.id, router]);

  return (
    <div className="min-h-screen bg-slate-50">
      <AppHeader
        orgName={me?.organization.name}
        planTier={me?.organization.plan_tier}
      />
      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6 space-y-4">
        <Link
          href="/dashboard"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Voltar ao painel
        </Link>

        {error && (
          <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
            {error}
          </div>
        )}

        {!report && !error ? (
          <div className="p-12 text-center text-sm text-slate-500">
            Carregando relatório auditável...
          </div>
        ) : (
          report && <AuditReportView report={report} />
        )}
      </main>
    </div>
  );
}
