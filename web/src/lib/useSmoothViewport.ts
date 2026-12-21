import { useCallback, useEffect, useRef, useState } from "react";

interface UseSmoothViewportOptions {
  totalSlots: number;
  minWindow: number;
  defaultWindow?: number | "all";
  resetKey?: string;
}

function isCalmMotion(): boolean {
  if (typeof document !== "undefined" && document.body?.dataset?.motion === "calm") {
    return true;
  }
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
    return true;
  }
  return false;
}

export function useSmoothViewport({
  totalSlots,
  minWindow,
  defaultWindow = "all",
  resetKey = "",
}: UseSmoothViewportOptions) {
  const maxIdx = Math.max(0, totalSlots - 1);
  const effMinSpan = Math.min(maxIdx, Math.max(1, minWindow - 1));

  const clampDomain = useCallback(
    (start: number, end: number): [number, number] => {
      if (maxIdx <= 0) return [0, 0];
      const span = Math.max(effMinSpan, Math.min(maxIdx, end - start));
      let s = start;
      let e = s + span;
      if (s < 0) {
        s = 0;
        e = Math.min(maxIdx, span);
      }
      if (e > maxIdx) {
        e = maxIdx;
        s = Math.max(0, e - span);
      }
      return [s, e];
    },
    [maxIdx, effMinSpan],
  );

  const computeInitial = useCallback((): [number, number] => {
    if (maxIdx <= 0) return [0, 0];
    if (defaultWindow !== "all" && totalSlots > defaultWindow) {
      return clampDomain(maxIdx - (defaultWindow - 1), maxIdx);
    }
    return [0, maxIdx];
  }, [maxIdx, totalSlots, defaultWindow, clampDomain]);

  const [domain, setDomain] = useState<[number, number]>(computeInitial);
  const domainRef = useRef<[number, number]>(domain);
  domainRef.current = domain;

  const animFrameRef = useRef<number | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const cancelAnim = useCallback(() => {
    if (animFrameRef.current !== null) {
      cancelAnimationFrame(animFrameRef.current);
      animFrameRef.current = null;
    }
  }, []);

  useEffect(() => {
    cancelAnim();
    const init = computeInitial();
    domainRef.current = init;
    setDomain(init);
  }, [totalSlots, resetKey, computeInitial, cancelAnim]);

  useEffect(() => () => cancelAnim(), [cancelAnim]);

  const setImmediate = useCallback(
    (start: number, end: number) => {
      cancelAnim();
      const next = clampDomain(start, end);
      domainRef.current = next;
      setDomain(next);
    },
    [cancelAnim, clampDomain],
  );

  const animateTo = useCallback(
    (targetStart: number, targetEnd: number, durationMs = 260) => {
      cancelAnim();
      const [toS, toE] = clampDomain(targetStart, targetEnd);
      const [fromS, fromE] = domainRef.current;

      if (
        isCalmMotion() ||
        durationMs <= 0 ||
        (Math.abs(toS - fromS) < 0.005 && Math.abs(toE - fromE) < 0.005)
      ) {
        domainRef.current = [toS, toE];
        setDomain([toS, toE]);
        return;
      }

      const startTime = performance.now();
      const step = (now: number) => {
        const t = Math.min(1, (now - startTime) / durationMs);
        // Smooth M3 Expressive decelerate curve (cubic ease-out)
        const eased = 1 - Math.pow(1 - t, 3);
        const curS = fromS + (toS - fromS) * eased;
        const curE = fromE + (toE - fromE) * eased;
        domainRef.current = [curS, curE];
        setDomain([curS, curE]);
        if (t < 1) {
          animFrameRef.current = requestAnimationFrame(step);
        } else {
          animFrameRef.current = null;
        }
      };
      animFrameRef.current = requestAnimationFrame(step);
    },
    [cancelAnim, clampDomain],
  );

  const [viewStart, viewEnd] = clampDomain(domain[0], domain[1]);
  const currentSpan = viewEnd - viewStart;
  const visibleCount = Math.round(currentSpan) + 1;
  const isZoomedOrPanned = viewStart > 0.02 || viewEnd < maxIdx - 0.02;

  const setWindowSize = useCallback(
    (slots: number | "all") => {
      if (maxIdx <= 0) return;
      if (slots === "all" || slots >= totalSlots) {
        animateTo(0, maxIdx);
        return;
      }
      const targetSpan = Math.max(effMinSpan, Math.min(maxIdx, slots - 1));
      const [curS, curE] = domainRef.current;
      if (curE >= maxIdx - 0.15) {
        animateTo(maxIdx - targetSpan, maxIdx);
      } else {
        const center = (curS + curE) / 2;
        animateTo(center - targetSpan / 2, center + targetSpan / 2);
      }
    },
    [maxIdx, totalSlots, effMinSpan, animateTo],
  );

  const zoomBy = useCallback(
    (factor: number, anchorRatio = 0.5, smooth = true) => {
      if (maxIdx <= effMinSpan) return;
      const [curS, curE] = domainRef.current;
      const curSpan = Math.max(0.5, curE - curS);
      const nextSpan = Math.max(effMinSpan, Math.min(maxIdx, curSpan * factor));
      const anchor = curS + curSpan * anchorRatio;
      const nextS = anchor - nextSpan * anchorRatio;
      const nextE = anchor + nextSpan * (1 - anchorRatio);
      if (smooth) {
        animateTo(nextS, nextE, 220);
      } else {
        setImmediate(nextS, nextE);
      }
    },
    [maxIdx, effMinSpan, animateTo, setImmediate],
  );

  const panBy = useCallback(
    (delta: number, smooth = true) => {
      if (maxIdx <= 0) return;
      const [curS, curE] = domainRef.current;
      const span = curE - curS;
      const nextS = Math.max(0, Math.min(maxIdx - span, curS + delta));
      if (smooth) {
        animateTo(nextS, nextS + span, 240);
      } else {
        setImmediate(nextS, nextS + span);
      }
    },
    [maxIdx, animateTo, setImmediate],
  );

  // Chart drag-to-pan + wheel zoom/pan
  const chartBoxRef = useRef<HTMLDivElement | null>(null);
  const chartDragRef = useRef<{ startX: number; origS: number; origE: number } | null>(null);

  const onChartPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !isZoomedOrPanned) return;
    cancelAnim();
    chartDragRef.current = {
      startX: e.clientX,
      origS: domainRef.current[0],
      origE: domainRef.current[1],
    };
    setIsDragging(true);
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onChartPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const st = chartDragRef.current;
    const box = chartBoxRef.current;
    if (!st || !box) return;
    const width = Math.max(120, box.clientWidth - 64);
    const span = st.origE - st.origS;
    const deltaSlots = ((st.startX - e.clientX) / width) * Math.max(0.5, span);
    const nextS = Math.max(0, Math.min(maxIdx - span, st.origS + deltaSlots));
    setImmediate(nextS, nextS + span);
  };

  const onChartPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (chartDragRef.current) {
      chartDragRef.current = null;
      setIsDragging(false);
      try {
        e.currentTarget.releasePointerCapture(e.pointerId);
      } catch {
        // ignore
      }
    }
  };

  const onChartWheel = (e: React.WheelEvent<HTMLDivElement>) => {
    if (maxIdx <= effMinSpan) return;
    if (Math.abs(e.deltaX) > Math.abs(e.deltaY) && Math.abs(e.deltaX) > 1.5) {
      e.preventDefault();
      const box = chartBoxRef.current;
      const width = Math.max(120, (box?.clientWidth ?? 400) - 64);
      const span = domainRef.current[1] - domainRef.current[0];
      const delta = (e.deltaX / width) * Math.max(1, span) * 0.9;
      panBy(delta, false);
      return;
    }
    if (e.ctrlKey || e.metaKey || e.shiftKey) {
      e.preventDefault();
      const box = chartBoxRef.current;
      const ratio = box
        ? Math.max(0, Math.min(1, (e.clientX - box.getBoundingClientRect().left) / box.clientWidth))
        : 0.5;
      const factor = Math.exp(Math.max(-0.35, Math.min(0.35, e.deltaY * 0.004)));
      zoomBy(factor, ratio, false);
    }
  };

  // Minimap scrubber handlers
  const minimapRef = useRef<HTMLDivElement | null>(null);
  const thumbDragRef = useRef<{ startX: number; origS: number; span: number } | null>(null);

  const onMinimapClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (thumbDragRef.current || !minimapRef.current || maxIdx <= 0) return;
    const rect = minimapRef.current.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const center = ratio * maxIdx;
    const span = domainRef.current[1] - domainRef.current[0];
    const nextS = Math.max(0, Math.min(maxIdx - span, center - span / 2));
    animateTo(nextS, nextS + span, 240);
  };

  const onThumbPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.stopPropagation();
    cancelAnim();
    thumbDragRef.current = {
      startX: e.clientX,
      origS: domainRef.current[0],
      span: domainRef.current[1] - domainRef.current[0],
    };
    setIsDragging(true);
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onThumbPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const st = thumbDragRef.current;
    const bar = minimapRef.current;
    if (!st || !bar || maxIdx <= 0) return;
    const rect = bar.getBoundingClientRect();
    const delta = ((e.clientX - st.startX) / Math.max(1, rect.width)) * maxIdx;
    const nextS = Math.max(0, Math.min(maxIdx - st.span, st.origS + delta));
    setImmediate(nextS, nextS + st.span);
  };

  const onThumbPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (thumbDragRef.current) {
      thumbDragRef.current = null;
      setIsDragging(false);
      try {
        e.currentTarget.releasePointerCapture(e.pointerId);
      } catch {
        // ignore
      }
    }
  };

  const thumbLeftPct = maxIdx > 0 ? (viewStart / maxIdx) * 100 : 0;
  const thumbWidthPct = maxIdx > 0 ? Math.max(7, ((viewEnd - viewStart) / maxIdx) * 100) : 100;

  return {
    viewStart,
    viewEnd,
    visibleCount,
    maxIdx,
    effMinSpan,
    isZoomedOrPanned,
    isDragging,
    setWindowSize,
    zoomBy,
    panBy,
    chartBoxRef,
    onChartPointerDown,
    onChartPointerMove,
    onChartPointerUp,
    onChartWheel,
    minimapRef,
    onMinimapClick,
    onThumbPointerDown,
    onThumbPointerMove,
    onThumbPointerUp,
    thumbLeftPct,
    thumbWidthPct,
  };
}
