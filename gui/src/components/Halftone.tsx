// The halftone shadow at the foot of the page: the brand's shadow, in dots. A diagonal grid whose
// dots grow towards the foot, inside an oval as wide as the window, so it fades out at the top and
// thins towards the corners. Drawn, not an image: sharp at any width, zoom or screen, and in the
// theme's own grey (--halftone).
// Behind everything above the foot; the sidebar shows it faintly. Words on the page fade out
// before they reach it (.page in app.css), so text and dots never overlap.

import { useEffect, useRef } from "react";
import { useStore } from "../store/store";

/** Distance between neighbouring dots, along the diagonal, in CSS px. */
const PITCH = 9;
/** The largest dot's radius, at the foot's middle, in CSS px. */
const MAX_R = 2.4;
/** Dots smaller than this aren't drawn: the oval's edge. */
const MIN_R = 0.35;

export function Halftone() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const theme = useStore((s) => s.theme);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const draw = () => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (!w || !h) return;
      const dpr = window.devicePixelRatio || 1;
      el.width = Math.round(w * dpr);
      el.height = Math.round(h * dpr);
      const g = el.getContext("2d");
      if (!g) return;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      g.fillStyle = getComputedStyle(el).getPropertyValue("--halftone").trim() || "#bbb";
      // A grid turned 45°: every other point of a square grid of side PITCH/√2.
      const step = PITCH / Math.SQRT2;
      const cx = w / 2;
      const rx = w * 0.62; // the oval: wider than the window, so the corners keep a little
      for (let j = 0, y = h; y > -step; j++, y -= step) {
        for (let i = 0, x = j % 2 ? step : 0; x < w + step; i++, x += step * 2) {
          const dx = (x - cx) / rx;
          const dy = (h - y) / h;
          const t = 1 - Math.sqrt(dx * dx + dy * dy);
          if (t <= 0) continue;
          const r = MAX_R * Math.pow(t, 0.85);
          if (r < MIN_R) continue;
          g.beginPath();
          g.arc(x, y, r, 0, Math.PI * 2);
          g.fill();
        }
      }
    };
    draw();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(draw);
    ro.observe(el);
    return () => ro.disconnect();
  }, [theme]);

  return (
    <div className="halftone" aria-hidden="true">
      <canvas ref={canvas} />
    </div>
  );
}
