# Accounts, business isolation and operator guide

## Deployment status

The integration database has the identity schema and an active Owner membership for the legacy business. The final review used read-only checks. Skip migration and bootstrap on this installation. The procedures below are for deployments that still need them.

Streamlit no longer creates any database tables at startup. An unmigrated database cannot authenticate users. The application never assigns an existing business through registration. Business 1 is reserved for the legacy installation. The explicit initialization command also reserves this ID on a fresh installation.

### Approved deployment only

Stop the old application and take a verified backup. Confirm the configured server, database, Windows identity and default SQL schema. Use a separate migration identity with DDL rights. On an existing installation, preserve the business schema and complete any separately approved financial migration first. Run the following from the repository root only after approval for the target database.

```powershell
.venv\Scripts\python.exe -m database.migrate_identity apply
```

This transaction creates four tables in separate SQLAlchemy metadata. It neither inserts users nor updates business records. Reapplying checks table presence and column names. An incomplete set or unexpected columns stops migration. This check does not compare every SQL type, index or constraint. Review schema drift manually.

| Table | Purpose |
|---|---|
| AuthAccounts | Unique normalized email, versioned salted password verifier, active flag and unique random membership sharing code |
| AuthMemberships | Unique user/business pair, constrained Owner, Manager or Viewer role, active flag and foreign keys |
| AuthSessions | SHA-256 digest of a random session token, membership foreign key and UTC idle and absolute deadlines |
| AuthThrottle | Digest of normalized email, fixed window deadline and reserved attempt count |

If deployment must be reverted **before any identity data exists**, stop application traffic and run the following only with rollback approval.

```powershell
.venv\Scripts\python.exe -m database.migrate_identity rollback-empty
```

This removes only the four empty identity tables. It refuses populated tables, including login-attempt records. For a populated installation, preserve identity and business data, keep the service offline and coordinate a reviewed recovery. Never expose the unauthenticated earlier application as a fallback.

### Initial owner for an existing business

1. Obtain approval for the exact business and independently verify the owner's identity, email control and authority to manage the business. Use a trusted local interactive console. Confirm the server and database again.
2. Use an unused email. Do not register the legacy owner through the public form first. The command refuses existing memberships, including disabled ones, and cannot link an existing account by email alone.
3. For the approved legacy business, run the command below. Check the displayed ID and business name before confirming. Have the owner enter and repeat a private password at the masked prompts. Never pass it on the command line.
4. Verify the owner can sign in and sees the intended business. The operation creates only an account and membership. Never use the demo generator to initialize access.

```powershell
.venv\Scripts\python.exe -m database.identity_admin bootstrap --business 1
```

For a new business, use **Register business**. A single transaction creates the business, settings, account and first Owner membership. Registration grants no other memberships. To add another registered user, verify their identity independently, obtain their email and membership code from **My account** over a private channel, then use **Settings → Business members**. The code identifies a particular account and cannot authenticate a session. Email ownership is not verified by the application. Members can switch among active memberships in the sidebar. Sign-in starts with the earliest active membership.

### Account lifecycle

An Owner can change another member's role or disable and restore that membership in Settings. These actions invalidate sessions for the affected membership. Owners cannot edit their own membership. Separate companies share one global account, so a business owner cannot disable the account across companies. For global account suspension or reactivation, an authorized local operator must verify the request and use the appropriate command. Both invalidate all sessions for that user. Check that a business retains an active owner before suspending its sole owner.

```powershell
.venv\Scripts\python.exe -m database.identity_admin deactivate
.venv\Scripts\python.exe -m database.identity_admin activate
```

Password changes require the current password and end all sessions. There is no password recovery or persistent sign-in.

## Access matrix

Each permission applies only inside the active business. Role checks run in backend services and SQLAlchemy hooks as well as the UI.

| Action | Owner | Manager | Viewer |
|---|:---:|:---:|:---:|
| Dashboard, filters and temporary chart layout | Yes | Yes | Yes |
| History, transaction lines and matching CSV export | Yes | Yes | Yes |
| Financial Reports and Advanced Analytics | Yes | Yes | Yes |
| Products, sales, purchases and expense posting | Yes | Yes | No |
| Inventory adjustments and inventory costing method | Yes | Yes | No |
| Data Import and full CSV/Excel dataset export | Yes | Yes | No |
| Save shared dashboard preferences and business settings | Yes | No | No |
| Demo generation in an empty business | Yes | No | No |
| Grant, change or revoke another membership | Yes | No | No |
| Change own password, sign out and switch to an authorized business | Yes | Yes | Yes |
| Global account activation, first legacy assignment or schema changes (operator CLI only) | No | No | No |

## Architecture and query review

The token is a 32-byte random value held in server-side Streamlit session state. Only its digest enters SQL Server. Each full rerun resolves user, membership, business, role and expiry from the database. A request-local context is removed on exit. Login and business switch replace the token and clear client workflow state, including the cart. Switches preserve the original absolute deadline. Sign-out revokes the database record. An invalid session clears the workspace on the next interaction.

The default policy is 30 minutes idle and eight hours absolute for an interactive workday. Consider a shorter idle timeout on shared terminals. Passwords use standard-library scrypt with N = 131072, r = 8, p = 1, a fresh 16-byte random salt and a 32-byte derived key. There are two concurrent hashing slots per process. New passwords must contain 15–256 characters and at least one non-whitespace character. The service checks the version, salt and verifier format before comparing derived keys with `compare_digest`. Malformed records and unknown accounts perform a dummy derivation and return a generic denial.

Login and password changes share a five-attempt limit per trimmed, case-folded email in a fixed 15-minute window. The service reserves each attempt in the database before checking the password. A password change also requires a live session before the reservation and again before changing credentials. A successful login or password change clears the counter.

| Area | Boundary and controls |
|---|---|
| Application and settings | Removed the global business constant, automatic table creation and write-on-read preferences. Settings use the active ID and administrative permission. |
| Dashboard and analytics | Sale, expense, product, purchase and movement queries use the active business. Caches recheck live membership before lookup and include session digest and business. Reporting caches include the data revision. Forecast cache keys include training inputs. |
| Sales, purchases and finance | Business comes from the active principal. Product maps come from scoped queries. Line parents and products must both belong to this business. Existing sale, purchase, expense, line and movement records cannot be edited through the application session. |
| Products and inventory | Product, costing settings, layers, source purchases, movement ownership, stock changes and transaction references are checked. ORM reads restrict both direct IDs and relationships. |
| History and downloads | All filters, totals, linked products and CSV queries stay in scope. The history page uses full reruns. Exports are delivered inline over the current Streamlit connection after authorization, avoiding shared download URLs. Spreadsheet formula prefixes are escaped. |
| Imports and demo | Product mapping and save-time checks use active product ownership. Import and full export require operations permission. Demo loading requires administrator permission and an empty business. |
| Maintenance | Initialization and legacy reconciliation are offline operator tools. The latter is deliberately limited to the original single-business demonstration and rejects mixed data. Neither is a web route. |

Application pages use `SessionLocal`. Its ORM hooks reject missing context, textual statements, bulk mutations, changed identities, detached objects, deletes and relationship reassignment. They check tables inside nested queries, including identity-table counts, and apply ownership criteria to business records and both sides of transaction lines. A cost layer with a purchase reference must have a matching purchase in the same business. An invalid reference hides the layer and blocks automatic opening-stock replacement while it has a positive balance. Investigate such discrepancies offline before posting more stock changes.

Flush and commit revalidate live authorization, using SQL Server lock hints while checking writes. Keep the application host clock synchronized to UTC. Treat service code, the database schema and the Streamlit process as trusted. Keep `MaintenanceSession`, direct connections, raw SQL and CLI tools out of page code. Only use mapped business queries with explicit ownership checks. The ORM hooks cannot enforce policy on arbitrary SQL executed with the database identity.

## Verification and limits

Run `.venv\Scripts\python.exe -m unittest discover -v`. Legacy calculation tests use explicit fixture identities and isolated maintenance sessions. Security tests bind both factories to temporary databases and exercise the real authentication, authorization and page paths. SQL Server DDL compilation complements SQLite rollback and reapplication tests.

- Before production, deploy behind HTTPS with protected WebSockets, strict origin and XSRF controls, access logging, constrained SQL privileges, protected backups and external registration and rate controls. The current throttle is account-based and can be abused for lockout. Plan retention and cleanup of expired sessions and throttle rows.
- Add verified email enrollment, MFA, secure operator recovery, security event auditing, and independent security and concurrency reviews. Never log login form contents, tokens or password verifiers.
- Registration is public. Duplicate registration outcomes can reveal whether an address is in use. Membership codes are reusable identifiers. Verify identity separately and protect the code. Review error messages and suppress detailed framework and database diagnostics in deployed clients.
- The security boundary is the application and trusted service code. A database administrator or raw connection can bypass ORM policy. Consider database row-level security and separate least-privilege identities as defense in depth.
- A screen already displayed or a file already delivered cannot be recalled. Revocation and expiry are enforced on subsequent interactions. Inline exports consume memory and large files may reach Streamlit message limits. Test target browsers and downloads before rollout.
- Historical data is never repaired by authentication. Review inconsistent legacy relationships separately. The cache revision is process-local, so external writes may take up to the reporting cache TTL to appear.

Design references include the OWASP [Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [Multi-Tenant Security](https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html) and [Session Management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) cheat sheets.

## Implementation and validation record

| Area | Files |
|---|---|
| Startup and setup | `app.py`, `README.md`, `ACCESS_CONTROL.md` |
| Database and identity | `database/connection.py`, `database/init_db.py`, `database/access.py`, `database/auth.py`, `database/identity.py`, `database/identity_admin.py`, `database/migrate_identity.py` |
| UI and settings | `modules/accounts.py`, `modules/app_settings.py`, `modules/settings_page.py` |
| Reporting | `modules/dashboard.py`, `modules/analytics.py`, `modules/future_analytics.py`, `modules/finance.py`, `modules/history.py` |
| Business operations | `modules/sales.py`, `modules/purchases.py`, `modules/products.py`, `modules/inventory.py`, `modules/inventory_costing.py` |
| Data transfer and maintenance | `modules/data_import.py`, `modules/downloads.py`, `modules/demo_data.py`, `modules/reconcile_demo.py` |
| Test coverage and fixture setup | `tests/legacy_context.py`, `tests/test_security.py`, `tests/test_analytics.py`, `tests/test_dashboard.py`, `tests/test_financial_audit.py`, `tests/test_history.py`, `tests/test_reconcile_demo.py` |

### Final integration review

All 76 tests passed with the integration virtual environment. The 51 business regressions cover financial calculations, inventory costing and reconciliation, history, dashboard, analytics and forecasting. The 25 migration and access tests cover isolated database setup, login and logout, password changes, throttling, expiration, revocation, role changes, business switching, page access, postings, imports, exports and cached reports.

Eight tests were added during this review. They cover malformed password records, attempts by revoked sessions, identity-table counts, cost-layer ownership, protection against replacing hidden receipts, Viewer and Manager page restrictions, import isolation and expiry between flush and commit.

Read-only SQL Server checks confirmed all 15 tables were readable and the sole legacy membership connected an active account to the business as an active Owner. Aggregate checks found zero discrepancies in sale and purchase totals against their lines, stock against remaining layers and movement sums, and business ownership of line products, movement products and receipt sources. No credentials were retrieved or changed. The operator had already verified interactive sign-in.

All account creation, permission changes and cross-business scenarios in this review ran on temporary SQLite databases. Earlier disposable SQL Server migration testing preceded the final review. The current suite does not establish SQL Server locking behavior under concurrent traffic, browser download behavior or production deployment security.
