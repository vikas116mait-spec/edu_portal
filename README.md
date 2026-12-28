# CS Core Portal

A local replica of the CS Core Portal with a dependency-free Python backend.
The directory and the admin workspace read the same persistent catalog.
Folders and documents can be created and managed through the admin page.

## Run locally

From this directory, run:

    python3 server.py

The server checks ports 13000 through 13100 and uses the first available one.
Open the URL printed in the terminal. The server binds to localhost by default.
Use `python3 server.py --port 13002` to start checking at a different port.

## Manage folders and documents

Open the local URL and choose **Teacher Sign In** to access content
management. The local demo credentials are username **teacher123** and
password **admin@321**. After signing in, the content manager can create
subjects and folders, upload PDFs, and edit or delete materials. Direct
/admin/ access and all write APIs require a teacher session.

Create subjects with a name, course code, description, and icon. An optional
first folder can be created at the same time. New subjects appear in the
directory and all admin selectors. Folder names are checked for duplicates.
Deleting a folder removes its documents from the catalog and deletes locally
stored PDFs. Existing remote PDFs are removed from the local catalog only.

Uploads are limited to PDF files up to 25 MiB. Changes persist in
`data/catalog.json`, which is created from the seed catalog `data/demo.json`
on first start and is not tracked in Git; uploaded PDFs live in
storage/documents/. Delete `data/catalog.json` to start again from the seed.
If you edit the seed, copy it to `public/catalog.json` as well; the tests
fail when the two differ.

Teacher registration is invite-only and is off by default. To turn it on,
start the server with `CS_PORTAL_TEACHER_INVITE_CODE` set to a secret of at
least 12 characters, and share that code only with teachers. The Teacher Sign
In page then shows **Create an account**, which asks for the invite code.
Accounts use a unique username and a password of at least 10 characters.
Password hashes are salted and stored in `data/teachers.json`; raw passwords
are not saved.

The built-in demo account (teacher123) only works while the server is bound
to localhost. Serving on any other interface, such as `--host 0.0.0.0`,
requires CS_PORTAL_TEACHER_USERNAME and CS_PORTAL_TEACHER_PASSWORD to be set;
the server refuses to start otherwise.

Sign-in is limited to 10 attempts per username and per address in 15 minutes,
and registration to 5 attempts per address. Sessions are saved (as hashes) in
`data/sessions.json`, so teachers stay signed in across a restart when the
disk is kept. Set `CS_PORTAL_TRUST_PROXY_HEADERS=true` only when the server
sits behind a proxy that sets `X-Forwarded-For`.

Signed-in teachers can also rename folders, edit or delete a subject, move a
document to another subject, and change their own password from the content
manager. The administrator sees the list of teacher accounts there and can
remove one.

If the live library does not answer within a few seconds (a sleeping server
can take about a minute), the study library shows the bundled copy in
`public/catalog.json` with a notice, keeps retrying, and switches to the live
library when it answers. Fonts are served from `public/fonts/` (SIL Open Font
License), so pages make no third-party requests.

## Reading, saving and offline use

- **Reader:** documents stored on this site open in a built-in reader
  (`public/reader.js`, drawing with the self-hosted PDF.js files in
  `public/vendor/pdfjs/`, version 4.10.38). It remembers the last page.
  Documents hosted elsewhere still open in a new tab.
- **Saved, read, continue reading:** kept in the browser's local storage by
  `public/library.js`. There are no student accounts, so the shelf belongs
  to one browser on one device.
- **Offline:** `public/sw.js` keeps the pages, scripts and fonts, and the
  page keeps the last library listing. Starring a document also stores its
  PDF for offline reading; removing the star deletes that copy. Bump
  `SHELL_CACHE` in `public/sw.js` only if a cached file must be thrown away.
- **Install:** `public/manifest.webmanifest` and `public/icons/` make the
  site installable; browsers that support it show an "Install app" button.

## Tests

The tests use only the Python standard library:

    python3 -m unittest

They start the real server on a free port with temporary data, so they never
touch `data/` or `storage/`. GitHub Actions runs them, a lint pass (`ruff`),
and a JavaScript syntax check on every push and pull request
(`.github/workflows/ci.yml`).

## Deploy the website

This project serves its static UI from Vercel and runs the existing Python
server as a Render web service. Vercel proxies `/api/*` to Render, so the
browser uses one website origin for both the UI and API.

The included Render Blueprint uses a free web service. Its filesystem is
ephemeral, so teacher accounts, catalog edits, and uploaded documents can be
lost when the service restarts, spins down, or deploys. Render's free service
also spins down after 15 minutes without traffic, so its first request after
idle may take about a minute.

### Before deployment

1. Push this project to a Git repository. The app files are at the repository
   root, so use `.` as the Vercel root directory.
2. In Render, create a Blueprint from this repository. The `render.yaml` file
   at the repository root defines the free Python API service.
3. When Render asks for `CS_PORTAL_TEACHER_USERNAME` and
   `CS_PORTAL_TEACHER_PASSWORD`, enter the production teacher credentials.
   The hosted service refuses to start if those values are missing.
   For `CS_PORTAL_TEACHER_INVITE_CODE`, enter a secret of at least 12
   characters to allow teacher registration, or leave it empty to keep
   registration off.
4. Wait for the Render service to finish deploying and copy its HTTPS URL,
   such as `https://cs-core-portal-api.onrender.com`.
5. In Vercel, import the same repository and set **Root Directory** to `.`.
   Use the **Other** framework preset and set the environment
   variable `CS_PORTAL_API_ORIGIN` to the Render HTTPS origin (no path or
   trailing slash). `vercel.mjs` serves `public/` and proxies `/api/*` to that
   origin.
6. Deploy the Vercel project. Copy its production HTTPS URL.
7. In Render, set `CS_PORTAL_ALLOWED_ORIGINS` (the Blueprint asks for it; it
   can be left empty until the Vercel URL exists) to the exact Vercel origin,
   for example `https://your-project.vercel.app`, then restart or redeploy the
   service. Add any custom domain as another comma-separated origin.
8. In Vercel, redeploy after setting `CS_PORTAL_API_ORIGIN` if it was added
   after the first deployment.

The API origin can be omitted for the first Vercel deployment; that deployment
will serve the UI only. Add the origin and redeploy to connect the API. Keep
`.env` files, `data/teachers.json`, and uploaded PDFs out of Git. The Render
free service loads the demo catalog from the repository; runtime changes are
temporary.

For a deploy from the terminal, install and authenticate the Vercel CLI, then
run `vercel` for a preview or `vercel --prod` for production from the project
root.
The `CS_PORTAL_API_ORIGIN` environment variable must be set in the Vercel
project before the production deployment that should proxy API traffic.

## API

- GET /api/session — whether you are signed in, as whom, and with which role
- POST /api/session — sign in; DELETE /api/session — sign out
- POST /api/teachers — create a teacher account with an invite code and sign in
- GET /api/teachers — list teacher accounts (administrator only)
- DELETE /api/teachers — JSON object with username; remove a teacher and sign
  them out (administrator only)
- PUT /api/account/password — JSON object with currentPassword, newPassword,
  and confirmPassword; signs out the teacher's other devices
- GET /api/health — server status, counts, and current limits
- GET /api/catalog — all subjects, folders, and document metadata
- GET /api/hierarchy — subjects and folder names
- GET /api/materials — every document
- GET /api/materials?subject=Python — documents for one subject
- POST /api/subjects — JSON object with name, code, description, icon, and optional firstFolder
- PUT /api/subjects — JSON object with subject (current name), name, code,
  description, and icon; documents follow a renamed subject
- DELETE /api/subjects — JSON object with subject; removes its folders and
  documents (the last remaining subject cannot be deleted)
- POST /api/folders — JSON object with subject and folder (or name)
- PUT /api/folders — JSON object with subject, folder, and newName
- DELETE /api/folders — remove a subject folder and its document records
- POST /api/upload — multipart PDF upload with subject, folder, title,
  optional description, and a `pdf` file field
- POST /api/materials — compatible multipart upload using a `file` field
- PUT /api/materials/{document-id} — update title, folder, and description;
  add subject to move the document to another subject
- PUT /api/materials/{document-id}/replace-pdf — replace a PDF file
- DELETE /api/materials/{document-id} — remove a document record
- GET /api/files/{document-id} — retrieve a locally uploaded PDF (supports
  byte ranges and cache re-validation)

The account signed in with CS_PORTAL_TEACHER_USERNAME is the administrator;
registered teachers can manage content but not other accounts. Every sign-in
and content change is appended to `data/audit.log` with the user, time, and
address (`CS_PORTAL_AUDIT_LOG_FILE` moves it).

The server drops connections that are idle for 30 seconds, serves at most 64
connections at once, and processes two uploads at a time; a third waits up to
20 seconds and is then asked to retry. Uploaded PDFs must start with a PDF
header and end with a PDF end-of-file marker.

Catalog reads remain public; all subject, folder, and document changes require
an active teacher session. Existing source PDFs keep their original remote
URLs; new uploads and replacements are stored locally.

## Hosting limits to know about

- Render's free plan has no persistent disk, so the catalog, teacher
  accounts, uploads, sessions, and audit log reset on every restart or
  deploy. To keep them, attach a Render disk (paid) and point
  `CS_PORTAL_DATA_FILE`, `CS_PORTAL_TEACHER_ACCOUNTS_FILE`,
  `CS_PORTAL_UPLOAD_ROOT`, `CS_PORTAL_SESSIONS_FILE`, and
  `CS_PORTAL_AUDIT_LOG_FILE` at it.
- Vercel gives a proxied request 120 seconds, so an upload through the
  website must finish within that time. Vercel does not document a size limit
  for proxied uploads; test a large PDF on the live site before relying on
  the 25 MiB limit.
- If the server logs a warning that `CS_PORTAL_ALLOWED_ORIGINS` is not set,
  sign-in from the website will be refused until it is.
- The Python version is pinned with `PYTHON_VERSION` in `render.yaml`.
