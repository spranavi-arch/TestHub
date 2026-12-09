import Mention from "@tiptap/extension-mention";
import { Placeholder } from "@tiptap/extensions";
import { EditorContent, ReactRenderer, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import type {
  SuggestionKeyDownProps,
  SuggestionProps,
} from "@tiptap/suggestion";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { MessageSquare } from "lucide-react";
import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";

import { api, errorText } from "../api/client";
import { keys, useComments, useMembers } from "../api/hooks";
import type { Comment, CommentOwner } from "../api/types";
import { formatDateTime, timeAgo } from "../lib/format";
import { RichTextView } from "./RichText";
import { Avatar } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";
import { useToast } from "./ui/Toast";

interface Person {
  id: string;
  label: string;
}

// ------------------------------------------------------------------ mention picker
interface MentionListHandle {
  onKeyDown: (event: KeyboardEvent) => boolean;
}

const MentionList = forwardRef<MentionListHandle, SuggestionProps<Person>>(
  function MentionList({ items, command, query }, ref) {
    const [active, setActive] = useState(0);
    useEffect(() => setActive(0), [items]);
    useImperativeHandle(ref, () => ({
      onKeyDown: (event) => {
        if (!items.length) return false;
        // Typing a full name and then a space tags that person, without picking from the list.
        if (event.key === " ") {
          const exact = items.find(
            (p) => p.label.toLowerCase() === query.trim().toLowerCase(),
          );
          if (exact) {
            command(exact);
            return true;
          }
          return false;
        }
        if (event.key === "ArrowDown") {
          setActive((i) => (i + 1) % items.length);
          return true;
        }
        if (event.key === "ArrowUp") {
          setActive((i) => (i - 1 + items.length) % items.length);
          return true;
        }
        if (event.key === "Enter" || event.key === "Tab") {
          command(items[active]);
          return true;
        }
        return false;
      },
    }));
    // Nothing matches (e.g. the @ was just text): stay out of the way.
    if (!items.length) return null;
    return (
      <div
        role="listbox"
        aria-label="People in this project"
        className="max-h-60 w-56 overflow-y-auto rounded-md border border-border bg-surface p-1 shadow-lg"
      >
        {items.map((p, i) => (
          <button
            key={p.id}
            type="button"
            role="option"
            aria-selected={i === active}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => command(p)}
            className={clsx(
              "block w-full truncate rounded px-2 py-1.5 text-left text-sm",
              i === active ? "bg-brand-soft text-brand" : "hover:bg-surface-2",
            )}
          >
            {p.label}
          </button>
        ))}
      </div>
    );
  },
);

function place(el: HTMLElement, rect: DOMRect | null | undefined) {
  if (!rect) return;
  el.style.position = "fixed";
  el.style.zIndex = "60";
  el.style.left = `${Math.min(rect.left, window.innerWidth - 240)}px`;
  el.style.top = `${rect.bottom + 4}px`;
}

/** A small rich-text box for comments and result comments, with @mentions of project members. */
export function CommentEditor({
  projectId,
  value,
  onChange,
  onSubmit,
  placeholder,
  autoFocus,
  label,
}: {
  projectId: string;
  value: string;
  onChange: (html: string) => void;
  /** Ctrl+Enter. */
  onSubmit?: () => void;
  placeholder: string;
  autoFocus?: boolean;
  label: string;
}) {
  const { data: members = [] } = useMembers(projectId);
  const people = useRef<Person[]>([]);
  people.current = members
    .filter((m) => m.is_active)
    .map((m) => ({ id: m.user_id, label: m.name }));
  const submit = useRef(onSubmit);
  submit.current = onSubmit;

  const editor = useEditor({
    autofocus: autoFocus ? "end" : false,
    extensions: [
      StarterKit.configure({
        heading: false,
        link: { openOnClick: false, autolink: true },
      }),
      Placeholder.configure({ placeholder }),
      Mention.configure({
        suggestion: {
          allowSpaces: true, // full names: "@Tess Tester"
          items: ({ query }) =>
            people.current
              .filter((p) =>
                p.label.toLowerCase().includes(query.toLowerCase()),
              )
              .slice(0, 8),
          render: () => {
            let renderer: ReactRenderer<
              MentionListHandle,
              SuggestionProps<Person>
            > | null = null;
            return {
              onStart: (props) => {
                renderer = new ReactRenderer(MentionList, {
                  props,
                  editor: props.editor,
                });
                document.body.appendChild(renderer.element);
                place(renderer.element as HTMLElement, props.clientRect?.());
              },
              onUpdate: (props) => {
                renderer?.updateProps(props);
                if (renderer)
                  place(renderer.element as HTMLElement, props.clientRect?.());
              },
              onKeyDown: (props: SuggestionKeyDownProps) => {
                if (props.event.key === "Escape") {
                  renderer?.element.remove();
                  return true;
                }
                return renderer?.ref?.onKeyDown(props.event) ?? false;
              },
              onExit: () => {
                renderer?.element.remove();
                renderer?.destroy();
                renderer = null;
              },
            };
          },
        },
      }),
    ],
    content: value,
    onUpdate: ({ editor: e }) => onChange(e.isEmpty ? "" : e.getHTML()),
    editorProps: {
      attributes: {
        class: "rt rt-editor min-h-16 px-3 py-2 focus:outline-none",
        "aria-label": label,
      },
      handleKeyDown: (_view, event) => {
        if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
          if (!submit.current) return false;
          submit.current();
          return true;
        }
        return false;
      },
    },
  });

  // Cleared after posting.
  useEffect(() => {
    if (editor && value === "" && !editor.isEmpty)
      editor.commands.clearContent();
  }, [editor, value]);

  return (
    <div className="rounded-md border border-border bg-surface focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/25">
      <EditorContent editor={editor} />
    </div>
  );
}

// ------------------------------------------------------------------ the thread
function Composer({
  projectId,
  ownerType,
  ownerId,
  parentId,
  initial = "",
  editing,
  onDone,
  autoFocus,
}: {
  projectId: string;
  ownerType: CommentOwner;
  ownerId: string;
  parentId?: string;
  initial?: string;
  editing?: Comment;
  onDone?: () => void;
  autoFocus?: boolean;
}) {
  const [body, setBody] = useState(initial);
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () =>
      editing
        ? api<Comment>(`/comments/${editing.id}`, {
            method: "PATCH",
            body: { body },
          })
        : api<Comment>("/comments", {
            method: "POST",
            body: {
              owner_type: ownerType,
              owner_id: ownerId,
              parent_id: parentId ?? null,
              body,
            },
          }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: keys.comments(ownerType, ownerId),
      });
      setBody("");
      onDone?.();
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const send = () => {
    if (body.trim() && !save.isPending) save.mutate();
  };
  return (
    <div className="space-y-2">
      <CommentEditor
        projectId={projectId}
        value={body}
        onChange={setBody}
        onSubmit={send}
        autoFocus={autoFocus}
        label={editing ? "Edit comment" : parentId ? "Reply" : "Comment"}
        placeholder={
          parentId
            ? "Write a reply…"
            : "Add a comment. Type @ to mention someone."
        }
      />
      <div className="flex items-center justify-end gap-2">
        <span className="mr-auto text-xs text-muted">Ctrl+Enter to send</span>
        {onDone && (
          <Button variant="secondary" size="sm" onClick={onDone}>
            Cancel
          </Button>
        )}
        <Button
          size="sm"
          loading={save.isPending}
          disabled={!body.trim()}
          onClick={send}
        >
          {editing ? "Save" : parentId ? "Reply" : "Comment"}
        </Button>
      </div>
    </div>
  );
}

function initials(name: string | null) {
  const parts = (name ?? "?").trim().split(/\s+/).slice(0, 2);
  return parts.map((p) => p[0]?.toUpperCase() ?? "").join("") || "?";
}

function CommentItem({
  comment,
  projectId,
  onReply,
}: {
  comment: Comment;
  projectId: string;
  onReply?: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();
  const remove = useMutation({
    mutationFn: () => api(`/comments/${comment.id}`, { method: "DELETE" }),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: keys.comments(comment.owner_type, comment.owner_id),
      }),
    onError: (e) => toast(errorText(e), "error"),
  });
  if (comment.deleted)
    return (
      <p className="py-1 text-sm text-muted italic">
        This comment was deleted.
      </p>
    );
  return (
    <div className="flex gap-3">
      <Avatar initials={initials(comment.author_name)} className="size-7" />
      <div className="min-w-0 flex-1">
        <p className="text-sm">
          <span className="font-medium">
            {comment.author_name ?? "Former user"}
          </span>{" "}
          <time
            className="text-xs text-muted"
            dateTime={comment.created_at}
            title={formatDateTime(comment.created_at)}
          >
            {timeAgo(comment.created_at)}
          </time>
          {comment.edited_at && (
            <span
              className="text-xs text-muted"
              title={`Edited ${formatDateTime(comment.edited_at)}`}
            >
              {" "}
              · edited
            </span>
          )}
        </p>
        {editing ? (
          <div className="mt-1">
            <Composer
              projectId={projectId}
              ownerType={comment.owner_type}
              ownerId={comment.owner_id}
              editing={comment}
              initial={comment.body}
              autoFocus
              onDone={() => setEditing(false)}
            />
          </div>
        ) : (
          <>
            <RichTextView html={comment.body} className="mt-0.5" />
            <div className="mt-1 flex gap-3 text-xs text-muted">
              {onReply && (
                <button
                  type="button"
                  className="hover:text-fg"
                  onClick={onReply}
                >
                  Reply
                </button>
              )}
              {comment.can_edit && (
                <button
                  type="button"
                  className="hover:text-fg"
                  onClick={() => setEditing(true)}
                >
                  Edit
                </button>
              )}
              {comment.can_delete && (
                <button
                  type="button"
                  className="hover:text-danger"
                  onClick={() => {
                    if (window.confirm("Delete this comment?")) remove.mutate();
                  }}
                >
                  Delete
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/** Comments on a test case, run, issue or requirement: threads with one level of replies. */
export function Comments({
  projectId,
  ownerType,
  ownerId,
}: {
  projectId: string;
  ownerType: CommentOwner;
  ownerId: string;
}) {
  const { data, isPending } = useComments(ownerType, ownerId);
  const [replyTo, setReplyTo] = useState<string | null>(null);
  if (isPending) return <Spinner />;
  const all = data ?? [];
  const threads = all.filter((c) => !c.parent_id);
  const replies = (id: string) => all.filter((c) => c.parent_id === id);
  return (
    <div className="space-y-5">
      {threads.length === 0 && (
        <p className="flex items-center gap-2 text-sm text-muted">
          <MessageSquare className="size-4" aria-hidden /> No comments yet.
        </p>
      )}
      {threads.map((t) => (
        <div key={t.id} className="space-y-3">
          <CommentItem
            comment={t}
            projectId={projectId}
            onReply={t.deleted ? undefined : () => setReplyTo(t.id)}
          />
          {(replies(t.id).length > 0 || replyTo === t.id) && (
            <div className="ml-10 space-y-3 border-l border-border pl-4">
              {replies(t.id).map((r) => (
                <CommentItem
                  key={r.id}
                  comment={r}
                  projectId={projectId}
                  onReply={() => setReplyTo(t.id)}
                />
              ))}
              {replyTo === t.id && (
                <Composer
                  projectId={projectId}
                  ownerType={ownerType}
                  ownerId={ownerId}
                  parentId={t.id}
                  autoFocus
                  onDone={() => setReplyTo(null)}
                />
              )}
            </div>
          )}
        </div>
      ))}
      <Composer projectId={projectId} ownerType={ownerType} ownerId={ownerId} />
    </div>
  );
}
