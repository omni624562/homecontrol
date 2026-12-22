import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { gmap } from "@/lib/gmap";

// 安全頁的街道地圖（OpenStreetMap）：要家人選了才載入，地圖圖片從 OpenStreetMap 下載（它會知道看的是哪一區、和這個網站的位址）

export interface StreetPt { lat: number; lon: number; city: string | null; country: string | null; n: number; ips: number; orgs: string[]; tags: string[] }

const COLOR: Record<string, string> = { maybe_mine: "#f59e0b", research: "#3b82f6", scan: "#f97316", cloud: "#71717a", knock: "#64748b", decoy: "#8b5cf6", inside: "#dc2626" };
const HOME: [number, number] = [25.05, 121.5];
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export default function StreetMap({ points, tagOf, unit = "次" }: { points: StreetPt[]; tagOf: (p: StreetPt) => string; unit?: string }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!el.current || map.current) return;
    const m = L.map(el.current, { worldCopyJump: true, minZoom: 1, maxZoom: 18 }).setView([30, 40], 2);
    // OpenStreetMap 規定要帶網頁來源，App 預設不送（no-referrer）會被擋成「Access blocked」：這裡只送網站位址，不送頁面路徑
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      referrerPolicy: "strict-origin-when-cross-origin",
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>',
    }).addTo(m);
    L.circleMarker(HOME, { radius: 6, color: "#fff", weight: 2, fillColor: "#059669", fillOpacity: 1 }).bindTooltip("家").addTo(m);
    layer.current = L.layerGroup().addTo(m);
    map.current = m;
    return () => { m.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    const g = layer.current;
    if (!g) return;
    g.clearLayers();
    const max = Math.max(1, ...points.map((p) => p.n));
    for (const p of points) {
      const place = [p.city, p.country].filter(Boolean).join("・") || "不知道";
      L.circleMarker([p.lat, p.lon], { radius: 5 + 12 * Math.sqrt(p.n / max), color: "#fff", weight: 1, fillColor: COLOR[tagOf(p)] || COLOR.cloud, fillOpacity: 0.8 })
        .bindPopup(`<b>${esc(place)}</b>・${p.n} ${unit}<br>${esc(p.orgs.join("、"))}${unit === "次" && p.ips > 1 ? `（${p.ips} 個 IP）` : ""}<br><a href="${gmap(p)}" target="_blank" rel="noreferrer">在 Google 地圖看</a><br><small>位置是城市中心，不是確切地點</small>`)
        .addTo(g);
    }
  }, [points, tagOf, unit]);

  return <div ref={el} className="isolate aspect-[960/384] w-full bg-muted" role="region" aria-label="敲門的來源在街道地圖上的位置" />;
}
