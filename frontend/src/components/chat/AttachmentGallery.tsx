"use client";

/**
 * 展示助手生成的图片和文件附件，提供预览、放大、重试与下载操作。
 * 图片加载失败时保留明确状态，附件元数据由后端响应提供。
 */

import { useEffect, useId, useRef, useState } from "react";
import { Download, Expand, FileText, ImageOff, RotateCcw, X } from "lucide-react";
import { Attachment } from "@/lib/types";

function AttachmentImage({ attachment, enlarged = false, failed, onError }: { attachment: Attachment; enlarged?: boolean; failed: boolean; onError: () => void }) {
  if (failed) {
    return (
      <div role="status" className="flex h-full min-h-40 flex-col items-center justify-center gap-2 p-6 text-sm text-gray-500">
        <ImageOff size={24} aria-hidden="true" />
        <span>图片加载失败，可尝试重试或下载查看</span>
      </div>
    );
  }
  return (
    // API 附件没有固定的固有尺寸，使用容器样式控制展示比例。
    // eslint-disable-next-line @next/next/no-img-element
    <img src={attachment.url} alt={attachment.title} onError={onError} loading={enlarged ? "eager" : "lazy"}
      className={enlarged ? "max-h-[75vh] max-w-full object-contain" : "h-full w-full object-contain"} />
  );
}

export default function AttachmentGallery({ attachments }: { attachments: Attachment[] }) {
  const [selected, setSelected] = useState<Attachment | null>(null);
  const [retryCounts, setRetryCounts] = useState<Record<string, number>>({});
  const [failedIds, setFailedIds] = useState<string[]>([]);
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    if (!selected) return;
    const element = dialog.current;
    if (!element) return;
    element.showModal();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      element.close();
      document.body.style.overflow = previousOverflow;
    };
  }, [selected]);
  if (!attachments.length) return null;
  return (
    <section aria-label="附件" className="mt-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {attachments.map((attachment) => (
          <figure key={attachment.id} className="min-w-0">
            {attachment.kind === "document" ? (
              <div className="flex min-h-20 items-center gap-3 rounded-md border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2">
                <FileText size={22} className="shrink-0 text-[var(--info)]" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-[var(--ink)]" title={attachment.title}>{attachment.title}</div>
                  <div className="truncate text-xs text-[var(--muted)]" title={attachment.fileName}>{attachment.fileName ?? attachment.title}</div>
                </div>
                <a href={attachment.downloadUrl} download={attachment.fileName || undefined} title={`下载 ${attachment.title}`} aria-label={`下载 ${attachment.title}`} className="icon-button shrink-0"><Download size={16} aria-hidden="true" /></a>
              </div>
            ) : <>
            <button type="button" onClick={() => setSelected(attachment)} title={`放大查看 ${attachment.title}`} aria-label={`放大查看 ${attachment.title}`}
              className="group relative block aspect-video w-full overflow-hidden rounded-lg bg-gray-50 ring-1 ring-gray-200 hover:ring-blue-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500">
              <AttachmentImage key={`${attachment.url}-${retryCounts[attachment.id] ?? 0}`} attachment={attachment} failed={failedIds.includes(attachment.id)} onError={() => setFailedIds((prev) => prev.includes(attachment.id) ? prev : [...prev, attachment.id])} />
              <span className="absolute bottom-2 right-2 rounded bg-white/90 p-1.5 text-gray-600 group-hover:text-blue-600"><Expand size={15} aria-hidden="true" /></span>
            </button>
            {failedIds.includes(attachment.id) && <button type="button" onClick={() => { setFailedIds((prev) => prev.filter((id) => id !== attachment.id)); setRetryCounts((prev) => ({ ...prev, [attachment.id]: (prev[attachment.id] ?? 0) + 1 })); }} className="mt-2 inline-flex min-h-10 items-center gap-1 rounded-md border border-[var(--hairline)] px-3 text-xs text-[var(--body)]"><RotateCcw size={14} aria-hidden="true" />重试加载 {attachment.title}</button>}
            <figcaption className="mt-2 flex items-center gap-2 text-xs">
              <span className="min-w-0 flex-1 truncate text-gray-600" title={attachment.title}>{attachment.title}</span>
              <a href={attachment.downloadUrl} download={attachment.fileName || undefined} title={`下载 ${attachment.title}`} aria-label={`下载 ${attachment.title}`} className="rounded p-1 text-gray-500 hover:bg-gray-100 hover:text-blue-600 focus-visible:outline-2 focus-visible:outline-blue-500"><Download size={15} aria-hidden="true" /></a>
            </figcaption>
            </>}
          </figure>
        ))}
      </div>
      {selected && (
        <dialog ref={dialog} aria-labelledby={titleId}
          onCancel={(event) => { event.preventDefault(); setSelected(null); }}
          onClose={() => setSelected(null)}
          onClick={(event) => { if (event.target === event.currentTarget) setSelected(null); }}
          className="fixed inset-0 m-0 h-dvh max-h-none w-screen max-w-none items-center justify-center bg-transparent p-4 open:flex backdrop:bg-black/70">
          <div className="max-h-full w-full max-w-5xl overflow-auto rounded-lg bg-white p-3 shadow-xl">
            <div className="mb-3 flex items-center gap-3">
              <h2 id={titleId} className="min-w-0 flex-1 truncate text-sm font-medium text-gray-800">{selected.title}</h2>
              <a href={selected.downloadUrl} download title={`下载 ${selected.title}`} aria-label={`下载 ${selected.title}`} className="rounded p-2 text-gray-600 hover:bg-gray-100"><Download size={18} aria-hidden="true" /></a>
              <button type="button" autoFocus onClick={() => setSelected(null)} title="关闭图片预览" aria-label="关闭图片预览" className="rounded p-2 text-gray-600 hover:bg-gray-100"><X size={20} aria-hidden="true" /></button>
            </div>
            <div className="flex min-h-40 items-center justify-center bg-gray-50"><AttachmentImage key={selected.url} attachment={selected} enlarged failed={failedIds.includes(selected.id)} onError={() => setFailedIds((prev) => prev.includes(selected.id) ? prev : [...prev, selected.id])} /></div>
          </div>
        </dialog>
      )}
    </section>
  );
}
