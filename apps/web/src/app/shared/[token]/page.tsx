"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { Scale } from "lucide-react";
import { LegalDisclaimerBanner } from "@/components/AppShell";
import { AuditReportView } from "@/components/AuditReportView";
import { apiFetch } from "@/lib/api";
import type { FullReportDTO } from "@/lib/types";

export default function SharedReportPage() {
  const params = useParams<{ token: string }>();
  const [report, setReport] = useState<FullReportDTO | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!params?.token) return;
    apiFetch<FullReportDTO>(`/reports/shared/${params.token}`, {}, false)
      .then(setReport)
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Link inválido ou expirado.")
      );
  }, [params?.token]);

  return (
    <div className="min-h-screen bg-slate-50">
      <LegalDisclaimerBanner />
      <header className="bg-white border-b border-slate-200 px-4 py-3">
        <div className="max-w-7xl mx-auto flex items-center justify-between">
          <div className="flex items-center gap-2 font-semibold text-slate-900 text-sm">
            <Scale className="h-5 w-5 text-indigo-600" />
            <span>Analista de Leilões — Relatório Compartilhado (Somente Leitura)</span>
          </div>
        </div>
      </header>
      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6">
        {error ? (
          <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
            {error}
          </div>
        ) : !report ? (
          <div className="p-12 text-center text-sm text-slate-500">
            Carregando relatório compartilhado...
          </div>
        ) : (
          <AuditReportView report={report} readOnly />
        )}
      </main>
    </div>
  );
}
