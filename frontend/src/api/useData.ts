/** Lists that come up fast, however long they are.
 *
 *  useList        the rows read last are shown at once (client.ts read cache) and refreshed behind them; the first
 *                 time, the first page comes first (?limit=) and the rest follows - the screen is usable while it loads
 *  useIncremental only the rows near the screen are drawn; more as the user scrolls (a page of thousands of cards
 *                 otherwise takes seconds to draw)
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { peek, request } from "./client";

export type ListState = "loading" | "partial" | "done" | "error";

export function useList<T>(path: string | null, firstPage = 60): { rows: T[]; state: ListState; reload: () => void } {
  const [rows, setRows] = useState<T[]>(() => (path ? peek<T[]>(path) ?? [] : []));
  const [state, setState] = useState<ListState>(() => (path && peek<T[]>(path) ? "done" : "loading"));
  const turn = useRef(0);

  const reload = useCallback(() => {
    if (!path) return;
    const mine = ++turn.current;
    const fresh = (data: T[], next: ListState) => {
      if (turn.current !== mine) return; // a newer load (or another path) has taken over
      setRows(data);
      setState(next);
    };
    const all = () => request<T[]>(path).then((data) => fresh(data, "done"));
    const known = peek<T[]>(path);
    if (known) {
      fresh(known, "done");
      all().catch(() => undefined); // shown already - a failed refresh keeps what is there
      return;
    }
    const sep = path.includes("?") ? "&" : "?";
    request<T[]>(`${path}${sep}limit=${firstPage}`)
      .then((head) => {
        if (head.length < firstPage) return fresh(head, "done");
        fresh(head, "partial");
        return all();
      })
      .catch(() => {
        if (turn.current === mine) setState((s) => (s === "partial" ? "partial" : "error"));
      });
  }, [path, firstPage]);

  useEffect(reload, [reload]);
  return { rows, state, reload };
}

/** The first `step` items, then `step` more each time the sentinel (put it after the list) comes near the screen. */
export function useIncremental<T>(items: T[], step = 40, resetKey: unknown = null): { visible: T[]; hasMore: boolean; sentinel: (el: Element | null) => void; showAll: () => void } {
  const [count, setCount] = useState(step);
  const observer = useRef<IntersectionObserver | null>(null);
  useEffect(() => setCount(step), [resetKey, step]); // a new filter or search starts at the top again
  const total = items.length;
  const sentinel = useCallback(
    (el: Element | null) => {
      observer.current?.disconnect();
      if (!el || typeof IntersectionObserver === "undefined") return;
      observer.current = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) setCount((c) => Math.min(total, c + step));
        },
        { rootMargin: "600px" }
      );
      observer.current.observe(el);
    },
    // observed afresh after each batch: a sentinel still near the screen reports again and the next batch follows
    [total, step, count]
  );
  useEffect(() => () => observer.current?.disconnect(), []);
  return { visible: items.slice(0, count), hasMore: count < total, sentinel, showAll: () => setCount(total) };
}
