import type { Case } from "@/lib/api";

// 後端 /api/cases 尚未實作前的展示用樣本（svg placeholder）。
const ph = (label: string, hue: number) =>
  `data:image/svg+xml;utf8,${encodeURIComponent(
    `<svg xmlns='http://www.w3.org/2000/svg' width='400' height='300'><rect width='100%' height='100%' fill='hsl(${hue},25%,85%)'/><text x='50%' y='50%' font-family='sans-serif' font-size='22' fill='hsl(${hue},20%,35%)' text-anchor='middle' dominant-baseline='middle'>${label}</text></svg>`
  )}`;

export const SAMPLE_CASES: Case[] = [
  {
    case_id: "sample-1",
    title: "大安區 28 坪 三房兩廳",
    description: "現代簡約 × 木質暖調。平面、渲染、完工三格同視角呈現。",
    panel_1_floor_plan: ph("平面施工圖", 35),
    panel_2_render: ph("3D 渲染圖", 200),
    panel_3_photo: ph("完工實景照", 120),
    verified: true,
  },
  {
    case_id: "sample-2",
    title: "信義區 18 坪 小宅",
    description: "收納最大化，淺色系放大空間感。",
    panel_1_floor_plan: ph("平面施工圖", 35),
    panel_2_render: ph("3D 渲染圖", 200),
    panel_3_photo: ph("完工實景照", 120),
    verified: true,
  },
];
