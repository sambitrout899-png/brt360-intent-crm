import { useEffect, useRef, useState } from "react";
import {
  addProductImage,
  deleteProductImage,
  productImageUrl,
  saveProductFeatures,
  updateProductImage,
  type ProductFeature,
  type ProductImageMeta,
  type ProductPicture,
} from "../../api/client";
import { Modal } from "../ui/Overlay";

const MAX_IMAGES = 10;
const MAX_IMAGE_BYTES = 2 * 1024 * 1024;
const ACCEPT = "image/png,image/jpeg,image/gif,image/webp";

/** "400 Bad Request: {"detail": "..."}" -> the detail. */
function reason(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  const m = text.match(/^\d{3} [^:]*: (.*)$/s);
  if (m) {
    try {
      const detail = JSON.parse(m[1]).detail;
      if (typeof detail === "string") return detail;
      if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
    } catch {
      /* not JSON */
    }
  }
  return text;
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("The file could not be read"));
    reader.readAsDataURL(file);
  });
}

/** A product picture, fetched with the session. */
export function ProductImg({ product, image, className = "", onClick }: { product: string; image: ProductImageMeta; className?: string; onClick?: () => void }) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    productImageUrl(product, image.id)
      .then((u) => live && setSrc(u))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [product, image.id]);
  if (failed) return <div className={`flex items-center justify-center bg-slate-800 text-[10px] text-slate-500 ${className}`}>picture unavailable</div>;
  if (!src) return <div className={`animate-pulse bg-slate-800 ${className}`} />;
  const img = <img src={src} alt={image.caption || image.file_name} className={`object-cover ${className}`} />;
  return onClick ? (
    <button type="button" onClick={onClick} className="block" title={image.caption || image.file_name}>
      {img}
    </button>
  ) : (
    img
  );
}

/** A product's features and pictures - shown to everyone, edited by admins. */
export default function ProductContent({ p, admin, onChanged }: { p: ProductPicture; admin: boolean; onChanged?: () => void }) {
  const [editing, setEditing] = useState(false);
  const [rows, setRows] = useState<ProductFeature[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [viewing, setViewing] = useState<ProductImageMeta | null>(null);
  const [captions, setCaptions] = useState<Record<number, string>>({});
  const file = useRef<HTMLInputElement>(null);
  const features = p.features ?? [];
  const images = p.images ?? [];

  const done = (message: string) => {
    setNote(message);
    setError("");
    onChanged?.();
  };
  const run = async (work: () => Promise<unknown>, message: string) => {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await work();
      done(message);
      return true;
    } catch (e) {
      setError(reason(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const startEditing = () => {
    setRows(features.length ? features.map((f) => ({ title: f.title, detail: f.detail })) : [{ title: "", detail: "" }]);
    setEditing(true);
    setError("");
    setNote("");
  };
  const setRow = (i: number, patch: Partial<ProductFeature>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const move = (i: number, by: number) =>
    setRows((r) => {
      const j = i + by;
      if (j < 0 || j >= r.length) return r;
      const next = [...r];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
  const saveFeatures = async () => {
    if (await run(() => saveProductFeatures(p.name, rows), "Features saved")) setEditing(false);
  };

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    const list = Array.from(files);
    if (images.length + list.length > MAX_IMAGES) {
      setError(`A product can have up to ${MAX_IMAGES} pictures - it has ${images.length}.`);
      return;
    }
    const tooBig = list.find((f) => f.size > MAX_IMAGE_BYTES);
    if (tooBig) {
      setError(`${tooBig.name} is ${Math.round(tooBig.size / 1024)} KB - the limit is 2 MB.`);
      return;
    }
    await run(async () => {
      for (const f of list) await addProductImage(p.name, { file_name: f.name, content_base64: await readAsDataUrl(f) });
    }, list.length === 1 ? "Picture added" : `${list.length} pictures added`);
    if (file.current) file.current.value = "";
  };

  const btn = "rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:border-sky-500 hover:text-sky-300 disabled:opacity-50";
  const input = "w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100";

  return (
    <div className="grid gap-3 md:grid-cols-2">
      <section className="rounded-xl border border-slate-800 p-3 text-xs">
        <div className="mb-1.5 flex items-center gap-2">
          <p className="font-semibold text-slate-200">Features</p>
          {admin && !editing && (
            <button type="button" className={`${btn} ml-auto`} onClick={startEditing}>
              {features.length ? "✏️ Edit features" : "＋ Add features"}
            </button>
          )}
        </div>
        {!editing &&
          (features.length ? (
            <ul className="space-y-1">
              {features.map((f) => (
                <li key={f.id ?? f.title} className="text-slate-300">
                  <span className="text-emerald-400">✓</span> <span className="font-medium text-slate-200">{f.title}</span>
                  {f.detail && <span className="block pl-4 text-slate-400">{f.detail}</span>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-slate-500">No features listed yet{admin ? " - add the selling points customers should see." : "."}</p>
          ))}
        {editing && (
          <div className="space-y-2">
            {rows.map((r, i) => (
              <div key={i} className="flex gap-1.5 rounded-lg border border-slate-800 p-2">
                <div className="flex-1 space-y-1">
                  <input className={input} value={r.title} maxLength={200} placeholder="Feature, e.g. Unlimited data" onChange={(e) => setRow(i, { title: e.target.value })} />
                  <textarea className={input} rows={2} value={r.detail} maxLength={1000} placeholder="Details (optional)" onChange={(e) => setRow(i, { detail: e.target.value })} />
                </div>
                <div className="flex flex-col gap-1">
                  <button type="button" className="text-slate-400 hover:text-sky-300 disabled:opacity-30" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up">
                    ▲
                  </button>
                  <button type="button" className="text-slate-400 hover:text-sky-300 disabled:opacity-30" disabled={i === rows.length - 1} onClick={() => move(i, 1)} aria-label="Move down">
                    ▼
                  </button>
                  <button type="button" className="text-red-400 hover:text-red-300" onClick={() => setRows((x) => x.filter((_, j) => j !== i))} aria-label="Remove feature">
                    ✕
                  </button>
                </div>
              </div>
            ))}
            <div className="flex flex-wrap gap-1.5">
              <button type="button" className={btn} disabled={rows.length >= 30} onClick={() => setRows((x) => [...x, { title: "", detail: "" }])}>
                ＋ Another feature
              </button>
              <button type="button" className="ml-auto rounded-lg bg-sky-600 px-2.5 py-1 text-xs font-semibold text-white disabled:opacity-50" disabled={busy} onClick={saveFeatures}>
                {busy ? "Saving…" : "Save features"}
              </button>
              <button type="button" className={btn} disabled={busy} onClick={() => (setEditing(false), setError(""))}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-800 p-3 text-xs">
        <div className="mb-1.5 flex items-center gap-2">
          <p className="font-semibold text-slate-200">
            Pictures <span className="font-normal text-slate-500">{images.length ? `· ${images.length}` : ""}</span>
          </p>
          {admin && (
            <>
              <input ref={file} type="file" accept={ACCEPT} multiple className="hidden" onChange={(e) => upload(e.target.files)} />
              <button type="button" className={`${btn} ml-auto`} disabled={busy || images.length >= MAX_IMAGES} onClick={() => file.current?.click()}>
                {busy ? "Working…" : "🖼️ Add pictures"}
              </button>
            </>
          )}
        </div>
        {images.length ? (
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
            {images.map((img) => (
              <div key={img.id} className="space-y-1">
                <div className="relative">
                  <ProductImg product={p.name} image={img} className="h-20 w-full rounded-lg" onClick={() => setViewing(img)} />
                  {img.is_primary && <span className="absolute left-1 top-1 rounded bg-sky-600 px-1 text-[9px] font-semibold text-white">Main</span>}
                </div>
                {img.caption && <p className="truncate text-[10px] text-slate-400" title={img.caption}>{img.caption}</p>}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-slate-500">No pictures yet{admin ? " - PNG, JPEG, GIF or WebP, up to 2 MB each, 10 per product." : "."}</p>
        )}
      </section>

      {(error || note) && (
        <p className={`md:col-span-2 text-xs ${error ? "text-red-400" : "text-emerald-400"}`} role={error ? "alert" : "status"}>
          {error || note}
        </p>
      )}

      {viewing && (
        <Modal
          onClose={() => setViewing(null)}
          size="xl"
          title={viewing.caption || viewing.file_name}
          subtitle={`${p.name} · ${Math.round(viewing.size / 1024)} KB`}
          busy={busy}
          footer={
            admin ? (
              <div className="flex flex-wrap items-center gap-2">
                <input
                  className={`${input} max-w-xs`}
                  maxLength={300}
                  placeholder="Caption"
                  value={captions[viewing.id] ?? viewing.caption}
                  onChange={(e) => setCaptions((c) => ({ ...c, [viewing.id]: e.target.value }))}
                />
                <button
                  type="button"
                  className={btn}
                  disabled={busy}
                  onClick={() => run(() => updateProductImage(p.name, viewing.id, { caption: captions[viewing.id] ?? viewing.caption }), "Caption saved").then((ok) => ok && setViewing(null))}
                >
                  Save caption
                </button>
                {!viewing.is_primary && (
                  <button
                    type="button"
                    className={btn}
                    disabled={busy}
                    onClick={() => run(() => updateProductImage(p.name, viewing.id, { is_primary: true }), "Main picture changed").then((ok) => ok && setViewing(null))}
                  >
                    Make main picture
                  </button>
                )}
                <button
                  type="button"
                  className="ml-auto rounded-lg border border-red-500/40 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/10 disabled:opacity-50"
                  disabled={busy}
                  onClick={() => run(() => deleteProductImage(p.name, viewing.id), "Picture removed").then((ok) => ok && setViewing(null))}
                >
                  Remove picture
                </button>
              </div>
            ) : undefined
          }
        >
          <div className="flex justify-center">
            <ProductImg product={p.name} image={viewing} className="max-h-[70vh] w-auto rounded-lg !object-contain" />
          </div>
        </Modal>
      )}
    </div>
  );
}
