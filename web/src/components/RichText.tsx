import Image from "@tiptap/extension-image";
import { TableKit } from "@tiptap/extension-table";
import { Placeholder } from "@tiptap/extensions";
import {
  EditorContent,
  useEditor,
  useEditorState,
  type Editor,
} from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import clsx from "clsx";
import {
  Bold,
  Code,
  Heading,
  ImagePlus,
  Italic,
  Link2,
  List,
  ListOrdered,
  Strikethrough,
  Table2,
  Underline,
} from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";

import { rawAttachmentUrl, uploadAttachment } from "../lib/upload";
import { useToast } from "./ui/Toast";

interface Props {
  value: string;
  onChange: (html: string) => void;
  /** Images are stored against this project (attachment owner type "case_image"). */
  projectId: string;
  placeholder?: string;
  compact?: boolean;
  label?: string;
  /** Set false where pasted images can't be stored (e.g. result comments; attach files instead). */
  allowImages?: boolean;
}

function ToolButton({
  active,
  onClick,
  label,
  children,
}: {
  active?: boolean;
  onClick: () => void;
  label: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={active}
      onMouseDown={(e) => e.preventDefault()} // keep the editor's selection
      onClick={onClick}
      className={clsx(
        "rounded p-1 text-muted hover:bg-surface-2 hover:text-fg",
        active && "bg-surface-2 text-fg",
      )}
    >
      {children}
    </button>
  );
}

function Toolbar({
  editor,
  onPickImage,
}: {
  editor: Editor;
  onPickImage?: () => void;
}) {
  const state = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive("bold"),
      italic: e.isActive("italic"),
      underline: e.isActive("underline"),
      heading: e.isActive("heading"),
      link: e.isActive("link"),
      strike: e.isActive("strike"),
      code: e.isActive("code"),
      bullet: e.isActive("bulletList"),
      ordered: e.isActive("orderedList"),
    }),
  });
  const chain = () => editor.chain().focus();
  function editLink() {
    const current =
      (editor.getAttributes("link").href as string | undefined) ?? "";
    const input = window.prompt(
      "Link address (leave empty to remove the link)",
      current || "https://",
    );
    if (input === null) return;
    const href = input.trim();
    if (!href || href === "https://") {
      chain().extendMarkRange("link").unsetLink().run();
      return;
    }
    const safe = /^(https?:|mailto:)/i.test(href) ? href : `https://${href}`;
    chain().extendMarkRange("link").setLink({ href: safe }).run();
  }
  return (
    <div className="flex flex-wrap items-center gap-0.5 border-b border-border px-1.5 py-1">
      <ToolButton
        label="Bold"
        active={state.bold}
        onClick={() => chain().toggleBold().run()}
      >
        <Bold className="size-4" />
      </ToolButton>
      <ToolButton
        label="Italic"
        active={state.italic}
        onClick={() => chain().toggleItalic().run()}
      >
        <Italic className="size-4" />
      </ToolButton>
      <ToolButton
        label="Underline"
        active={state.underline}
        onClick={() => chain().toggleUnderline().run()}
      >
        <Underline className="size-4" />
      </ToolButton>
      <ToolButton
        label="Strikethrough"
        active={state.strike}
        onClick={() => chain().toggleStrike().run()}
      >
        <Strikethrough className="size-4" />
      </ToolButton>
      <ToolButton
        label="Code"
        active={state.code}
        onClick={() => chain().toggleCode().run()}
      >
        <Code className="size-4" />
      </ToolButton>
      <ToolButton
        label="Heading"
        active={state.heading}
        onClick={() => chain().toggleHeading({ level: 3 }).run()}
      >
        <Heading className="size-4" />
      </ToolButton>
      <ToolButton label="Link" active={state.link} onClick={editLink}>
        <Link2 className="size-4" />
      </ToolButton>
      <span className="mx-1 h-4 w-px bg-border" />
      <ToolButton
        label="Bulleted list"
        active={state.bullet}
        onClick={() => chain().toggleBulletList().run()}
      >
        <List className="size-4" />
      </ToolButton>
      <ToolButton
        label="Numbered list"
        active={state.ordered}
        onClick={() => chain().toggleOrderedList().run()}
      >
        <ListOrdered className="size-4" />
      </ToolButton>
      <ToolButton
        label="Insert table"
        onClick={() =>
          chain().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
        }
      >
        <Table2 className="size-4" />
      </ToolButton>
      {onPickImage && (
        <ToolButton label="Insert image" onClick={onPickImage}>
          <ImagePlus className="size-4" />
        </ToolButton>
      )}
    </div>
  );
}

/** TipTap editor. The server cleans the HTML again on save; this is the authoring side only. */
export function RichTextEditor({
  value,
  onChange,
  projectId,
  placeholder,
  compact,
  label,
  allowImages = true,
}: Props) {
  const toast = useToast();
  const fileInput = useRef<HTMLInputElement>(null);
  const editorRef = useRef<Editor | null>(null);

  async function insertImages(files: File[]) {
    const editor = editorRef.current;
    if (!editor) return;
    if (!allowImages) {
      toast(
        "Images can't be pasted here. Attach them as files instead.",
        "error",
      );
      return;
    }
    for (const file of files) {
      try {
        const id = await uploadAttachment("case_image", projectId, file);
        editor
          .chain()
          .focus()
          .setImage({ src: rawAttachmentUrl(id), alt: file.name })
          .run();
      } catch (error) {
        toast(
          `Couldn't upload ${file.name || "the image"}: ${error instanceof Error ? error.message : "error"}`,
          "error",
        );
      }
    }
  }

  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        heading: { levels: [3, 4] },
        link: { openOnClick: false, autolink: true },
      }),
      Image,
      TableKit.configure({ table: { resizable: false } }),
      Placeholder.configure({ placeholder: placeholder ?? "" }),
    ],
    content: value,
    onUpdate: ({ editor: e }) => onChange(e.isEmpty ? "" : e.getHTML()),
    editorProps: {
      attributes: {
        class: clsx(
          "rt rt-editor px-3 py-2 focus:outline-none",
          compact ? "min-h-16" : "min-h-28",
        ),
        ...(label ? { "aria-label": label } : {}),
      },
      handlePaste: (_view, event) => {
        const images = Array.from(event.clipboardData?.files ?? []).filter(
          (f) => f.type.startsWith("image/"),
        );
        if (!images.length) return false;
        void insertImages(images);
        return true;
      },
      handleDrop: (_view, event) => {
        const images = Array.from(
          (event as DragEvent).dataTransfer?.files ?? [],
        ).filter((f) => f.type.startsWith("image/"));
        if (!images.length) return false;
        event.preventDefault();
        void insertImages(images);
        return true;
      },
    },
  });
  editorRef.current = editor;

  // Outside changes (e.g. the form was reset) replace the content.
  useEffect(() => {
    if (
      editor &&
      !editor.isFocused &&
      value !== (editor.isEmpty ? "" : editor.getHTML())
    ) {
      editor.commands.setContent(value, { emitUpdate: false });
    }
  }, [editor, value]);

  return (
    <div className="rounded-md border border-border bg-surface focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/25">
      {editor && (
        <Toolbar
          editor={editor}
          onPickImage={
            allowImages ? () => fileInput.current?.click() : undefined
          }
        />
      )}
      <EditorContent editor={editor} />
      <input
        ref={fileInput}
        type="file"
        accept="image/*"
        multiple
        hidden
        onChange={(e) => {
          void insertImages(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </div>
  );
}

/** Read-only display of stored (server-cleaned) rich text. */
export function RichTextView({
  html,
  empty,
  className,
}: {
  html: string;
  empty?: string;
  className?: string;
}) {
  if (!html)
    return empty ? (
      <p className={clsx("text-sm text-muted italic", className)}>{empty}</p>
    ) : null;
  return (
    <div
      className={clsx("rt", className)}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
