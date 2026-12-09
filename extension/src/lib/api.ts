import { accessToken, SignedOut } from "./auth";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

let server = "";
export const setServer = (value: string) => {
  server = value;
};
export const getServer = () => server;

type Options = { method?: string; body?: unknown; query?: Record<string, string | string[] | undefined> };

function detailText(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, "");
  if (status === 409) return "This run is locked, so results can't be changed.";
  if (status === 403) return "You don't have permission to do that.";
  return `Something went wrong (${status}).`;
}

/** TestHub's REST API as the signed-in person. Refreshes the access token once on a 401. */
export async function api<T>(path: string, { method = "GET", body, query }: Options = {}): Promise<T> {
  const url = new URL(`${server}/api/v1${path}`);
  for (const [key, value] of Object.entries(query ?? {})) {
    for (const v of Array.isArray(value) ? value : value === undefined ? [] : [value]) url.searchParams.append(key, v);
  }
  const send = async (token: string) =>
    fetch(url, {
      method,
      headers: { Authorization: `Bearer ${token}`, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });

  let response = await send(await accessToken(server));
  if (response.status === 401) {
    const first = await response.clone().json().catch(() => null);
    const reason = detailText(first, 401);
    // Turned off by an admin: the sign-in itself is fine and works again once it's turned back on.
    if (reason.includes("turned off")) throw new ApiError(401, reason);
    response = await send(await accessToken(server, true));
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (response.status === 401) throw new SignedOut(detailText(data, 401));
  if (!response.ok) throw new ApiError(response.status, detailText(data, response.status));
  return data as T;
}

/** Every page of a paged list ({items, total}). */
export async function apiAll<T>(path: string, query: Record<string, string> = {}, pageSize = 1000): Promise<T[]> {
  const items: T[] = [];
  for (let offset = 0; ; offset += pageSize) {
    const page = await api<{ items: T[]; total: number }>(path, {
      query: { ...query, offset: String(offset), limit: String(pageSize) },
    });
    items.push(...page.items);
    if (items.length >= page.total || page.items.length === 0) return items;
  }
}

export function errorMessage(e: unknown): string {
  // fetch() only says "Failed to fetch" when TestHub can't be reached at all.
  if (e instanceof TypeError && /fetch/i.test(e.message)) {
    return `Can't reach TestHub at ${server ? new URL(server).host : "its address"}. Check your connection and try again.`;
  }
  return e instanceof Error ? e.message : String(e);
}

/** Plain text from the comment box → the small HTML the API stores. */
export interface Mentioned {
  id: string;
  name: string;
}

/** Plain text from the comment box → the small HTML the API stores. "@Name" for each person picked
 * from the @ list becomes a mention, which notifies them (bell and email). */
export function textToHtml(text: string, mentions: Mentioned[] = []): string {
  const escape = (s: string) =>
    s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const withMentions = (html: string) =>
    [...mentions]
      .sort((a, b) => b.name.length - a.name.length) // "@Ann Lee" before "@Ann"
      .reduce(
        (out, m) =>
          out.replaceAll(
            `@${escape(m.name)}`,
            `<span data-type="mention" data-id="${m.id}" data-label="${escape(m.name)}">@${escape(m.name)}</span>`,
          ),
        html,
      );
  return text
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => `<p>${withMentions(escape(p)).replaceAll("\n", "<br>")}</p>`)
    .join("");
}
