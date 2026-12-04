import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, Paperclip, Upload, X } from "lucide-react";
import { useRef, useState } from "react";

import { api, errorText } from "../api/client";
import { keys, useAttachments } from "../api/hooks";
import { useToast } from "./ui/Toast";
import { formatBytes } from "../lib/format";
import { rawAttachmentUrl, uploadAttachment } from "../lib/upload";

export const MAX_FILE_BYTES = 25 * 1024 * 1024;

/** How many files an owner may have, and what to call it in messages ("A test case"). */
export interface Limit {
  max: number;
  noun: string;
}

/** Keep only files we can accept, telling the user about the rest. */
function acceptable(
  files: File[],
  room: number,
  limit: Limit,
  toast: ReturnType<typeof useToast>,
): File[] {
  const tooBig = files.filter((f) => f.size > MAX_FILE_BYTES);
  if (tooBig.length)
    toast(
      `${tooBig.map((f) => f.name).join(", ")}: larger than 25 MB`,
      "error",
    );
  const ok = files.filter((f) => f.size <= MAX_FILE_BYTES && f.size > 0);
  if (ok.length > room)
    toast(`${limit.noun} can have at most ${limit.max} files`, "error");
  return ok.slice(0, Math.max(room, 0));
}

function DropZone({
  onFiles,
  max,
  busy,
  disabled,
}: {
  onFiles: (files: File[]) => void;
  max: number;
  busy?: boolean;
  disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (!disabled) onFiles(Array.from(e.dataTransfer.files));
      }}
      className={`flex flex-col items-center gap-1.5 rounded-md border-2 border-dashed px-4 py-5 text-center ${over ? "border-brand bg-brand-soft" : "border-border"}`}
    >
      <Upload
        className={`size-5 ${busy ? "animate-pulse text-brand" : "text-muted"}`}
      />
      <p className="text-sm">
        Drop files here or{" "}
        <button
          type="button"
          disabled={disabled}
          className="font-medium text-brand underline disabled:opacity-50"
          onClick={() => input.current?.click()}
        >
          choose files
        </button>
      </p>
      <p className="text-xs text-muted">Up to {max} files, 25 MB each.</p>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        aria-label="Attach files"
        onChange={(e) => {
          onFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </div>
  );
}

function FileRow({
  name,
  size,
  href,
  onRemove,
}: {
  name: string;
  size: number;
  href?: string;
  onRemove?: () => void;
}) {
  return (
    <li className="flex items-center gap-2 px-3 py-2 text-sm">
      <FileText className="size-4 shrink-0 text-muted" />
      {href ? (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          className="min-w-0 flex-1 truncate text-brand hover:underline"
        >
          {name}
        </a>
      ) : (
        <span className="min-w-0 flex-1 truncate">{name}</span>
      )}
      <span className="text-xs whitespace-nowrap text-muted">
        {formatBytes(size)}
      </span>
      {onRemove && (
        <button
          type="button"
          aria-label={`Remove ${name}`}
          onClick={onRemove}
          className="rounded p-0.5 text-muted hover:bg-surface-2 hover:text-fg"
        >
          <X className="size-3.5" />
        </button>
      )}
    </li>
  );
}

/** Files picked for something not saved yet. The form uploads them after it is created. */
export function PendingFiles({
  files,
  onChange,
  limit,
}: {
  files: File[];
  onChange: (files: File[]) => void;
  limit: Limit;
}) {
  const toast = useToast();
  return (
    <div className="space-y-2">
      {files.length > 0 && (
        <ul className="divide-y divide-border rounded-md border border-border">
          {files.map((f, i) => (
            <FileRow
              key={`${f.name}-${i}`}
              name={f.name}
              size={f.size}
              onRemove={() => onChange(files.filter((_, j) => j !== i))}
            />
          ))}
        </ul>
      )}
      <DropZone
        max={limit.max}
        onFiles={(picked) =>
          onChange([
            ...files,
            ...acceptable(picked, limit.max - files.length, limit, toast),
          ])
        }
      />
    </div>
  );
}

/** Uploads each file; returns the names of those that failed. */
export async function uploadFiles(
  ownerType: string,
  ownerId: string,
  files: File[],
): Promise<string[]> {
  const failed: string[] = [];
  for (const file of files) {
    try {
      await uploadAttachment(ownerType, ownerId, file);
    } catch {
      failed.push(file.name);
    }
  }
  return failed;
}

/** Files on a saved item: listed with download links; editors can add and remove them. */
export function Files({
  ownerType,
  ownerId,
  limit,
  canEdit,
  compact,
}: {
  ownerType: string;
  ownerId: string;
  limit: Limit;
  canEdit: boolean;
  compact?: boolean;
}) {
  const { data: files = [], isPending } = useAttachments(ownerType, ownerId);
  const queryClient = useQueryClient();
  const toast = useToast();
  const refresh = () =>
    queryClient.invalidateQueries({
      queryKey: keys.attachments(ownerType, ownerId),
    });

  const upload = useMutation({
    mutationFn: async (picked: File[]) => {
      const failed = await uploadFiles(ownerType, ownerId, picked);
      if (failed.length)
        throw new Error(`Couldn't upload ${failed.join(", ")}`);
    },
    onSettled: refresh,
    onError: (e) => toast(errorText(e), "error"),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/attachments/${id}`, { method: "DELETE" }),
    onSettled: refresh,
    onError: (e) => toast(errorText(e), "error"),
  });

  if (isPending) return null;
  if (!files.length && !canEdit)
    return compact ? <p className="text-sm text-muted italic">None</p> : null;
  return (
    <div className="space-y-2">
      {files.length > 0 && (
        <ul className="divide-y divide-border rounded-md border border-border">
          {files.map((f) => (
            <FileRow
              key={f.id}
              name={f.filename}
              size={f.size}
              href={rawAttachmentUrl(f.id)}
              onRemove={canEdit ? () => remove.mutate(f.id) : undefined}
            />
          ))}
        </ul>
      )}
      {canEdit &&
        (compact ? (
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-sm font-medium text-brand hover:underline">
            <Paperclip className="size-3.5" />{" "}
            {upload.isPending ? "Uploading…" : "Attach files"}
            <input
              type="file"
              multiple
              hidden
              aria-label="Attach files"
              onChange={(e) => {
                const picked = acceptable(
                  Array.from(e.target.files ?? []),
                  limit.max - files.length,
                  limit,
                  toast,
                );
                if (picked.length) upload.mutate(picked);
                e.target.value = "";
              }}
            />
          </label>
        ) : (
          <DropZone
            max={limit.max}
            busy={upload.isPending}
            disabled={upload.isPending}
            onFiles={(picked) => {
              const ok = acceptable(
                picked,
                limit.max - files.length,
                limit,
                toast,
              );
              if (ok.length) upload.mutate(ok);
            }}
          />
        ))}
    </div>
  );
}
