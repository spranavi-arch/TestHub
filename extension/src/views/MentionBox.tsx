import clsx from "clsx";
import { useRef, useState } from "react";

import { api, type Mentioned } from "../lib/api";
import { inputClass, useLoad } from "../ui";

interface Member {
  user_id: string;
  name: string;
  is_active: boolean;
}

/** A plain comment box where typing @ lists the project's people. Picking one writes "@Name" and
 * remembers who it is, so saving turns it into a mention that notifies them. */
export function MentionBox({
  projectId,
  value,
  onChange,
  onPick,
}: {
  projectId: string;
  value: string;
  onChange: (value: string) => void;
  onPick: (person: Mentioned) => void;
}) {
  const members = useLoad(() => api<Member[]>(`/projects/${projectId}/members`), [projectId]);
  const box = useRef<HTMLTextAreaElement>(null);
  const [query, setQuery] = useState<string | null>(null);
  const [active, setActive] = useState(0);

  const people = (members.data ?? []).filter((m) => m.is_active);
  const matches =
    query === null ? [] : people.filter((p) => p.name.toLowerCase().includes(query.toLowerCase())).slice(0, 6);

  function look(text: string, caret: number) {
    const typed = /(?:^|\s)@([^@\n]{0,40})$/.exec(text.slice(0, caret));
    setQuery(typed ? typed[1] : null);
    setActive(0);
  }

  function pick(person: Member) {
    const el = box.current;
    if (!el || query === null) return;
    const caret = el.selectionStart;
    const start = caret - query.length - 1; // the @
    const inserted = `@${person.name} `;
    onChange(value.slice(0, start) + inserted + value.slice(caret));
    onPick({ id: person.user_id, name: person.name });
    setQuery(null);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(start + inserted.length, start + inserted.length);
    });
  }

  return (
    <div className="relative">
      <textarea
        ref={box}
        className={inputClass + " min-h-16"}
        placeholder="Comment (optional). Type @ to mention someone."
        aria-label="Comment"
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
          look(e.target.value, e.target.selectionStart);
        }}
        onBlur={() => setTimeout(() => setQuery(null), 150)}
        onKeyDown={(e) => {
          if (!matches.length) return;
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setActive((i) => (i + (e.key === "ArrowDown" ? 1 : matches.length - 1)) % matches.length);
          } else if (e.key === "Enter" || e.key === "Tab") {
            e.preventDefault();
            pick(matches[active]);
          } else if (e.key === "Escape") {
            setQuery(null);
          }
        }}
      />
      {matches.length > 0 && (
        <div
          role="listbox"
          aria-label="People in this project"
          className="absolute top-full left-0 z-20 mt-1 max-h-48 w-56 overflow-y-auto rounded-md border border-border bg-surface p-1 shadow-lg"
        >
          {matches.map((p, i) => (
            <button
              key={p.user_id}
              type="button"
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(p)}
              className={clsx(
                "block w-full truncate rounded px-2 py-1.5 text-left text-sm",
                i === active ? "bg-brand-soft text-brand" : "hover:bg-surface-2",
              )}
            >
              {p.name}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
