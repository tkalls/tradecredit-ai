"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState, type DragEvent } from "react";
import { ApiError, api } from "@/lib/api";
import { FILE_TYPES, fileProblem } from "@/lib/input";

export function Upload() {
  const [files, setFiles] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const client = useQueryClient();
  const upload = useMutation({
    mutationFn: api.upload,
    onSuccess: () => {
      setFiles([]);
      return client.invalidateQueries({ queryKey: ["applications"] });
    },
  });
  const problem = fileProblem(files);

  function choose(list: FileList | null) {
    upload.reset();
    if (list?.length) setFiles([...list]);
    if (picker.current) picker.current.value = "";
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    choose(event.dataTransfer.files);
  }

  return (
    <section
      aria-label="Upload a loan application"
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
      className={`rounded-lg border-2 border-dashed p-5 ${over ? "border-aqua bg-deep" : "border-tide"}`}
    >
      <input
        ref={picker}
        type="file"
        multiple
        accept={FILE_TYPES.join(",")}
        onChange={(event) => choose(event.target.files)}
        className="hidden"
        aria-hidden
        tabIndex={-1}
      />
      {files.length === 0 ? (
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <button type="button" onClick={() => picker.current?.click()} className="button-light">
            Choose files
          </button>
          <p className="max-w-[44ch] flex-1 basis-64 text-foam">
            Or drop a loan application here. Up to 10 files: the form, invoice, bank statement,
            financials and registration.
          </p>
        </div>
      ) : (
        <>
          <ul className="flex flex-wrap gap-x-5 gap-y-1">
            {files.map((file) => (
              <li key={file.name}>{file.name}</li>
            ))}
          </ul>
          <div className="mt-4 flex flex-wrap gap-3">
            <button
              type="button"
              disabled={problem !== null || upload.isPending}
              onClick={() => upload.mutate(files)}
              className="button-light"
            >
              {upload.isPending
                ? "Uploading"
                : `Upload ${files.length} ${files.length === 1 ? "file" : "files"}`}
            </button>
            <button type="button" onClick={() => setFiles([])} className="button-quiet">
              Clear
            </button>
          </div>
        </>
      )}
      <div role="status" className="empty:hidden mt-3">
        {problem}
        {upload.isError && uploadProblem(upload.error)}
        {upload.isSuccess && (
          <>
            Uploaded. The system is reading it now.{" "}
            <Link
              ref={focus}
              href={`/applications/${encodeURIComponent(upload.data.application_id)}`}
              className="font-medium underline underline-offset-4"
            >
              Open the application
            </Link>
          </>
        )}
      </div>
    </section>
  );
}

/** The button that was pressed is gone by now, so the keyboard moves on to the link. */
const focus = (link: HTMLAnchorElement | null) => link?.focus();

function uploadProblem(error: Error): string {
  return error instanceof ApiError && error.status === 422
    ? "These files were turned down. Check their names and types, then try again."
    : "The upload didn't go through. The files are still here, so try again.";
}
