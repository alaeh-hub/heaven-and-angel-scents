# Decisions (why things are the way they are)

Short records so the same questions are not re-argued. Add a new entry whenever the owner makes a choice that
a future reader could mistake for a bug. Newest last.

| Decision | Why | Consequence |
|---|---|---|
| **Public catalog scents are hardcoded** in `public-site/src/content/scents.js`. | The owner wants the scent list fixed. | The unused products API (`/api/products`, `fetchProducts`) was removed. Adding a scent to the public page is a code change. |
| **Footer contacts are placeholders** (`public-site/src/content/footer.js`) for now. | The owner will supply real data later. | Do not "fix" them; replace when the owner provides the real details. |
| **Single gunicorn worker.** | Socket.IO rooms and rate limits live in memory. | Never add workers without a shared store (e.g. Redis). |
| **Production is systemd + nginx, not Docker.** Docker files stay for the CI smoke test and local use. | The Hostinger KVM 2 VPS is set up that way. | Server steps in `PRODUCTION.md` assume systemd (`heavenandangels`). |
| **Emailed backup is an opaque `.enc` file** (AES-256-GCM, key from `BACKUP_ZIP_PASSWORD` via scrypt), not a locked zip. | Gmail refused the AES-zip (`552 5.7.0`). | Restore opens the `.enc` as is; `scripts/decrypt_backup.py` opens it by hand. Changing the password makes old `.enc` files unreadable. |
| **A gallon is 3,200 mL**, not the US 3,785 mL. | It is the jug size actually bought. | The opening alcohol was corrected to 9 x 3,200 = 28,800 mL (automatic self-heal and a script). |
| **Alcohol : water mix is 1000 : 200.** | The owner's formula. | Self-healed in the app and in `schema.sql`. |
| **Chemist and Labor are flat ₱5 each per bottle**, as costs not materials. | Owner's costing rule. | In batch cost, cost per new bottle, reports, AI and Tools. No stock deducted. |
| **"Formulas" was renamed "Base Cost of Goods"**; a read-only **Process Flow** tab was added. | Clearer names for the owner. | Search old wording in docs, AI text, tests. |
| **Business time is Philippine time (UTC+8).** | The business operates in the Philippines. | Backups, reports and "today" use it. Do not change. |
| **Credit/backdating behaviour is left as is.** | Reviewed and kept by the owner ("let it be"). | Do not tighten it unprompted. |
| **Voided sales are deleted after a snapshot** (`sale_voids`). | Totals fix themselves without every query filtering voids. | History of voids is in `sale_voids`, not in `sales`. |
| **Production ignores `BACKUP_TEST_RUN_AT`.** | Test settings must not run on the live server. | Test the backup scheduler locally, or use the Automatic backup toggle. Never switch the server to development to test. |
| **No co-author line on commits; no commit or push unless asked.** | Owner's preference. | Applies to every commit. |
| **Code comments are short: one line each, and every function has one.** | The owner wants less noise but no bare code. | Long comment blocks were trimmed project-wide. Keep new comments to one line; do not re-expand them. |
| **Project notes live in `docs/`** (`PRODUCTION.md`, `BUSINESS_RULES.md`, `ARCHITECTURE.md`, `DECISIONS.md`); `CLAUDE.md` and `README.md` stay in the root. | One place the AI reads every session. | Private PDFs stay in `docs/private/` (git-ignored). |
| **Public scents are named by the perfume they are inspired by** (`name` in `scents.js`), not the angel name (`angel`). Names follow `schema.sql`. | The owner wants the customer-facing name to be the "Inspired by" perfume. | Bottle labels for H3, H4, H8, H10 were redrawn to match. Do not switch back to the angel names. |
| **H (female) bottle covers use the `H.png` design** (maroon-to-pink, woman silhouette), redrawn in high quality; A (male) stays blue. | The owner wants the H cover to match the real H bottle art. | Applied to every H bottle image and the Uriel hero label. A.png and H.png in the root are loose reference files, not committed. |
| **A daily report is kept in `docs/DAILY_REPORT.md`** (git-ignored). After every push, or when the owner asks to read the file, write today's report: exactly 5 sentences of exactly 10 words each, in third person (no "we" or "I") and with no code, file or function names. A second push or read on the same day is combined into that day's one entry (still 5 sentences), not added as another. The instructions sit at the top of the file. | The owner wants a simple log of each day's work. | Never commit this file. Create the date heading if it is new; keep the newest date last. |
| **A restore signs everyone out** (`session_epoch` in `app_settings`), and the session role follows the account on every request. | A restored backup can bring back old accounts or passwords that old cookies matched. `app_settings` is kept on restore, so the counter can't roll back. | After restoring on the server, every user (including the admin) signs in again. |
| **Deploy installs the exact commit CI tested** (`git merge --ff-only $DEPLOY_SHA`). | `git pull` could fetch a newer, untested commit. | A deploy of an old SHA fails if the server is already ahead of it. |
| **Stock count corrections change only the current stock, never money.** (`scripts/stock_count_correction.py`) | The owner just wants the system to match the physical count; costs and capital were already recorded. | Capital, restocks, production records and batch costs are untouched. The change is dated now, so old months stay as they were (bulk past-month stock reads from the batch and does show it). |
| **The Stock Count page (HQ) does the same corrections in the app**, with a required reason, logged in the Admin Log. | The owner asked for easier fixes than the console script. The same rule applies: stock only, never money. | The console script stays for dev-copy data work; a correction made on the server is not re-done in dev. |
| **Mark paid settles all of one buyer's unpaid credit at that branch.** | Collecting from a person is one action, not one per receipt. | Scan Receipt still settles one receipt. |
| **Summary emails: profit is HQ only, and counts register sales only.** A branch manager's copy holds only that branch's numbers. | Cost of goods is an HQ number, and package orders are not branch sales. | The summary's gross profit can differ from the Financial Summary, which adds Closed package orders. Quiet days are skipped unless switched off; "Send one now" always sends. |
| **A missing database fails the test run, it does not skip it** (`REQUIRE_DB_TESTS=1` in CI and `scripts/check.py`). | A silent skip let a broken test reach CI. | Locally, plain `pytest` still skips with a loud banner; use `python scripts/check.py` before pushing. |

