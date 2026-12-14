# TestHub browser extension

A Chrome and Edge side panel for recording test results next to the app being tested. In the panel you can:

- pick a project and a run, or create a new run;
- browse the run's suites and sections;
- tick cases and set a status, with a comment;
- take a screenshot of a tab, window or screen with **Screenshot** (Chrome asks which), or paste or attach one taken however you like.

## Install (testers)

1. In TestHub, open **Profile › Browser extension** and download the zip. Unzip it into a folder you will keep.
2. Open `chrome://extensions` (or `edge://extensions`) and turn on **Developer mode**.
3. Click **Load unpacked**, choose the unzipped folder, then pin TestHub and click its icon.
4. Click **Sign in**. There's no address to type, because each build knows its TestHub. A TestHub window opens; sign in if you need to, then click **Allow**.

The extension stays signed in until you click Sign out, disconnect it in **Profile › Connected apps**, or an admin turns it off in **Admin › Settings › Browser extension**.

**Updates:** an extension loaded this way never updates itself. When TestHub offers a newer build, the panel shows **A new version of the extension is available**. Click **Download it**, unzip it over the same folder, then click reload on TestHub in `chrome://extensions`. You stay signed in. Changes to TestHub itself never need a new download.

## Using it

- **Runs:** open runs come first, each with its progress. Locked runs open read-only.
- **Who records what:** testers record results only on cases assigned to them. Other people's cases are shown without a checkbox, so you can see who has what. Leads and admins can record on any case.
It works like the web run page.

- **Find cases:** **Assigned to me**, the status filter and the search narrow the list.
- **Full result: click a case.** At the top is **Add result**:
  - choose a status;
  - add a comment (type `@` to mention someone; they get a notification and an email) and, if you like, the time taken in minutes;
  - add evidence: take a screenshot your usual way and press Ctrl+V in the panel, or click **Attach** to pick files (up to 10, 25 MB each).

  Then click **Save result**. Below the form are the steps and every earlier result. If a save fails, your status, comment and screenshots stay in place so you can try again. If only some uploads fail, **Retry uploads** sends just those.
- **Quick status: tick cases** (or a whole section), choose **Set result**, then **Apply**. Every ticked case gets that status. To add a comment or screenshots, open the case.
- **Assign:** if your role can edit runs, the bar for the ticked cases also has **Assign to…**. Tick some cases and give them to one person, then tick others for someone else. **Nobody** unassigns. Each case shows who it's assigned to.
- **New run:** tick whole suites or sections. Ticking single cases makes a manual selection.

## Permissions

| Permission | Why |
|---|---|
| `sidePanel` | The panel itself |
| `identity` | Sign in through TestHub's own sign-in page (OAuth with PKCE) |
| `storage` | The chosen project and the sign-in tokens. The short-lived access token is kept in session storage; the refresh token is kept in local storage |

## Develop

```sh
npm install
npm run build                            # typecheck + vite build into dist/
npm run zip -- ../web/public/extension   # the zip that Profile › Browser extension offers
```

The address is built into the extension. The build reads it from the repo's `.env` (a shell variable wins): `TESTHUB_URL` if set, otherwise `WEB_URL`, otherwise `http://localhost:5173`. To point a local build at production, put `TESTHUB_URL=https://<production address>` in `.env`; remove it to go back to localhost. Either way, rebuild and press reload on the extension in `chrome://extensions`. The build prints the address it used (`TestHub extension -> …`). The release (5E) builds with the production address, so the zip each TestHub offers signs in to that TestHub.

The development server must not answer CORS itself. `cors: false` in `web/vite.config.ts` leaves it to the API, which allows exactly this extension's ID.

Load `dist/` with **Load unpacked**. After a rebuild, click the reload icon on the extension's card.

The extension ID is fixed by `key` in `public/manifest.json`: **`lkapmgfianiihmcdmjdeilfbppihnmbk`**. The API trusts exactly this ID through `EXTENSION_IDS` (in `api/app/config.py`) in three places:

- CORS and the CSRF origin check;
- blob storage CORS;
- the OAuth redirect `https://<id>.chromiumapp.org/oauth`.

If the extension is published to the Chrome Web Store or Edge Add-ons, add the store's ID to `EXTENSION_IDS`. The private key that matches `key` is kept outside the repository. It is needed only to pack a `.crx` by hand; the stores sign uploads themselves.
