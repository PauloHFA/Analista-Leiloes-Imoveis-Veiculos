import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Analista de Leilões — Análise Verificável de Editais e Matrículas",
  description:
    "Plataforma SaaS multi-tenant de análise auditável de leilões com citações verificadas por código, dupla leitura por IA, DataJud e cálculo financeiro determinístico.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="pt-BR">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
