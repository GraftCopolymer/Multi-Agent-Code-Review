import { useCallback, useEffect, useRef } from "react";
import type { ReactNode } from "react";
import "./ThinHScroll.css";

/**
 * 横向自绘细滚动条容器：隐藏原生滚动条，底部叠加 3px 轨道，
 * 滑块按可见比例定宽并随滚动移动（与执行页工具 chip 行同款交互）。
 */
export function ThinHScroll({
  children,
  className,
  ariaLabel,
}: {
  children: ReactNode;
  className?: string;
  ariaLabel?: string;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const thumbRef = useRef<HTMLSpanElement>(null);

  const update = useCallback(() => {
    const scroller = scrollerRef.current;
    const wrap = wrapRef.current;
    const thumb = thumbRef.current;
    if (!scroller || !wrap || !thumb) return;
    const max = scroller.scrollWidth - scroller.clientWidth;
    const overflow = max > 1;
    wrap.classList.toggle("is-scrollable", overflow);
    if (!overflow) return;
    const track = wrap.clientWidth;
    const width = Math.max(28, (scroller.clientWidth / scroller.scrollWidth) * track);
    thumb.style.width = `${width}px`;
    const x = (scroller.scrollLeft / max) * (track - width);
    thumb.style.transform = `translateX(${x}px)`;
  }, []);

  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    scroller.addEventListener("scroll", update, { passive: true });
    const observer = new ResizeObserver(update);
    observer.observe(scroller);
    update();
    return () => {
      scroller.removeEventListener("scroll", update);
      observer.disconnect();
    };
  }, [update]);

  return (
    <div ref={wrapRef} className={`thin-hscroll ${className ?? ""}`}>
      <div ref={scrollerRef} className="thin-hscroll-scroller" role="list" aria-label={ariaLabel}>
        {children}
      </div>
      <div className="thin-hscroll-track" aria-hidden>
        <span ref={thumbRef} className="thin-hscroll-thumb" />
      </div>
    </div>
  );
}
