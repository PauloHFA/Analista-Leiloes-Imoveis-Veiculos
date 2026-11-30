"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ShieldCheck, Trash2, UserPlus, Users } from "lucide-react";
import { AppHeader } from "@/components/AppShell";
import { apiFetch, formatDateTimeBR, getAuthToken } from "@/lib/api";

interface OrgOverview {
  organization: {
    id: string;
    name: string;
    slug: string;
    plan_tier: string;
    monthly_analysis_limit: number;
    data_retention_days: number;
    max_members: number;
    max_pdf_pages: number;
  };
  current_user_role: string;
  members: Array<{
    membership_id: string;
    user_id: string;
    email: string;
    full_name: string;
    role: "owner" | "analyst" | "viewer";
    created_at: string;
  }>;
}

export default function SettingsPage() {
  const router = useRouter();
  const [data, setData] = useState<OrgOverview | null>(null);
  const [orgName, setOrgName] = useState("");
  const [retentionDays, setRetentionDays] = useState(90);
  const [saving, setSaving] = useState(false);

  // Novo membro
  const [inviteName, setInviteName] = useState("");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"analyst" | "viewer" | "owner">("analyst");
  const [inviting, setInviting] = useState(false);
  const [tempPasswordNotice, setTempPasswordNotice] = useState<string | null>(null);

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadOrg = useCallback(async () => {
    if (!getAuthToken()) {
      router.replace("/login");
      return;
    }
    try {
      const res = await apiFetch<OrgOverview>("/org");
      setData(res);
      setOrgName(res.organization.name);
      setRetentionDays(res.organization.data_retention_days);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao carregar configurações.");
    }
  }, [router]);

  useEffect(() => {
    loadOrg();
  }, [loadOrg]);

  const isOwner = data?.current_user_role === "owner";

  async function handleSaveSettings(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await apiFetch("/org", {
        method: "PATCH",
        body: JSON.stringify({
          name: orgName,
          data_retention_days: Number(retentionDays),
        }),
      });
      setNotice("Configurações do workspace e política LGPD salvas com sucesso.");
      await loadOrg();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao salvar configurações.");
    } finally {
      setSaving(false);
    }
  }

  async function handleInvite(e: FormEvent) {
    e.preventDefault();
    setInviting(true);
    setError(null);
    setTempPasswordNotice(null);
    try {
      const res = await apiFetch<{ email: string; temporary_password: string | null }>(
        "/org/members",
        {
          method: "POST",
          body: JSON.stringify({
            full_name: inviteName,
            email: inviteEmail,
            role: inviteRole,
          }),
        }
      );
      setInviteName("");
      setInviteEmail("");
      if (res.temporary_password) {
        setTempPasswordNotice(
          `Membro ${res.email} criado! Senha provisória (exibida uma única vez): ${res.temporary_password}`
        );
      } else {
        setNotice(`Usuário existente ${res.email} adicionado ao workspace.`);
      }
      await loadOrg();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao convidar membro.");
    } finally {
      setInviting(false);
    }
  }

  async function handleRoleChange(membershipId: string, role: string) {
    setError(null);
    try {
      await apiFetch(`/org/members/${membershipId}`, {
        method: "PATCH",
        body: JSON.stringify({ role }),
      });
      await loadOrg();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao alterar permissão.");
    }
  }

  async function handleRemoveMember(membershipId: string, email: string) {
    if (!window.confirm(`Remover ${email} deste workspace?`)) return;
    setError(null);
    try {
      await apiFetch(`/org/members/${membershipId}`, { method: "DELETE" });
      await loadOrg();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao remover membro.");
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <AppHeader
        orgName={data?.organization.name}
        planTier={data?.organization.plan_tier}
      />

      <main className="max-w-5xl mx-auto px-4 sm:px-6 py-8 space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Configurações do Workspace & LGPD</h1>
          <p className="text-sm text-slate-600">
            Gerencie retenção de documentos privados, limites do plano e permissões da equipe.
          </p>
        </div>

        {notice && (
          <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-sm text-emerald-800">
            {notice}
          </div>
        )}
        {tempPasswordNotice && (
          <div className="p-3 rounded-lg bg-indigo-50 border border-indigo-200 text-sm text-indigo-900 font-medium">
            {tempPasswordNotice}
          </div>
        )}
        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700">
            {error}
          </div>
        )}

        {data && (
          <>
            {/* Configurações Gerais & LGPD */}
            <form
              onSubmit={handleSaveSettings}
              className="bg-white rounded-xl border border-slate-200 p-6 space-y-4"
            >
              <div className="flex items-center justify-between">
                <h2 className="font-semibold text-slate-900 flex items-center gap-2">
                  <ShieldCheck className="h-5 w-5 text-emerald-600" />
                  Dados do Workspace e Política LGPD
                </h2>
                <span className="uppercase text-xs font-bold px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700">
                  Plano {data.organization.plan_tier}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">
                    Nome do Workspace
                  </label>
                  <input
                    disabled={!isOwner}
                    value={orgName}
                    onChange={(e) => setOrgName(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg disabled:bg-slate-50"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">
                    Retenção automática de PDFs (LGPD — 7 a 365 dias)
                  </label>
                  <input
                    type="number"
                    min={7}
                    max={365}
                    disabled={!isOwner}
                    value={retentionDays}
                    onChange={(e) => setRetentionDays(Number(e.target.value))}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg disabled:bg-slate-50"
                  />
                </div>
              </div>

              <div className="text-xs text-slate-500 flex flex-wrap gap-4">
                <span>Limite mensal: {data.organization.monthly_analysis_limit} análises</span>
                <span>• Máx. membros: {data.organization.max_members}</span>
                <span>• Máx. páginas/PDF: {data.organization.max_pdf_pages}</span>
              </div>

              {isOwner && (
                <button
                  type="submit"
                  disabled={saving}
                  className="px-4 py-2 text-sm font-medium bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg"
                >
                  {saving ? "Salvando..." : "Salvar Configurações"}
                </button>
              )}
            </form>

            {/* Membros e RBAC */}
            <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-5">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold text-slate-900 flex items-center gap-2">
                  <Users className="h-5 w-5 text-indigo-600" />
                  Membros da Equipe ({data.members.length}/{data.organization.max_members})
                </h2>
                <span className="text-xs text-slate-500">
                  Seu papel: <strong className="uppercase">{data.current_user_role}</strong>
                </span>
              </div>

              <div className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
                {data.members.map((m) => (
                  <div
                    key={m.membership_id}
                    className="p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
                  >
                    <div>
                      <div className="font-semibold text-slate-900">{m.full_name}</div>
                      <div className="text-slate-500">
                        {m.email} • desde {formatDateTimeBR(m.created_at)}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <select
                        disabled={!isOwner}
                        value={m.role}
                        onChange={(e) => handleRoleChange(m.membership_id, e.target.value)}
                        className="px-2.5 py-1 text-xs border border-slate-300 rounded-md bg-white disabled:bg-slate-50"
                      >
                        <option value="owner">Owner</option>
                        <option value="analyst">Analyst</option>
                        <option value="viewer">Viewer</option>
                      </select>
                      {isOwner && (
                        <button
                          onClick={() => handleRemoveMember(m.membership_id, m.email)}
                          className="p-1.5 text-slate-400 hover:text-red-600 hover:bg-red-50 rounded"
                          title="Remover membro"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {isOwner && (
                <form
                  onSubmit={handleInvite}
                  className="pt-4 border-t border-slate-100 space-y-3"
                >
                  <div className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
                    <UserPlus className="h-4 w-4 text-indigo-600" />
                    Adicionar Membro (Advogado / Analista / Investidor)
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-4 gap-2.5">
                    <input
                      required
                      value={inviteName}
                      onChange={(e) => setInviteName(e.target.value)}
                      placeholder="Nome completo"
                      className="px-3 py-2 text-xs border border-slate-300 rounded-lg"
                    />
                    <input
                      type="email"
                      required
                      value={inviteEmail}
                      onChange={(e) => setInviteEmail(e.target.value)}
                      placeholder="email@escritorio.com.br"
                      className="px-3 py-2 text-xs border border-slate-300 rounded-lg"
                    />
                    <select
                      value={inviteRole}
                      onChange={(e) =>
                        setInviteRole(e.target.value as "analyst" | "viewer" | "owner")
                      }
                      className="px-3 py-2 text-xs border border-slate-300 rounded-lg bg-white"
                    >
                      <option value="analyst">Analyst (analisa e edita)</option>
                      <option value="viewer">Viewer (somente leitura)</option>
                      <option value="owner">Owner (administrador)</option>
                    </select>
                    <button
                      type="submit"
                      disabled={inviting}
                      className="py-2 px-4 text-xs font-medium bg-slate-900 hover:bg-slate-800 disabled:opacity-50 text-white rounded-lg"
                    >
                      {inviting ? "Adicionando..." : "Adicionar Membro"}
                    </button>
                  </div>
                </form>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
