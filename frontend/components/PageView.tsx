"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Box } from "@/lib/api";
import { closeUp, reading } from "@/lib/places";

const A4 = 842 / 595;

type Props = {
  src: string;
  alt: string;
  boxes: Box[];
  quotes: string[];
  person: boolean;
  view?: "close" | "whole" | "reading";
};

/** A page image with the lines that were read drawn over it, scrolled so they can be seen. */
export function PageView({ src, alt, boxes, quotes, person, view = "close" }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const settled = useRef(false);
  const [{ width, height }, setSize] = useState({ width: 0, height: 0 });
  const [ratio, setRatio] = useState(A4);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    const element = frame.current;
    if (!element) return;
    const observer = new ResizeObserver(() =>
      setSize({ width: element.clientWidth, height: element.clientHeight }),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const { zoom, left, top } =
    view === "reading"
      ? reading(width)
      : closeUp(view === "whole" ? [] : boxes, ratio, width, height);
  const share = view === "whole" && width ? Math.min(1, height / (width * ratio)) : zoom;

  useLayoutEffect(() => {
    if (!width) return;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const behavior = settled.current && !calm ? "smooth" : "instant";
    frame.current?.scrollTo({ left, top, behavior });
    settled.current = true;
  }, [left, top, share, width]);

  if (missing) {
    return (
      <div className="grid h-full content-center justify-items-center gap-3 overflow-auto bg-deep p-6 text-center">
        <p role="alert">This page couldn&apos;t be shown.</p>
        {quotes.length > 0 && <p>The system read “{quotes.join("”, “")}” from it.</p>}
        <button type="button" onClick={() => setMissing(false)} className="turn">
          Try again
        </button>
      </div>
    );
  }
  return (
    <div
      ref={frame}
      role="region"
      aria-label={alt}
      tabIndex={0}
      className="h-full overflow-auto overscroll-contain bg-deep -outline-offset-4"
    >
      <div className="relative mx-auto bg-white" style={{ width: `${share * 100}%` }}>
        {/* A private page from the API, at whatever size the PDF was: nothing for next/image to do. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={src}
          alt={alt}
          className="block w-full"
          style={{ aspectRatio: `1 / ${ratio}` }}
          onLoad={({ currentTarget: { naturalWidth, naturalHeight } }) =>
            naturalWidth && setRatio(naturalHeight / naturalWidth)
          }
          onError={() => setMissing(true)}
        />
        {boxes.map((box) => (
          <span
            key={`${box.x0} ${box.y0}`}
            aria-hidden
            className={`mark absolute -mx-1 -my-0.5 box-content border-b-2 px-1 py-0.5 ${
              person ? "border-amber-ink bg-amber" : "border-petrol bg-aqua"
            }`}
            style={{
              left: `${box.x0 * 100}%`,
              top: `${box.y0 * 100}%`,
              width: `${(box.x1 - box.x0) * 100}%`,
              height: `${(box.y1 - box.y0) * 100}%`,
            }}
          />
        ))}
      </div>
    </div>
  );
}
