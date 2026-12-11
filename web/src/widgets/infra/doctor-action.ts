// How the 巡检 tab shows one entry of an incident's actions (doctor.tsx). Plain TS so `pnpm test` can check it.

// unknown: an approved action the doctor took but never reported back within 10 minutes; it may have run
export type DoctorAction = { ts: number; label: string; ok: boolean; skipped?: boolean; forbidden?: boolean; unknown?: boolean; result: string };

export function actionView(a: DoctorAction): { mark: string; tone: string; text: string } {
  if (a.ok) return { mark: "✓", tone: "text-green", text: a.result };
  if (a.unknown) return { mark: "?", tone: "text-amber", text: "结果未知，请检查" };
  if (a.forbidden) return { mark: "✗", tone: "text-red", text: a.result };
  return { mark: a.skipped ? "⏭" : "✗", tone: "text-faint", text: a.result };
}
