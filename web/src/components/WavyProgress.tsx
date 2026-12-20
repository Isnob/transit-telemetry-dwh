interface WavyProgressProps {
  value: number;
  color?: string;
  trackColor?: string;
  height?: number;
  className?: string;
}

/**
 * Material 3 Expressive Gap-Separated Wavy Progress indicator.
 * Guaranteed clean gap between active sine wave and inactive rounded track + end stopper dot.
 */
export function WavyProgress({
  value,
  color = "var(--hue-accent, #1A56DB)",
  trackColor = "rgba(15, 23, 42, 0.10)",
  height = 10,
  className = "",
}: WavyProgressProps) {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(value) ? value : 0));
  const width = 200;
  const cy = height / 2;
  const pad = 2.5;
  const usable = width - pad * 2;
  const activeEnd = pad + (usable * clamped) / 100;
  const gap = 5.5;
  const trackStart = Math.min(width - pad, activeEnd + gap);

  // Build smooth sinusoidal wave path across [pad .. activeEnd]
  const amp = Math.min(2.6, height * 0.28);
  const wavelength = 16;
  const steps = Math.max(2, Math.round((activeEnd - pad) / 2.5));
  let waveD = "";
  if (clamped > 1.5) {
    const pts: string[] = [];
    for (let i = 0; i <= steps; i++) {
      const x = pad + ((activeEnd - pad) * i) / steps;
      const y = cy + Math.sin(((x - pad) / wavelength) * Math.PI * 2) * amp;
      pts.push(`${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`);
    }
    waveD = pts.join(" ");
  }

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className={`block w-full overflow-visible ${className}`}
      style={{ height }}
      aria-hidden="true"
    >
      {waveD && (
        <path
          d={waveD}
          fill="none"
          stroke={color}
          strokeWidth={2.6}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
      {trackStart < width - pad - 2 && (
        <line
          x1={trackStart}
          y1={cy}
          x2={width - pad}
          y2={cy}
          stroke={trackColor}
          strokeWidth={2.6}
          strokeLinecap="round"
        />
      )}
      <circle cx={width - pad} cy={cy} r={1.6} fill={color} opacity={clamped >= 98 ? 1 : 0.45} />
    </svg>
  );
}
