"use client";

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { ApiError, api } from "./api";
import { groupOf } from "./queue";

const WORKING_MS = 2_000;
const IDLE_MS = 15_000; // another officer may have acted
const DOWN_MS = 5_000;

type Loaded<T> = { data: T | undefined; trouble: string | null };

/** What was loaded last, and what's in the way of loading it now. */
function loaded<T>({ data, error, errorUpdateCount }: UseQueryResult<T>): Loaded<T> {
  if (isMissing(error)) return { data, trouble: "There is no application at this address." };
  // A retry clears the error while it runs, so without this the message would blink.
  const down = error !== null || (data === undefined && errorUpdateCount > 0);
  const trouble = down ? "The review service isn't answering. Trying again every few seconds." : null;
  return { data, trouble };
}

export function useQueue() {
  const query = useQuery({
    queryKey: ["applications"],
    queryFn: api.list,
    refetchInterval: ({ state }) => {
      if (state.status === "error") return DOWN_MS;
      const working = state.data?.items.some((item) => groupOf(item.state) === "working");
      return working ? WORKING_MS : IDLE_MS;
    },
  });
  return loaded(query);
}

export function useApplication(id: string) {
  const query = useQuery({
    queryKey: ["applications", id],
    queryFn: () => api.detail(id),
    retry: (count, error) => count < 1 && !isMissing(error),
    refetchOnWindowFocus: ({ state }) => !isMissing(state.error),
    refetchInterval: ({ state }) => {
      if (state.error) return isMissing(state.error) ? false : DOWN_MS;
      return state.data && groupOf(state.data.state) === "working" ? WORKING_MS : IDLE_MS;
    },
  });
  return loaded(query);
}

const isMissing = (error: unknown) => error instanceof ApiError && error.status === 404;
