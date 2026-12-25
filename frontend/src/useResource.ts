import { useCallback, useEffect, useRef, useState } from "react";
import { httpStatusOf } from "./api";

export type Resource<T> =
  | { status: "loading"; data: T | null; error: null; errorStatus: null }
  | { status: "error"; data: T | null; error: string; errorStatus: number | null }
  | { status: "ready"; data: T; error: null; errorStatus: null };

/** Loads once on mount; `reload()` refetches. Each resource has its own loading/error state. */
export function useResource<T>(loader: () => Promise<T>): [Resource<T>, () => void] {
  const [state, setState] = useState<Resource<T>>({ status: "loading", data: null, error: null, errorStatus: null });
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const seq = useRef(0);

  const reload = useCallback(() => {
    const mine = ++seq.current;
    setState((prev) => ({ status: "loading", data: prev.data, error: null, errorStatus: null }));
    loaderRef.current().then(
      (data) => {
        if (mine === seq.current) setState({ status: "ready", data, error: null, errorStatus: null });
      },
      (err: unknown) => {
        if (mine === seq.current) {
          setState((prev) => ({
            status: "error",
            data: prev.data,
            error: err instanceof Error ? err.message : "Request failed",
            // the real HTTP status (0 = network failure); null for non-API errors
            errorStatus: httpStatusOf(err),
          }));
        }
      },
    );
  }, []);

  useEffect(() => {
    reload();
    return () => {
      seq.current++; // ignore results after unmount
    };
  }, [reload]);

  return [state, reload];
}
