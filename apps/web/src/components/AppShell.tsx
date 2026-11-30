"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Building2, FileSearch, LogOut, Scale, Settings, ShieldAlert } from "lucide-react";
import { clearAuthToken, LEGAL_DISCLAIMER } from "@/lib/api";

export function LegalDisclaimerBanner() {
  return (
    <div className="bg-amber-50 border-b border-amber-200 px-4 py-2 text-xs text-amber-950 flex items-center justify-center gap-2">
      <ShieldAlert className="h-4 w-4 shrink-0 text-amber-700" />
      <span>
        <strong>Aviso:</strong> {LEGAL_DISCLAIMER}
      </span>
    </div>
  );
}

export function AppHeader({
  orgName,
  planTier,
  usageText,
}: {
  orgName?: string;
  planTier?: string;
  usageText?: string;
}) {
  const pathname = usePathname();
  const router = useRouter();

  function handleLogout() {
    clearAuthToken();
    router.push("/login");
  }

  const navItems = [
    { href: "/dashboard", label: "Meus Lotes", icon: FileSearch },
    { href: "/caixa", label: "Imóveis Caixa", icon: Building2 },
    { href: "/settings", label: "Workspace", icon: Settings },
  ];

  return (
    <header className="bg-white border-b border-slate-200 sticky top-0 z-20">
      <LegalDisclaimerBanner />
      <div className="no-print max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
        <div className="flex items-center gap-6">
          <Link href="/dashboard" className="flex items-center gap-2 font-semibold text-slate-900">
            <Scale className="h-5 w-5 text-indigo-600" />
            <span>Analista de Leilões</span>
          </Link>
          <nav className="flex items-center gap-1">
            {navItems.map(({ href, label, icon: Icon }) => {
              const active = pathname?.startsWith(href);
              return (
                <Link
                  key={href}
                  href={href}
                  className={`px-3 py-1.5 rounded-md text-sm font-medium flex items-center gap-1.5 transition ${
                    active
                      ? "bg-indigo-50 text-indigo-700"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex items-center gap-3 text-xs">
          {orgName && (
            <div className="hidden sm:flex items-center gap-2 bg-slate-100 px-3 py-1.5 rounded-full text-slate-700">
              <span className="font-medium">{orgName}</span>
              {planTier && (
                <span className="uppercase text-[10px] font-bold px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-700">
                  {planTier}
                </span>
              )}
              {usageText && <span className="text-slate-500">• {usageText}</span>}
            </div>
          )}
          <button
            onClick={handleLogout}
            className="text-slate-500 hover:text-slate-900 flex items-center gap-1 px-2 py-1.5 rounded hover:bg-slate-100"
            title="Sair"
          >
            <LogOut className="h-4 w-4" />
            <span className="hidden sm:inline">Sair</span>
          </button>
        </div>
      </div>
    </header>
  );
}
