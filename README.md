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

So that a new library is not empty, the seed lists eight short reference
sheets marked "Starter notes" and 137 chapters marked "Course notes".
Every subject has the same layout: five folders, "Unit 1" to "Unit 5", with
the chapters in order and each reference sheet in the unit it belongs to. C++ chapters 15 and 17 and all
chapters of Data Structures and Database Systems were written by an AI
assistant to fill gaps in the course material; a teacher should review them.
Their PDFs and cover pictures are in
`public/starter/` and their page texts, used by the search, in
`data/starter-text.json`. They are ordinary documents: a teacher can delete
or replace them in the content manager. On a host that resets its disk they
come back with every restart unless a bucket is configured (see
[Keep uploads across restarts](#keep-uploads-across-restarts)); to remove
them for good, take their entries out of `data/demo.json` and
`public/catalog.json`. `CS_PORTAL_SEED_FILE` makes the server start from a
different seed file.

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

## Covers, page counts and search inside documents

When a teacher chooses a PDF, the content manager opens it in the browser
with PDF.js and prepares three extras that travel with the upload:

- the **page count**;
- a **cover picture** of the first page (WebP, or JPEG where the browser
  cannot write WebP, 600 pixels wide and at most 180 KB);
- the **words on each page**, so students can search inside the document.

The server checks all three and stores them, but none is required: an upload
without them (from a script, or when the browser could not read the file) is
accepted and simply shows a drawn cover and is found by its title only.
Replacing a PDF replaces its extras. A document uploaded before this existed
gets them when its file is replaced with the same PDF.

- Covers are stored beside the PDFs and served from
  `/api/covers/{document-id}/{version}`. The version is part of the picture's
  checksum, so a changed cover has a new address and browsers may keep a
  cover for a year.
- Page texts are kept in one file, `search-index.json`, in the upload
  directory. `GET /api/search?q=binary+tree` returns up to eight documents
  in which one page contains every word, each with the best page, the number
  of matching pages and a short excerpt. Matching ignores case and also
  finds parts of words. One address may search 300 times a minute.
- The search box asks the server once three or more letters are typed and
  lists the answers under **Inside documents**; choosing one opens the
  document at that page (`/?doc={document-id}#page=7`).
- Limits: 1,500 pages, 8,000 characters a page and 300,000 characters a
  document; 20 million characters for the whole library, after which new
  documents are still stored but not searched by their words. The browser
  stops reading words after 10 seconds and sends what it has.
- A scanned PDF is a set of pictures and has no words to read, so it is found
  by its title, folder and description only. A password-protected PDF cannot
  be opened by the reader at all; the content manager warns about both.

## Reading, saving and offline use

- **Reader:** documents stored on this site open in a built-in reader
  (`public/reader.js`, drawing with the self-hosted PDF.js files in
  `public/vendor/pdfjs/`, version 4.10.38). It remembers the last page.
  Documents hosted elsewhere still open in a new tab.
- **Saved, read, continue reading:** kept in the browser's local storage by
  `public/library.js`. There are no student accounts, so the shelf belongs
  to one browser on one device.
- **Offline:** `public/sw.js` keeps the pages, scripts, fonts and cover
  pictures, and the page keeps the last library listing. Starring a document
  also stores its PDF for offline reading; removing the star deletes that
  copy. Search inside documents needs the server, so offline the search box
  finds titles, folders and subjects only. Bump `SHELL_CACHE` in
  `public/sw.js` only if a cached file must be thrown away.
- **Install:** `public/manifest.webmanifest` and `public/icons/` make the
  site installable; browsers that support it show an "Install app" button.

## Tests

The tests use only the Python standard library:

    python3 -m unittest

They start the real server on a free port with temporary data, so they never
touch `data/` or `storage/`. The bucket code runs against a small S3 stand-in
(`tests/fake_s3.py`) that checks every request's signature, so no account or
network is needed. GitHub Actions runs them, a lint pass (`ruff`),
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
idle may take about a minute. To keep that data for free, see
[Keep uploads across restarts](#keep-uploads-across-restarts).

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
temporary unless a bucket is configured (next section).

For a deploy from the terminal, install and authenticate the Vercel CLI, then
run `vercel` for a preview or `vercel --prod` for production from the project
root.
The `CS_PORTAL_API_ORIGIN` environment variable must be set in the Vercel
project before the production deployment that should proxy API traffic.

## Keep uploads across restarts

A free host wipes the server's disk on every restart, spin-down and deploy.
Set the variables below and the server keeps its data in a bucket on any
S3-compatible service instead (Cloudflare R2, Supabase Storage, Backblaze B2,
MinIO, AWS S3). It needs no extra package. With the variables unset nothing
changes: everything stays on the local disk, as before.

| Variable | Value |
| --- | --- |
| `CS_PORTAL_S3_ENDPOINT` | The service's S3 URL. It must be `https://`; plain `http://` is accepted only for a server on the same machine. |
| `CS_PORTAL_S3_BUCKET` | The bucket's name. Create the bucket yourself and keep it private. |
| `CS_PORTAL_S3_ACCESS_KEY_ID` | The ID of a key that may read, write, delete and list objects in that bucket. |
| `CS_PORTAL_S3_SECRET_ACCESS_KEY` | That key's secret. |
| `CS_PORTAL_S3_REGION` | Optional. `auto` when unset. |
| `CS_PORTAL_S3_PREFIX` | Optional folder inside the bucket, such as `portal`. |

Set the first four together. If only some are set, the server refuses to
start and names the missing ones.

Kept in the bucket:

- `catalog.json`: subjects, folders and document details
- `teachers.json`: teacher accounts with their salted password hashes, which
  is why the bucket must stay private
- `documents/<document-id>.pdf`: every uploaded PDF
- `covers/<document-id>/<version>`: the cover picture of an uploaded PDF
- `search-index.json`: the page texts used by the search

Not kept in the bucket: sign-in sessions and the audit log. After a restart
teachers sign in again and the audit log starts empty.

How it behaves:

- The bucket is the source of truth and the local disk is a cache. Every
  change goes to the bucket first; if the bucket refuses it, the change is
  not made and the teacher sees an error.
- At start the server checks the bucket. If the bucket cannot be reached or
  the key is wrong, the server stops with a one-line message that says which
  variable to check, rather than serve a library it cannot save.
- At start the bucket's catalog, page texts and teacher accounts replace
  the local files. If the bucket has none yet, the local ones are copied up
  together with the PDFs and cover pictures in `CS_PORTAL_UPLOAD_ROOT`; that
  is how an existing installation moves in.
- Because the bucket's catalog wins, a later change to the seed file (new
  starter notes, for example) does not appear in a library that already
  lives in a bucket.
- A cover picture or page text that cannot be saved never stops an upload:
  the document is stored without it and the reason is logged.
- A PDF that is missing from the disk is fetched from the bucket the first
  time it is opened. If the bucket does not answer just then, the reader
  gets a 503 and can retry.
- `GET /api/health` reports `"storage": "s3"`, or `"local"` without a bucket.

Things to know:

- Use one server per bucket (or per prefix). Two servers that write to the
  same catalog overwrite each other's changes. During a Render deploy the
  old and the new server overlap briefly, so avoid uploading while one runs.
- Do not point a server on your own computer at the live bucket: the bucket
  wins at start, and anything you then change lands in the live library. Use
  a second bucket or another `CS_PORTAL_S3_PREFIX` for experiments.
- A Render Blueprint asks for `sync: false` values only when it is first
  created. On an existing service, add the variables by hand under the
  service's **Environment** settings, then redeploy.
- Deleting a document removes its PDF from the bucket. If that removal
  fails, the document is still deleted and the leftover object is logged.

### Cloudflare R2

These steps follow Cloudflare's documentation
([S3 get started](https://developers.cloudflare.com/r2/get-started/s3/),
[API tokens](https://developers.cloudflare.com/r2/api/tokens/)):

1. In the Cloudflare dashboard, go to **R2 object storage** and select
   **Create bucket**. Enter a name (lowercase letters, digits and hyphens,
   3 to 63 characters), choose a location, and select **Create bucket**.
   Buckets are not public unless you make them so; leave it that way.
2. On the R2 **Overview** page, under **Account Details**, select **Manage**
   next to **API Tokens**, then **Create Account API token** (or **Create
   User API token**).
3. Choose the **Object Read & Write** permission and **Apply to specific
   buckets only**, select your bucket, and create the token.
4. Copy the **Access Key ID** and the **Secret Access Key**. The secret is
   shown only once.
5. Set `CS_PORTAL_S3_ENDPOINT` to
   `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` (the token page and the R2
   Overview page show it), `CS_PORTAL_S3_BUCKET` to the bucket's name, and
   the two key variables. Leave `CS_PORTAL_S3_REGION` unset: R2's region is
   `auto`. A bucket created in the EU jurisdiction uses
   `https://<ACCOUNT_ID>.eu.r2.cloudflarestorage.com` instead.

R2's free allowance is 10 GB-month of storage, 1 million Class A (write) and
10 million Class B (read) operations a month, with no charge for downloads
([pricing](https://developers.cloudflare.com/r2/pricing/)). Cloudflare's
token page says "You must purchase R2 before you can generate an API token";
whether that step asks for a payment card is not stated there and has not
been checked.

### Supabase Storage

These steps follow Supabase's documentation
([S3 authentication](https://supabase.com/docs/guides/storage/s3/authentication),
[creating buckets](https://supabase.com/docs/guides/storage/buckets/creating-buckets)):

1. In the Supabase dashboard, open the **Storage** page, click **New
   bucket**, enter a name, and click **Create**. Buckets are private by
   default; leave it that way.
2. In the Storage settings, enable the connection via the S3 protocol and
   open the S3 configuration page. Generate a pair of S3 access keys there
   and copy the **Access Key ID**, the **Secret Access Key**, the endpoint
   and the region. (The documentation names the page and what to copy, but
   not the button labels.)
3. Set `CS_PORTAL_S3_ENDPOINT` to
   `https://<project_ref>.storage.supabase.co/storage/v1/s3`,
   `CS_PORTAL_S3_REGION` to the project's region as shown on that page (it
   is required here; `auto` does not work), `CS_PORTAL_S3_BUCKET` to the
   bucket's name, and the two key variables.

Supabase's documentation says these keys give full access to every bucket in
the project and bypass its row-level security, so use them only on the
server, as here. The Free plan includes 1 GB of storage and files of up to
50 MB (the portal's own limit is 25 MiB). Supabase may pause a Free project
that shows low activity for 7 days; while it is paused the portal cannot
start, and the project has to be restored from the Supabase dashboard.

### What has and has not been tried

The bucket code was run end to end against a MinIO server (upload, restart
on an empty disk, read back, byte ranges, replace, delete, and keys with a
space and `+` in the prefix). It has not been run against a real Cloudflare
R2 or Supabase account; the endpoint, region and key details above come from
their documentation.

## API

- GET /api/session — whether you are signed in, as whom, and with which role
- POST /api/session — sign in; DELETE /api/session — sign out
- POST /api/teachers — create a teacher account with an invite code and sign in
- GET /api/teachers — list teacher accounts (administrator only)
- DELETE /api/teachers — JSON object with username; remove a teacher and sign
  them out (administrator only)
- PUT /api/account/password — JSON object with currentPassword, newPassword,
  and confirmPassword; signs out the teacher's other devices
- GET /api/health — server status, counts, current limits, and where uploads
  are kept (`storage`: `local` or `s3`)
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
  optional description, and a `pdf` file field; optional `pageCount`,
  `cover` (a WebP or JPEG of at most 200 KiB) and `text` (a JSON list with
  the words of each page, at most 1 MiB)
- POST /api/materials — compatible multipart upload using a `file` field
- PUT /api/materials/{document-id} — update title, folder, and description;
  add subject to move the document to another subject
- PUT /api/materials/{document-id}/replace-pdf — replace a PDF file; takes
  the same optional `pageCount`, `cover` and `text` parts as an upload
- DELETE /api/materials/{document-id} — remove a document record
- GET /api/files/{document-id} — retrieve a locally uploaded PDF (supports
  byte ranges and cache re-validation)
- GET /api/covers/{document-id}/{version} — the cover picture a document
  shows now; the address is in the document's `coverUrl`
- GET /api/search?q=words — pages whose text contains every word (2 to 80
  characters); see
  [Covers, page counts and search inside documents](#covers-page-counts-and-search-inside-documents)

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
  accounts, uploads (with their covers and page texts), sessions, and audit
  log reset on every restart or deploy. A bucket keeps the first three for
  free (see
  [Keep uploads across restarts](#keep-uploads-across-restarts)). To keep
  everything, attach a Render disk (paid) and point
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
