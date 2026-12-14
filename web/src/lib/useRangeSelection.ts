import {
  useCallback,
  useEffect,
  useRef,
  type Dispatch,
  type KeyboardEvent,
  type PointerEvent,
  type SetStateAction,
} from "react";

/**
 * Ticking many rows at once (4F), for tables with a checkbox per row:
 * - press on a row's checkbox and drag up or down: every row passed takes the first row's new
 *   state (all ticked, or all unticked); releasing ends it;
 * - shift-click: ticks or unticks everything between the last row clicked and this one;
 * - Space or Enter on a focused checkbox toggles it (shift too);
 * - while dragging, holding the pointer near the top or bottom edge of the list scrolls it, and
 *   the rows that scroll under the pointer are ticked too.
 *
 * `ids` are the rows in the order they are shown. Spread `rowProps(id)` on the row, `cellProps(id)`
 * on the cell that holds the checkbox and `checkboxProps(id)` on the checkbox itself.
 */
export function useRangeSelection(
  ids: string[],
  selected: Set<string>,
  setSelected: Dispatch<SetStateAction<Set<string>>>,
  enabled: (id: string) => boolean = () => true,
) {
  const drag = useRef<{
    value: boolean;
    last: number;
    x: number;
    y: number;
    scroller: HTMLElement | null; // the list's scrolling box; null means the page itself
    frame: number;
  } | null>(null);
  const anchor = useRef<number | null>(null);
  const idsRef = useRef(ids);
  idsRef.current = ids;
  const enabledRef = useRef(enabled);
  enabledRef.current = enabled;

  const apply = useCallback(
    (from: number, to: number, value: boolean) => {
      const [a, b] = from <= to ? [from, to] : [to, from];
      const range = idsRef.current.slice(a, b + 1).filter((id) => enabledRef.current(id));
      setSelected((prev) => {
        const next = new Set(prev);
        for (const id of range) {
          if (value) next.add(id);
          else next.delete(id);
        }
        return next;
      });
    },
    [setSelected],
  );

  // The row under the pointer: rows carry data-select-row (see rowProps).
  const rowAt = (x: number, y: number) => {
    const el = document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-select-row]");
    return el ? idsRef.current.indexOf(el.dataset.selectRow ?? "") : -1;
  };

  // Rows that come under the pointer take the drag's value, filling any rows skipped.
  const reach = useCallback(
    (index: number) => {
      const d = drag.current;
      if (!d || index < 0 || index === d.last) return;
      apply(d.last, index, d.value);
      d.last = index;
      anchor.current = index;
    },
    [apply],
  );

  // Each frame of a drag: near an edge of the list, scroll it (faster the closer to the edge),
  // then tick whatever row is now under the pointer.
  const tick = useCallback(() => {
    const d = drag.current;
    if (!d) return;
    const box = d.scroller?.getBoundingClientRect() ?? { top: 0, bottom: window.innerHeight };
    const top = Math.max(box.top, 0);
    const bottom = Math.min(box.bottom, window.innerHeight);
    const EDGE = 48;
    let step = 0;
    if (d.y < top + EDGE) step = -Math.ceil((top + EDGE - d.y) / 3);
    else if (d.y > bottom - EDGE) step = Math.ceil((d.y - (bottom - EDGE)) / 3);
    if (step) {
      if (d.scroller) d.scroller.scrollTop += step;
      else window.scrollBy(0, step);
      // Look a little inside the list, so a pointer past its edge still finds a row.
      reach(rowAt(d.x, Math.min(Math.max(d.y, top + 2), bottom - 2)));
    }
    d.frame = requestAnimationFrame(tick);
  }, [reach]);

  // A drag ends wherever the button is released, even outside the table.
  useEffect(() => {
    const end = () => {
      if (drag.current) cancelAnimationFrame(drag.current.frame);
      drag.current = null;
      document.body.style.userSelect = "";
    };
    const move = (e: globalThis.PointerEvent) => {
      const d = drag.current;
      if (!d) return;
      d.x = e.clientX;
      d.y = e.clientY;
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      end();
    };
  }, []);

  const press = useCallback(
    (id: string, shift: boolean) => {
      const index = idsRef.current.indexOf(id);
      if (index < 0 || !enabledRef.current(id)) return null;
      const value = !selected.has(id);
      if (shift && anchor.current !== null && anchor.current < idsRef.current.length)
        apply(anchor.current, index, value);
      else apply(index, index, value);
      anchor.current = index;
      return { index, value };
    },
    [apply, selected],
  );

  const cellProps = (id: string) => ({
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      if (e.button !== 0) return;
      e.preventDefault(); // no text selection, no focus jump
      e.stopPropagation();
      // Touch and pen capture the pointer; release it so the rows we pass get pointerenter.
      if ((e.target as Element).hasPointerCapture?.(e.pointerId))
        (e.target as Element).releasePointerCapture(e.pointerId);
      const started = press(id, e.shiftKey);
      if (!started) return;
      drag.current = {
        value: started.value,
        last: started.index,
        x: e.clientX,
        y: e.clientY,
        scroller: scrollParent(e.currentTarget),
        frame: 0,
      };
      drag.current.frame = requestAnimationFrame(tick);
      document.body.style.userSelect = "none";
    },
    onClick: (e: { stopPropagation: () => void }) => e.stopPropagation(), // don't open the row
    "data-select-cell": "",
  });

  const rowProps = (id: string) => ({
    onPointerEnter: () => reach(idsRef.current.indexOf(id)), // fills in rows skipped by a fast move
    "data-select-row": id,
  });

  const checkboxProps = (id: string) => ({
    checked: selected.has(id),
    disabled: !enabled(id),
    onChange: () => {}, // toggled on pointer down or key, so a drag isn't undone by the click
    onClick: (e: { preventDefault: () => void }) => e.preventDefault(),
    onKeyDown: (e: KeyboardEvent<HTMLInputElement>) => {
      if (e.key !== " " && e.key !== "Enter") return;
      e.preventDefault();
      press(id, e.shiftKey);
    },
  });

  return { rowProps, cellProps, checkboxProps };
}

/** The nearest ancestor that scrolls vertically, or null for the page itself. */
function scrollParent(el: Element): HTMLElement | null {
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
    const { overflowY } = getComputedStyle(p);
    if ((overflowY === "auto" || overflowY === "scroll") && p.scrollHeight > p.clientHeight) return p;
  }
  return null;
}
