/** An order's lines in the product hierarchy: each line under its parent line (parent_id), depth first, numbered
 * 1, 1.1, 1.1.1 ... A line whose parent isn't in the list sits at the top. */
export function lineTree<T extends { id: number; parent_id?: number | null }>(rows: T[]): { row: T; depth: number; number: string }[] {
  const ids = new Set(rows.map((r) => r.id));
  const children = new Map<number | null, T[]>();
  for (const r of rows) {
    const parent = r.parent_id != null && ids.has(r.parent_id) && r.parent_id !== r.id ? r.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), r]);
  }
  const out: { row: T; depth: number; number: string }[] = [];
  const seen = new Set<number>();
  const walk = (parent: number | null, depth: number, prefix: string) => {
    (children.get(parent) ?? []).forEach((r, i) => {
      if (seen.has(r.id)) return;
      seen.add(r.id);
      const number = prefix ? `${prefix}.${i + 1}` : String(i + 1);
      out.push({ row: r, depth, number });
      walk(r.id, depth + 1, number);
    });
  };
  walk(null, 1, "");
  for (const r of rows) if (!seen.has(r.id)) out.push({ row: r, depth: 1, number: String(out.length + 1) });  // a loop - never drop a line
  return out;
}
