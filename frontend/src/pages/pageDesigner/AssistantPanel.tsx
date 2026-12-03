import { useEffect, useRef, useState } from "react";
import type { PageLayout } from "../../api/client";
import { GHOST, clean } from "./kit";
import { studio, type AssistPlan, type StudioState } from "./studioApi";

type Turn = { role: "user" | "assistant"; text: string; plan?: AssistPlan; picked?: boolean[]; done?: boolean };

/** The page's assistant: say what the page should be - it proposes the changes (fields, links, joined fields, related lists,
 * tabs, columns, buttons that run intents, page events, roles, rules), you review them, and they are made in the draft as the
 * intent INT-103 (audited; published only when you say so). It knows the record's relationships and remembers the conversation. */
export default function AssistantPanel({ pageKey, layout, dirty, saveFirst, onApplied, suggestions }: {
  pageKey: string; layout: PageLayout; dirty: boolean; saveFirst: () => Promise<boolean>;
  onApplied: (state: StudioState) => void; suggestions: string[];
}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => setTurns([]), [pageKey]);
  // scroll only the chat - scrollIntoView would also scroll the studio's own (overflow-hidden) panels and shift the screen
  useEffect(() => {
    const el = list.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [turns, busy]);

  const ask = async (message: string) => {
    if (!message.trim() || busy) return;
    setBusy(true);
    setText("");
    const history = turns.slice(-16).map((t) => ({ role: t.role, text: String(t.text ?? "").slice(0, 1000) }));
    setTurns((t) => [...t, { role: "user", text: message }]);
    try {
      const raw = await studio.plan(pageKey, message.slice(0, 4000), history, layout);
      const ops = Array.isArray(raw?.ops) ? raw.ops : [];
      const plan: AssistPlan = {
        ops, engine: raw?.engine === "ai" ? "ai" : "rules", reply: typeof raw?.reply === "string" ? raw.reply : "",
        // one line per change - the checklist ticks change i against line i
        preview: ops.map((o, j) => (typeof raw?.preview?.[j] === "string" ? raw.preview[j] : String(o.op ?? "change").replace(/_/g, " "))),
      };
      // the assistant's own words: what it will do, answers to questions, and what it didn't understand or can't do
      const reply = plan.reply || (plan.ops.length
        ? "Here's what I'll change - untick anything you don't want:"
        : "I couldn't turn that into a change. Put each change on its own line, or ask “what can I show from related records?”");
      setTurns((t) => [...t, { role: "assistant", text: reply, plan: plan.ops.length ? plan : undefined, picked: plan.ops.map(() => true) }]);
    } catch (e) {
      setTurns((t) => [...t, { role: "assistant", text: clean(e) }]);
    } finally {
      setBusy(false);
    }
  };

  const apply = async (i: number) => {
    const turn = turns[i];
    if (!turn.plan) return;
    setBusy(true);
    try {
      if (dirty && !(await saveFirst())) return;
      const ops = turn.plan.ops.filter((_, j) => turn.picked?.[j]);
      const out = await studio.apply(pageKey, ops, turns.slice(0, i).reverse().find((t) => t.role === "user")?.text ?? "");
      setTurns((t) => t.map((x, j) => (j === i ? { ...x, done: true } : x)).concat({
        role: "assistant", text: ops.some((o) => o.op === "publish") ? "Done - and published: users get it now." : "Done - it is in the draft. Publish when you're happy.",
      }));
      onApplied(out.state);
    } catch (e) {
      setTurns((t) => [...t, { role: "assistant", text: clean(e) }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div ref={list} className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
        {turns.length === 0 && (
          <div className="space-y-2">
            <p className="text-xs text-slate-400">Tell me what this page should do - I know its fields, what it is related to, and the intents and flows its buttons can run.</p>
            <div className="flex flex-wrap gap-1">
              {suggestions.map((s) => (
                <button key={s} type="button" onClick={() => ask(s)} className="rounded-full border border-violet-500/30 bg-violet-500/5 px-2 py-0.5 text-left text-[11px] text-violet-200 hover:border-violet-400">{s}</button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t, i) => (
          <div key={i} className={t.role === "user" ? "ml-6 rounded-lg bg-sky-600/20 px-2.5 py-1.5 text-xs text-sky-100" : "mr-2 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"}>
            <p className="whitespace-pre-line">{t.text}</p>
            {t.plan && (
              <div className="mt-1.5 space-y-1">
                {t.plan.preview.map((line, j) => (
                  <label key={j} className={`flex items-start gap-1.5 ${t.done ? "opacity-60" : ""}`}>
                    <input type="checkbox" disabled={t.done} className="mt-0.5 accent-violet-500" checked={!!t.picked?.[j]}
                      onChange={(e) => setTurns((all) => all.map((x, k) => (k === i ? { ...x, picked: x.picked?.map((p, m) => (m === j ? e.target.checked : p)) } : x)))} />
                    <span>{line}</span>
                  </label>
                ))}
                {!t.done && (
                  <div className="flex justify-end gap-1 pt-1">
                    <button type="button" className={GHOST} onClick={() => setTurns((all) => all.map((x, k) => (k === i ? { ...x, done: true, plan: undefined } : x)))}>Not now</button>
                    <button type="button" disabled={busy || !t.picked?.some(Boolean)} onClick={() => apply(i)}
                      className="rounded-md bg-violet-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-violet-500 disabled:opacity-40">
                      Apply {t.picked?.filter(Boolean).length ?? 0} to the draft
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
        {busy && <p className="text-[11px] text-violet-300">Thinking…</p>}
      </div>
      <form className="border-t border-slate-800 p-2" onSubmit={(e) => (e.preventDefault(), ask(text))}>
        <textarea value={text} rows={2} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && (e.preventDefault(), ask(text))}
          placeholder="e.g. show the customer's segment and list the related work orders with status; put Billing on a Finance tab"
          className="w-full resize-none rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-violet-500" />
        <div className="mt-1 flex items-center justify-between">
          <span className="text-[10px] text-slate-500">Enter to send · Shift+Enter new line · runs as INT-103</span>
          <button type="submit" disabled={busy || !text.trim()} className="rounded-md bg-violet-600 px-3 py-1 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-40">Ask</button>
        </div>
      </form>
    </div>
  );
}
