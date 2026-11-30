"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { getAuthToken } from "@/lib/api";

export default function HomePage() {
  const router = useRouter();
  useEffect(() => {
    if (getAuthToken()) {
      router.replace("/dashboard");
    } else {
      router.replace("/login");
    }
  }, [router]);

  return (
    <main className="min-h-screen flex items-center justify-center text-sm text-slate-500">
      Carregando workspace...
    </main>
  );
}
