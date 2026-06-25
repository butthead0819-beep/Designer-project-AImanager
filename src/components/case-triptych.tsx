import { Badge } from "@/components/ui/badge";
import type { Case } from "@/lib/api";

const PANELS = [
  { key: "panel_1_floor_plan", stage: "平面施工圖", desc: "含尺寸標注，施工骨架" },
  { key: "panel_2_render", stage: "3D 渲染圖", desc: "與完工照同視角" },
  { key: "panel_3_photo", stage: "完工實景照", desc: "同視角拍攝，親眼比對" },
] as const;

/** 三格並排：平面圖 → 渲染 → 完工照，強制同視角（規格書 2.1）。 */
export function CaseTriptych({ item }: { item: Case }) {
  return (
    <article className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-semibold">{item.title}</h3>
        {item.verified && <Badge variant="accent">✓ 同視角驗證</Badge>}
      </div>
      {item.description && <p className="text-sm text-muted-foreground">{item.description}</p>}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {PANELS.map((p) => (
          <figure key={p.key} className="overflow-hidden rounded-lg border bg-card">
            <div className="relative aspect-[4/3] bg-muted">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={item[p.key]}
                alt={`${item.title} — ${p.stage}`}
                className="h-full w-full object-cover"
              />
              <span className="absolute left-2 top-2 rounded bg-primary/85 px-2 py-0.5 text-xs text-primary-foreground">
                {p.stage}
              </span>
            </div>
            <figcaption className="p-3 text-xs text-muted-foreground">{p.desc}</figcaption>
          </figure>
        ))}
      </div>
    </article>
  );
}
