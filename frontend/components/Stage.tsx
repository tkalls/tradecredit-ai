"use client";

import { useState } from "react";
import { pageImage, type Detail } from "@/lib/api";
import { openPanes, type Opened, type Pane } from "@/lib/places";
import { documentName, flagged } from "@/lib/words";
import { PageView } from "./PageView";

type Props = { detail: Detail; opened: Opened; onOpen: (next: Opened) => void };

/** The documents, open at the lines behind whatever is picked on the right. */
export function Stage({ detail, opened, onOpen }: Props) {
  const { panes, person } = openPanes(detail, opened);
  const toCheck = new Set([
    ...flagged(detail.fields).map((field) => field.place?.document),
    ...(detail.state === "NEEDS_REVIEW_EXTRACTION"
      ? detail.alerts.map((alert) => alert.place?.document)
      : []),
  ]);
  return (
    <>
      <nav aria-label="Pick a document" className="flex shrink-0 gap-1 overflow-x-auto pt-1 lg:-mx-1 lg:px-1">
        {detail.documents.map(({ name }) => {
          const showing = panes.some((pane) => pane.document === name);
          return (
            <button
              key={name}
              type="button"
              aria-pressed={showing}
              onClick={() => onOpen({ kind: "page", document: name, page: 1 })}
              className={`flex items-center gap-1.5 rounded-t-md px-3.5 py-1.5 text-sm whitespace-nowrap ${
                showing ? "bg-white font-semibold text-ink" : "text-foam hover:text-white"
              }`}
            >
              {documentName(name)}
              {toCheck.has(name) && (
                <>
                  <span aria-hidden className="size-2.5 rounded-full border border-ink bg-amber" />
                  <span className="sr-only">, needs checking</span>
                </>
              )}
            </button>
          );
        })}
      </nav>
      <div className="grid min-h-0 flex-1 auto-rows-[minmax(8rem,1fr)] gap-2 overflow-y-auto">
        {panes.map((pane) => (
          <Sheet
            key={`${pane.document} ${pane.page}`}
            pane={pane}
            person={person}
            detail={detail}
            onOpen={onOpen}
          />
        ))}
        {panes.length === 0 && (
          <p className="grid place-items-center bg-deep p-8 text-center text-lg text-balance">
            There is no line to show for this one. Open any document above to look for it.
          </p>
        )}
      </div>
    </>
  );
}

type SheetProps = { pane: Pane; person: boolean } & Pick<Props, "detail" | "onOpen">;

/** One page with its name on top. */
function Sheet({ pane, person, detail, onOpen }: SheetProps) {
  const [whole, setWhole] = useState(false);
  const { document, page, boxes, quotes, lost } = pane;
  const name = documentName(document);
  const pages = detail.documents.find(({ name }) => name === document)?.pages ?? 1;
  const turn = (to: number) => onOpen({ kind: "page", document, page: to });
  return (
    <section aria-label={name} className="flex min-h-0 flex-col">
      <div className="border-b border-rule bg-white px-3 py-1.5 text-ink [--ring:var(--color-petrol)]">
        <div className="flex flex-wrap gap-x-4 text-sm">
          <h2 className="mr-auto text-slate">
            {name}
            {pages > 1 && `, page ${page} of ${pages}`}
          </h2>
          {pages > 1 && (
            <>
              <button type="button" disabled={page <= 1} onClick={() => turn(page - 1)} className="turn">
                Previous page
              </button>
              <button type="button" disabled={page >= pages} onClick={() => turn(page + 1)} className="turn">
                Next page
              </button>
            </>
          )}
          {boxes.length > 0 && (
            <button type="button" onClick={() => setWhole(!whole)} className="turn">
              {whole ? "Close up" : "Whole page"}
            </button>
          )}
        </div>
        {quotes.length > 0 && <p className="sr-only">Marked on this page: {quotes.join("; ")}</p>}
        {lost.map((quote) => (
          <p key={quote} className="-mx-3 mt-1.5 -mb-1.5 bg-amber-wash px-3 py-1.5 text-amber-ink">
            Read as “{quote}”, but those words aren&apos;t on this page.
          </p>
        ))}
      </div>
      <div className="min-h-0 flex-1">
        <PageView
          src={pageImage(detail.id, document, page)}
          alt={`${name}, page ${page}`}
          boxes={boxes}
          quotes={quotes}
          person={person}
          view={whole ? "whole" : "close"}
        />
      </div>
    </section>
  );
}
