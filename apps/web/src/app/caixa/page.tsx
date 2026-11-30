"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, Clock, Download, RefreshCw, Upload } from "lucide-react";
import { AppHeader } from "@/components/AppShell";
import { apiFetch, formatBRL, formatDateTimeBR, getAuthToken } from "@/lib/api";
import type { CaixaCatalogItemDTO, UserMeResponse } from "@/lib/types";

export default function CaixaExplorerPage() {
  const router = useRouter();
  const [me, setMe] = useState<UserMeResponse | null>(null);
  const [uf, setUf] = useState("SP");
  const [city, setCity] = useState("");
  const [minDiscount, setMinDiscount] = useState("25");
  const [maxPrice, setMaxPrice] = useState("");
  const [items, setItems] = useState<CaixaCatalogItemDTO[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadItems = useCallback(async () => {
    if (!getAuthToken()) {
      router.replace("/login");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ uf });
      if (city.trim()) params.set("city", city.trim());
      if (minDiscount.trim()) params.set("min_discount", minDiscount.trim());
      if (maxPrice.trim()) params.set("max_price", maxPrice.trim());

      const [meData, data] = await Promise.all([
        apiFetch<UserMeResponse>("/auth/me"),
        apiFetch<{ items: CaixaCatalogItemDTO[] }>(`/caixa/items?${params.toString()}`),
      ]);
      setMe(meData);
      setItems(data.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao carregar catálogo Caixa.");
    } finally {
      setLoading(false);
    }
  }, [uf, city, minDiscount, maxPrice, router]);

  useEffect(() => {
    loadItems();
  }, [loadItems]);

  async function handleSyncOfficial(csvFile?: File) {
    setSyncing(true);
    setError(null);
    setStatusMsg(null);
    try {
      const form = new FormData();
      if (csvFile) form.append("csv_file", csvFile);
      const res = await apiFetch<{
        uf: string;
        total_parsed: number;
        inserted: number;
        updated: number;
        deactivated: number;
      }>(`/caixa/sync?uf=${uf}`, {
        method: "POST",
        body: csvFile ? form : undefined,
      });
      setStatusMsg(
        `Sincronização ${res.uf} concluída: ${res.total_parsed} imóveis lidos (${res.inserted} novos, ${res.updated} atualizados, ${res.deactivated} removidos).`
      );
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Falha ao sincronizar CSV oficial.");
    } finally {
      setSyncing(false);
    }
  }

  async function handleImport(itemId: string) {
    try {
      const res = await apiFetch<{ lot_id: string }>(`/caixa/items/${itemId}/import-to-lot`, {
        method: "POST",
      });
      setStatusMsg(`Imóvel importado para o seu workspace (lote ${res.lot_id.slice(0, 8)}). Anexe o edital/matrícula no Dashboard.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao importar imóvel.");
    }
  }

  function handleFilterSubmit(e: FormEvent) {
    e.preventDefault();
    loadItems();
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <AppHeader
        orgName={me?.organization.name}
        planTier={me?.organization.plan_tier}
      />

      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-6">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
              <Building2 className="h-6 w-6 text-indigo-600" />
              Catálogo Oficial de Imóveis da Caixa
            </h1>
            <p className="text-sm text-slate-600">
              Pré-filtre antes de gastar tokens de IA. Cada registro guarda a data exata da coleta.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => handleSyncOfficial()}
              disabled={syncing}
              className="px-3.5 py-2 text-sm font-medium bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white rounded-lg flex items-center gap-1.5"
            >
              <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} />
              {syncing ? "Sincronizando..." : `Baixar CSV Oficial (${uf})`}
            </button>
            <label className="cursor-pointer px-3.5 py-2 text-sm font-medium bg-white border border-slate-300 hover:bg-slate-50 text-slate-700 rounded-lg flex items-center gap-1.5">
              <Upload className="h-4 w-4" />
              Subir CSV Caixa
              <input
                type="file"
                accept=".csv,text/csv"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleSyncOfficial(f);
                }}
              />
            </label>
          </div>
        </div>

        <form
          onSubmit={handleFilterSubmit}
          className="bg-white p-4 rounded-xl border border-slate-200 grid grid-cols-2 md:grid-cols-5 gap-3"
        >
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Estado (UF)</label>
            <input
              maxLength={2}
              value={uf}
              onChange={(e) => setUf(e.target.value.toUpperCase())}
              className="w-full px-3 py-1.5 text-sm border border-slate-300 rounded-lg uppercase"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Cidade</label>
            <input
              value={city}
              onChange={(e) => setCity(e.target.value)}
              placeholder="Ex.: São Paulo"
              className="w-full px-3 py-1.5 text-sm border border-slate-300 rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Desconto mín. (%)</label>
            <input
              type="number"
              value={minDiscount}
              onChange={(e) => setMinDiscount(e.target.value)}
              className="w-full px-3 py-1.5 text-sm border border-slate-300 rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Lance máx. (R$)</label>
            <input
              type="number"
              value={maxPrice}
              onChange={(e) => setMaxPrice(e.target.value)}
              placeholder="500000"
              className="w-full px-3 py-1.5 text-sm border border-slate-300 rounded-lg"
            />
          </div>
          <div className="flex items-end">
            <button
              type="submit"
              className="w-full py-1.5 bg-slate-900 hover:bg-slate-800 text-white text-sm font-medium rounded-lg"
            >
              Filtrar
            </button>
          </div>
        </form>

        {statusMsg && (
          <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-sm text-emerald-800">
            {statusMsg}
          </div>
        )}
        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700">
            {error}
          </div>
        )}

        <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
          {loading ? (
            <div className="p-8 text-center text-sm text-slate-500">Carregando catálogo...</div>
          ) : items.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">
              Nenhum imóvel encontrado para os filtros atuais. Clique em &quot;Baixar CSV Oficial&quot; ou envie o arquivo CSV da Caixa.
            </div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                <tr>
                  <th className="py-3 px-4">Imóvel / Localização</th>
                  <th className="py-3 px-4">Modalidade</th>
                  <th className="py-3 px-4">Avaliação</th>
                  <th className="py-3 px-4">Lance / Venda</th>
                  <th className="py-3 px-4">Desconto</th>
                  <th className="py-3 px-4">Coletado em</th>
                  <th className="py-3 px-4 text-right">Ação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((it) => (
                  <tr key={it.id} className="hover:bg-slate-50">
                    <td className="py-3 px-4">
                      <div className="font-semibold text-slate-900">
                        {it.property_type || "Imóvel"} — {it.city}/{it.uf}
                      </div>
                      <div className="text-slate-500">{it.neighborhood || it.address || it.caixa_id}</div>
                    </td>
                    <td className="py-3 px-4 text-slate-700">{it.modality || "—"}</td>
                    <td className="py-3 px-4 text-slate-700">{formatBRL(it.appraisal_value)}</td>
                    <td className="py-3 px-4 font-semibold text-slate-900">{formatBRL(it.min_bid)}</td>
                    <td className="py-3 px-4">
                      {it.discount_pct ? (
                        <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-semibold">
                          {it.discount_pct}%
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="py-3 px-4 text-slate-500 whitespace-nowrap">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        {formatDateTimeBR(it.collected_at)}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-right">
                      <button
                        onClick={() => handleImport(it.id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-medium"
                      >
                        <Download className="h-3.5 w-3.5" />
                        Importar
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </main>
    </div>
  );
}
