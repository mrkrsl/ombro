// The wordmark, from ombro-meta/assets: one drawing for light, one for dark.

import dark from "../assets/logo-dark.svg";
import light from "../assets/logo-light.svg";
import { useStore } from "../store/store";

// Both drawings are 136 by 98: the wordmark itself (107 by 43) sits inside, with room around it
// for the dark one's glow. Only the wordmark takes up space in the layout; the rest overhangs.
const FRAME = { width: 136, height: 98 };
const MARK = { left: 16, top: 28.4863, width: 107, height: 43 };

export function Logo({ size = 40 }: { size?: number }) {
  const theme = useStore((s) => s.theme);
  // `size` was the old drawn wordmark's font size; the wordmark is 3.6 times as wide.
  const scale = Math.round(size * 3.6) / MARK.width;
  const px = (n: number) => `${(n * scale).toFixed(2)}px`;
  return (
    <img
      className="logo-img"
      src={theme === "dark" ? dark : light}
      style={{
        width: px(FRAME.width),
        margin: [
          px(-MARK.top),
          px(-(FRAME.width - MARK.left - MARK.width)),
          px(-(FRAME.height - MARK.top - MARK.height)),
          px(-MARK.left),
        ].join(" "),
      }}
      alt="ombro"
      draggable={false}
    />
  );
}
