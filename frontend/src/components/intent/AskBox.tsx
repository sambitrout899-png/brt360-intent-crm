import { humanizeCodes } from "../../intentLabels";
import { useEffect, useMemo, useRef, useState } from "react";
import { assistIntent, assistantUnderstand } from "../../api/client";
import type { AssistantInsight, AutopilotTask, IntentAssist, IntentContext, IntentDef } from "../../api/types";
import InsightAnswer from "./InsightAnswer";
import TaskPanel, { savedAutonomous } from "./TaskPanel";

/** "Say it in your own words": live understanding while typing (the same
 * classifier a submission uses), the matched action as a card, and other
 * plausible actions - Enter continues to that action's prefilled form. */
export default function AskBox({
  intents,
  context,
  initialText = "",
  compact = false,
  bare = false,
  onPick,
  onProcess,
}: {
  intents: IntentDef[];
  context?: IntentContext;
  initialText?: string;
  compact?: boolean;
  /** sits inside a card already - a plain field instead of the glowing frame */
  bare?: boolean;
  onPick: (code: string, text: string) => void;
  /** a request to set up a process (not to do one thing) goes to the Process Builder */
  onProcess?: (text: string) => void;
}) {
  const [text, setText] = useState(initialText);
  const [lastAssist, setAssist] = useState<IntentAssist | null>(null);
  const [thinking, setThinking] = useState(false);
  // a question is answered right here (the same analyst as Ask anything): from the data, KPIs, predictions, knowledge
  const [answer, setAnswer] = useState<{ q: string; insight: AssistantInsight | null; task?: AutopilotTask; journalId?: number } | null>(null);
  const [answering, setAnswering] = useState(false);
  // a question to act on ("customers at risk of churning: log a complaint for each") is answered and acted on here too
  const acting = !context?.entity_id && TASK.test(text.trim());
  const asking = QUESTION.test(text.trim()) || acting;
  const answerIt = (q = text) => {
    if (q.trim().length < 3 || answering) return;
    setText(q);
    setAnswering(true);
    assistantUnderstand(q.trim(), context)
      .then((out) => setAnswer({ q, insight: out.insight ?? null, task: out.route === "task" ? out.task : undefined, journalId: out.journal_id }))
      .catch(() => setAnswer({ q, insight: null }))
      .finally(() => setAnswering(false));
  };
  const ref = useRef<HTMLTextAreaElement>(null);
  const byCode = new Map(intents.map((i) => [i.code, i]));

  useEffect(() => {
    setTimeout(() => ref.current?.focus(), 30);
  }, []);

  const contextKey = JSON.stringify(context ?? null);
  const long = text.trim().length >= 4;
  useEffect(() => {
    if (!long) return;
    // Ask the AI only once typing pauses, and drop an answer that's out of date.
    const controller = new AbortController();
    const handle = setTimeout(() => {
      setThinking(true);
      assistIntent(text, JSON.parse(contextKey) ?? undefined, controller.signal)
        .then(setAssist)
        .catch(() => undefined)
        .finally(() => !controller.signal.aborted && setThinking(false));
    }, 700);
    return () => {
      controller.abort();
      clearTimeout(handle);
    };
  }, [text, long, contextKey]);

  // Instant answer while the AI catches up: the actions whose name, phrases
  // and examples share the most words with what is typed.
  const local = useMemo(() => (long ? localMatches(text, intents) : []), [text, long, intents]);
  // an answer for text that has since been cleared is not shown
  const assist = long ? lastAssist : null;
  const aiMatch = assist?.intent_type ? byCode.get(assist.intent_type) : undefined;
  const match = aiMatch ?? (local[0] && local[0].score >= 2 ? local[0].intent : undefined);
  const others = (aiMatch ? (assist?.suggestions ?? []).map((s) => byCode.get(s.intent_type)) : local.slice(match ? 1 : 0, 4).map((l) => l.intent))
    .filter((i): i is IntentDef => !!i && i.code !== match?.code);

  return (
    <div className={bare ? "space-y-4" : "space-y-3"}>
      <div className={bare ? "rounded-xl border border-slate-700 bg-slate-950/80 transition focus-within:border-sky-500" : "relative rounded-2xl bg-gradient-to-r from-sky-500/60 via-violet-500/60 to-fuchsia-500/60 p-[1px] shadow-lg shadow-sky-950/50"}>
        <div className={bare ? "flex items-start gap-3 px-4 py-3" : "flex items-start gap-3 rounded-2xl bg-slate-950 px-4 py-3"}>
          <span className={bare ? "pt-0.5 text-lg" : "pt-1 text-xl"}>✨</span>
          <textarea
            ref={ref}
            value={text}
            rows={bare ? 3 : 2}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && asking) {
                e.preventDefault();
                answerIt();
              } else if (e.key === "Enter" && !e.shiftKey && match) {
                e.preventDefault();
                onPick(match.code, text);
              }
            }}
            placeholder="Ask or tell me anything - “how many open tickets?”, “what is our MRR?”, “quote Fiber 800 for Acme with 5% off”"
            className={`w-full resize-none bg-transparent text-slate-100 outline-none focus-visible:outline-none placeholder:text-slate-500 ${compact ? "text-sm" : bare ? "text-[15px] leading-relaxed" : "text-base"}`}
          />
          {thinking && <span title="Checking with the AI" className="mt-2 h-2 w-2 shrink-0 animate-pulse rounded-full bg-sky-400" />}
        </div>
      </div>

      {asking && (!answer || answer.q !== text) && (
        <button onClick={() => answerIt()} disabled={answering}
          className="flex w-full items-center gap-3 rounded-xl border border-teal-500/40 bg-teal-500/10 p-3 text-left transition hover:bg-teal-500/20 disabled:opacity-60">
          <span className="text-2xl">💬</span>
          <span className="min-w-0 flex-1">
            <span className="block text-[10px] font-bold uppercase tracking-wide text-teal-300">{acting ? "A question to act on" : "A question"}</span>
            <span className="block text-sm font-semibold text-slate-100">
              {answering ? "Working it out from your data…" : acting ? "Find the records and do it for each one" : "Answer it from your data"}
            </span>
            <span className="block truncate text-xs text-slate-400">
              {acting ? "Safe steps run by themselves. Money, endings, decisions and customer contact wait for your OK." : "Counts, totals, trends, KPIs, predictions, any record - computed with what you may see"}
            </span>
          </span>
          <span className="rounded-lg bg-teal-600 px-3 py-1.5 text-xs font-bold text-white">{acting ? "Go ↵" : "Answer ↵"}</span>
        </button>
      )}
      {answer && answer.q === text && (answer.insight
        ? <InsightAnswer insight={answer.insight} onAsk={(q) => answerIt(q)} />
        : <p className="text-xs text-slate-400">I couldn't answer that from your data - try naming what to count (“open tickets this week”), or pick an action below.</p>)}
      {answer && answer.q === text && answer.task && answer.journalId !== undefined && (
        <TaskPanel key={answer.journalId} task={answer.task} journalId={answer.journalId} autonomous={savedAutonomous()} />
      )}

      {onProcess && PROCESS.test(text) && (
        <button
          onClick={() => onProcess(text)}
          className="flex w-full items-center gap-3 rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-left transition hover:bg-emerald-500/20"
        >
          <span className="text-2xl">🏗️</span>
          <span className="min-w-0 flex-1">
            <span className="block text-[10px] font-bold uppercase tracking-wide text-emerald-400">This sounds like a new process</span>
            <span className="block text-sm font-semibold text-slate-100">Set it up with the Process Builder</span>
            <span className="block truncate text-xs text-slate-400">Approvals, flows and page changes - I'll ask what I can't tell, rehearse it, and build it on your consent</span>
          </span>
          <span className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white">Build it →</span>
        </button>
      )}

      {match && (
        <button
          onClick={() => onPick(match.code, text)}
          className="flex w-full items-center gap-3 rounded-xl border border-sky-500/40 bg-sky-500/10 p-3 text-left transition hover:bg-sky-500/20"
        >
          <span className="text-2xl">{match.icon}</span>
          <span className="min-w-0 flex-1">
            <span className="block text-[10px] font-bold uppercase tracking-wide text-sky-400">I think you want to</span>
            <span className="block text-sm font-semibold text-slate-100">{match.label}</span>
            <span className="block truncate text-xs text-slate-400">{match.description}</span>
          </span>
          <span className="hidden text-right sm:block">
            <span className="block h-1.5 w-20 overflow-hidden rounded-full bg-slate-800">
              <span className="block h-full rounded-full bg-sky-400" style={{ width: `${aiMatch ? Math.round((assist?.confidence ?? 0) * 100) : 50}%` }} />
            </span>
            <span className="text-[10px] text-slate-500">{aiMatch ? `${Math.round((assist?.confidence ?? 0) * 100)}% sure` : "quick match"}</span>
          </span>
          <span className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-bold text-white">Continue ↵</span>
        </button>
      )}

      {assist && !match && assist.rationale && !thinking && (
        <p className="text-xs text-slate-400">{others.length ? "Not sure yet - did you mean one of these?" : humanizeCodes(assist.rationale)}</p>
      )}

      {others.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {match && <span className="self-center text-xs text-slate-500">or</span>}
          {others.map((i) => (
            <button
              key={i.code}
              onClick={() => onPick(i.code, text)}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-300 hover:border-violet-500 hover:text-violet-200"
            >
              {i.icon} {i.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// "set up / automate a ... process", "X needs approval from Y", "whenever X, notify Y" - configuring, not doing
const PROCESS =
  /\b(?:set\s*up|setup|create|build|design|define|configure|automate|introduce|implement|need|want|require)\b[^.]{0,60}\b(?:process|workflow|approval\s+(?:rule|process|chain|matrix|flow)|automation|journey)\b|\bneeds?\s+(?:\w+\s+){0,4}?approval\s+(?:from|by)\b|\bmust\s+be\s+approved\s+by\b|\b(?:whenever|every\s+time)\b[^.]{0,80}\b(?:notify|assign|alert|email|inform)\b/i;

// a question about the business (not "how do I ..." - that is an action to pick)
const QUESTION =
  /^(?!how\s+(?:do|can|should|to)\b)(?:how\s+(?:many|much)|what|what's|which|who|whose|where|when|is|are|was|were|do|does|did|show|list|give\s+me|tell\s+me|top\s+\d+|total|average|any)\b|\?$/i;

// a set of records and something to do to each ("... for each", "... to all customers who ...", "<question>: <do this>")
const TASK = /\b(?:for|to|on)\s+(?:each|every|all)\b|\beach\s+of\s+them\b|\b(?:for|to)\s+them\b|^[^:?]{6,}[:?]\s*(?:please\s+)?(?:send|open|raise|log|create|add|assign|generate|offer|notify|remind|schedule|book|escalate|call|run|check)\b/i;

const STOP = new Set(["a", "an", "the", "to", "for", "of", "on", "in", "and", "or", "with", "this", "that", "it", "is", "my", "me", "i", "please", "new"]);

function words(text: string): string[] {
  return text.toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length > 1 && !STOP.has(w));
}

function localMatches(text: string, intents: IntentDef[]): { intent: IntentDef; score: number }[] {
  const typed = new Set(words(text));
  if (typed.size === 0) return [];
  return intents
    .map((intent) => {
      const label = new Set(words(intent.label));
      const rest = new Set(words(`${intent.phrases.join(" ")} ${intent.examples.join(" ")} ${intent.description}`));
      let score = 0;
      for (const w of typed) score += label.has(w) ? 2 : rest.has(w) ? 0.5 : 0;
      return { intent, score };
    })
    .filter((m) => m.score >= 1)
    .sort((a, b) => b.score - a.score);
}
