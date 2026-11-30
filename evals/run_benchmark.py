"""Runner de benchmark para o Golden Set (20 leilões rotulados manualmente)."""

import argparse
import asyncio
import json
import sys
from decimal import Decimal
from pathlib import Path

# Permite rodar direto da raiz do monorepo
API_ROOT = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.pipeline.llm_clients import run_dual_independent_reading  # noqa: E402
from app.pipeline.pdf_parser import ExtractedPage  # noqa: E402
from app.pipeline.reconciler import reconcile_dual_readings  # noqa: E402


async def run_benchmark(dataset_path: Path) -> None:
    raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = raw.get("cases", [])
    if not cases:
        print("Nenhum caso encontrado no dataset.")
        return

    total_expected = 0
    total_correct = 0
    total_verified = 0
    total_conflicts = 0
    total_unverified = 0
    total_in_tokens = 0
    total_out_tokens = 0
    total_cost_usd = Decimal("0")

    print(f"Executando benchmark sobre {len(cases)} caso(s) de {dataset_path.name}...\n")

    for case in cases:
        pages = [
            ExtractedPage(
                page_number=p["page_number"],
                text=p["text"],
                char_count=len(p["text"]),
                needs_ocr=False,
            )
            for p in case["pages"]
        ]
        res_a, res_b, mode = await run_dual_independent_reading(
            doc_type="edital",
            filename=f"{case['id']}.pdf",
            pages=pages,
        )
        findings, _ = reconcile_dual_readings(
            result_a=res_a,
            result_b=res_b,
            dual_read_mode=mode,
            pages=pages,
            has_matricula_doc=False,
        )

        total_in_tokens += res_a.input_tokens + res_b.input_tokens
        total_out_tokens += res_a.output_tokens + res_b.output_tokens
        total_cost_usd += res_a.cost_usd + res_b.cost_usd

        by_key = {f.field_key: f for f in findings}
        case_hits = 0
        expected: dict[str, str] = case["expected"]

        for field_key, exp_val in expected.items():
            total_expected += 1
            f = by_key.get(field_key)
            if not f:
                continue
            if f.verification_status in ("VERIFIED", "VERIFIED_OCR"):
                total_verified += 1
            elif f.verification_status == "CONFLICT_NEEDS_REVIEW":
                total_conflicts += 1
            elif f.verification_status == "UNVERIFIED":
                total_unverified += 1

            if f.normalized_value.strip().lower() == exp_val.strip().lower():
                total_correct += 1
                case_hits += 1

        print(
            f"[{case['id']}] modo={mode} | acertos={case_hits}/{len(expected)} | "
            f"tokens={res_a.input_tokens + res_b.input_tokens + res_a.output_tokens + res_b.output_tokens}"
        )

    accuracy = (total_correct / total_expected * 100) if total_expected else 0.0
    avg_cost = (total_cost_usd / len(cases)) if cases else Decimal("0")

    print("\n================ RESUMO DO BENCHMARK ================")
    print(f"Casos avaliados:            {len(cases)}")
    print(f"Acurácia nos campos-alvo:   {accuracy:.1f}% ({total_correct}/{total_expected})")
    print(f"Campos VERIFIED:            {total_verified}")
    print(f"Divergências (CONFLICT):    {total_conflicts}")
    print(f"Bloqueados (UNVERIFIED):    {total_unverified}")
    print(f"Tokens totais (in/out):     {total_in_tokens} / {total_out_tokens}")
    print(f"Custo total estimado (USD): ${total_cost_usd:.6f}")
    print(f"Custo médio/leilão (USD):   ${avg_cost:.6f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark de acurácia e custo de tokens.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path(__file__).parent / "golden_set" / "sample_golden_set.json",
    )
    args = parser.parse_args()
    asyncio.run(run_benchmark(args.dataset))


if __name__ == "__main__":
    main()
