// Sign-in with TestHub's OAuth (5B). The extension is a public client: it registers itself, opens
// TestHub's sign-in and consent page in a browser window (chrome.identity.launchWebAuthFlow), and
// swaps the code for tokens with PKCE. TestHub trusts only its own extension ID's return address.
//
// The access token (1 hour) lives in chrome.storage.session, so it is gone when the browser
// closes; the refresh token lives in chrome.storage.local and changes on every use.

const CLIENT_NAME = "TestHub browser extension";

interface Tokens {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

export class SignedOut extends Error {
  constructor(message = "Sign in to TestHub") {
    super(message);
  }
}

const redirectUri = () => chrome.identity.getRedirectURL("oauth");

function base64url(bytes: ArrayBuffer | Uint8Array): string {
  const array = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let text = "";
  for (const b of array) text += String.fromCharCode(b);
  return btoa(text).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function randomString(size = 48): string {
  return base64url(crypto.getRandomValues(new Uint8Array(size)));
}

async function pkce(): Promise<{ verifier: string; challenge: string }> {
  const verifier = randomString();
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return { verifier, challenge: base64url(digest) };
}

async function errorText(response: Response): Promise<string> {
  try {
    const body = await response.json();
    return body.error_description || body.detail || body.error || `Error ${response.status}`;
  } catch {
    return `Error ${response.status}`;
  }
}

async function store(server: string, clientId: string, tokens: Tokens): Promise<void> {
  await chrome.storage.local.set({ auth: { server, clientId, refreshToken: tokens.refresh_token } });
  await chrome.storage.session.set({
    access: { server, token: tokens.access_token, expiresAt: Date.now() + (tokens.expires_in - 60) * 1000 },
  });
}

async function register(server: string): Promise<string> {
  // A fresh registration per sign-in: TestHub removes clients unused for 30 days.
  const response = await fetch(`${server}/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      client_name: CLIENT_NAME,
      redirect_uris: [redirectUri()],
      token_endpoint_auth_method: "none",
      grant_types: ["authorization_code", "refresh_token"],
      response_types: ["code"],
    }),
  });
  if (!response.ok) throw new Error(`TestHub refused the extension: ${await errorText(response)}`);
  return (await response.json()).client_id;
}

/** Opens TestHub's sign-in and consent page; resolves once signed in. */
export async function signIn(server: string): Promise<void> {
  const clientId = await register(server);
  const { verifier, challenge } = await pkce();
  const state = randomString(16);
  const url = new URL(`${server}/authorize`);
  url.search = new URLSearchParams({
    response_type: "code",
    client_id: clientId,
    redirect_uri: redirectUri(),
    code_challenge: challenge,
    code_challenge_method: "S256",
    state,
    scope: "write offline_access",
  }).toString();

  let returned: string | undefined;
  try {
    returned = await chrome.identity.launchWebAuthFlow({ url: url.toString(), interactive: true });
  } catch (e) {
    throw new Error(
      String(e).includes("did not approve") || String(e).includes("closed")
        ? "Sign-in was closed before it finished."
        : `Couldn't open TestHub's sign-in: ${String(e)}`,
    );
  }
  const query = new URL(returned ?? "").searchParams;
  if (query.get("state") !== state) throw new Error("The sign-in answer didn't match. Try again.");
  if (query.get("error")) {
    throw new Error(query.get("error") === "access_denied" ? "You chose Deny." : (query.get("error_description") ?? "Sign-in failed."));
  }
  const response = await fetch(`${server}/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      code: query.get("code") ?? "",
      redirect_uri: redirectUri(),
      code_verifier: verifier,
      client_id: clientId,
    }),
  });
  if (!response.ok) throw new Error(await errorText(response));
  await store(server, clientId, await response.json());
}

let refreshing: Promise<string> | null = null;

async function refresh(server: string): Promise<string> {
  const { auth } = await chrome.storage.local.get("auth");
  if (!auth || auth.server !== server) throw new SignedOut();
  const response = await fetch(`${server}/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "refresh_token", refresh_token: auth.refreshToken, client_id: auth.clientId }),
  });
  if (!response.ok) {
    const reason = await errorText(response);
    await forget();
    throw new SignedOut(
      reason.includes("turned off") ? reason : "Your TestHub sign-in has ended. Sign in again.",
    );
  }
  const tokens: Tokens = await response.json();
  await store(server, auth.clientId, tokens);
  return tokens.access_token;
}

/** A valid access token for `server`, refreshed when needed (once, however many callers ask). */
export async function accessToken(server: string, force = false): Promise<string> {
  if (!force) {
    const { access } = await chrome.storage.session.get("access");
    if (access && access.server === server && access.expiresAt > Date.now()) return access.token;
  }
  refreshing ??= refresh(server).finally(() => {
    refreshing = null;
  });
  return refreshing;
}

export async function isSignedIn(server: string): Promise<boolean> {
  const { auth } = await chrome.storage.local.get("auth");
  return !!auth && auth.server === server;
}

async function forget(): Promise<void> {
  await chrome.storage.local.remove("auth");
  await chrome.storage.session.remove("access");
}

/** Ends the connection in TestHub too (it disappears from Profile › Connected apps). */
export async function signOut(): Promise<void> {
  const { auth } = await chrome.storage.local.get("auth");
  await forget();
  if (auth) {
    await fetch(`${auth.server}/revoke`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ token: auth.refreshToken, token_type_hint: "refresh_token", client_id: auth.clientId }),
    }).catch(() => undefined);
  }
}
