# Game Group Site


## Requirements
- Authentication is done via a passwordless email auth system 
    - User requests authentication link by entering their email
    - System verifies email is in user database table
    - Generates one-time link (magic link)
    - Email is sent to user with link
    - User clicks link which verifies them
    - A JWT token is generated with their user ID and access level (viewer or contributor or admin, etc.)
- Authorization
    - Access is granted by verifying the JWT and the access levels contained therein
    - Three authorization levels: Viewer, Contributor, Admin (with inheritance)
    - A fourth flag, `is_groups_admin`, gates game group administration (`AuthDependencies.require_groups_admin`)
    - Authorizations are stored **per game group** on `game_group_users`; the JWT carries the cross-group union exposed by the `users_with_authorizations` view

## Use Cases

### User Use Cases
- **Request Authentication Link**
    - User enters email and clicks "Send Login Link"
    - System validates email format and sends request to backend
    - Backend checks if email exists in user table, generates one-time token, stores it, and sends magic link email
    - User sees success message to check their email
    - Magic link directs user to verification page which verifies the token and returns a JWT token if valid
    - Verification page either closes the window (if same session) or shows a success message and redirects to homepage after a few seconds (if different session)
    - System presents option to set/reset a PIN (stored on the user table using Argon2id) as a backup authentication method in case the user cannot receive new email currently.
- **Backup Authentication using PIN and last magic link**
    - User enters email and PIN and clicks "Login with PIN"
    - System validates email and PIN format and sends request to backend
    - Backend checks if email exists in user table, verifies the PIN against the hashed stored PIN and resets the last magic link to be unused and valid for 15 more minutes.
### Viewer Use Cases
- **View Game Library**
    - Games are displayed in a card grid layout with pagination (20 games per page)
    - Each game card shows title, owner, player count, BGG rating, image, and vote count
    - Cards flip to show additional details on click
    - Sortable by title, date added, owner, player count, BGG rating, or next-play vote count (ascending/descending)
    - Multiple sort keys can be combined
    - Full-text search by title or owner (debounced, 400 ms)
    - Navigation controls for pagination
- **View Game Details**
    - Full game information including description, tags, and BGG link
    - View which users have voted for the game
    - View which users have favorited the game
- **View Play Log**
    - Paginated list of past play sessions (5 per page) in reverse chronological order
    - Each session shows date, location, games played, and notes
    - Notes appear on their own line below the "Notes:" label, with the line feeds / carriage returns the user typed preserved (`white-space: pre-wrap` on the notes line); long lines still wrap
    - Top-5 requested games (by vote count) shown at the top of the page
- **View Current User Info**
    - Display email, username, and authorization levels
- **Switch Game Group**
    - A `<select>` in the navbar (next to the user name) lists the groups the current user belongs to (`GET /api/v1/auth/game-group`)
    - Defaults to the last selected group (persisted in localStorage as `game_group_id`) or the user's first group
    - Changing the group re-scopes the Games Library, Game Night (sessions, requested games, votes, discussion), and the nav logo

### Contributor Use Cases (includes all Viewer capabilities)
- **Add Games Manually**
    - Form with fields:
        - Game title (required)
        - Game owner/username (required)
        - Minimum players (required)
        - Maximum players (required)
        - BoardGameGeek link (optional)
        - BoardGameGeek rating (optional)
- **Add Games by BGG Link**
    - Provide BGG URL and owner (both required)
    - Extract the BGG game ID from the URL
    - Reuse cached BGG JSON from the `games_json` table when available (`use_cached_info`), otherwise fetch live
    - System scrapes game data from BoardGameGeek
        - Cloudflare challenges are solved through the optional FlareSolverr proxy
        - Falls back to the Wayback Machine copy of the BGG page when BGG blocks the request
    - Auto-populates title, description, short description, image, player counts, and BGG rating
    - Cache the raw BGG JSON in the `games_json` table keyed by BGG ID
    - Upsert the game into the library, keyed on BGG link + owner
- **Upload Games via CSV**
    - Bulk import games from CSV file
    - Required columns: title, owner, min_players, max_players
    - Optional columns: bgg_link, bgg_rating, description, tags, image_url
- **Vote for Next Play**
    - Toggle vote on games from the Games Library or the Play Log requested-games table
    - Votes are tracked per user and displayed on game cards and in the requested-games table
    - Votes are scoped per game group — keyed on (game_group_id, user_email, game)
- **Favorite Games**
    - Mark games as favorites
    - Favorites are tracked per user
- **Log a Play Session**
    - Date/time picker (defaults to next Tuesday at 18:00)
    - Free-text location field
    - Multi-select game picker with search
    - "Populate from Votes" button pre-fills games from the requested-games table
    - Attendees multi-select: checkbox list of the selected group's members; stored as an array of emails on the session row, displayed as usernames in the session view
    - Free-text multi-line notes field (textarea); line breaks typed into it are preserved when the session is displayed
- **Discuss upcoming play session**
    - Comment section for users to post comments about the upcoming game night session
    - Comments are stored in the backend and displayed for the last 14 days or since the last game night session was logged
    - If the user is the guest user, they will be allowed to provide a contributor name for the comment or be posted as "Anonymous Coward".

### Admin Use Cases (includes all Contributor capabilities)
- **Delete Games**
    - Remove games from the library
- **Manage Users**
    - View all users in the system, scoped to the selected game group
    - Add new users with email and username (also creates membership in the selected group)
    - Set user authorization levels (Viewer, Contributor, Admin, Groups Admin) for the selected group
    - Update user authorizations (edits the selected group's `game_group_users` membership row)
    - Delete users from the system (account-level; also removes their `game_group_users` rows)
- **Manage Game Groups** (requires the `is_groups_admin` authorization)
    - Select a game group from a dropdown (name + member count), defaulting to "Default"
    - Create a group: name (required), description (optional)
    - Edit the selected group's name and description
    - Delete the selected group — blocked if it is the seeded "Default" group or still has votes, play sessions, or comments
    - Add an existing user to the selected group, or remove selected users from it (membership row only — the account and its other group authorizations are untouched)
    - Upload a group logo (PNG/JPEG/WebP/GIF, max 5 MB) from the group form; the nav logo follows the group selected in the switcher and falls back to the site logo when a group has none. The seeded "Default" group is initialized with the site logo at backend startup
- **Update Game Images**
    - Batch update missing game images by scraping BoardGameGeek
    - Processes games with BGG links but missing images
- **Delete Play Log Sessions**
    - Remove individual play session records

```plantuml
@startuml
left to right direction

' Actors with inheritance
actor User
actor Viewer
actor Contributor
actor Admin

Viewer --|> User
Contributor --|> Viewer
Admin --|> Contributor

' Authentication Use Cases (all users)
User --> (Request Authentication Link)
User --> (Verify Authentication Link)
(Verify Authentication Link) ..> (Generate JWT Token) : <<include>>

' Game Library Viewing (Viewer+)
Viewer --> (View Game Library)
(View Game Library) ..> (Fetch Game Data) : <<include>>
(View Game Library) ..> (Sort Games) : <<extend>>
(View Game Library) ..> (Filter Games) : <<extend>>
Viewer --> (View Game Details)
Viewer --> (View Game Votes)
Viewer --> (Switch Game Group)

' Game Management (Contributor+)
Contributor --> (Add Game Manually)
Contributor --> (Add Game by BGG Link)
Contributor --> (Upload Games via CSV)
Contributor --> (Vote for Next Play)
Contributor --> (Favorite Game)
Contributor --> (Log Play Session)

' Add Game by BGG Link sub-use-cases
(Add Game by BGG Link) ..> (Extract BGG ID from URL) : <<include>>
(Add Game by BGG Link) ..> (Fetch BGG Game Data) : <<include>>
(Fetch BGG Game Data) ..> (Read Cached BGG JSON) : <<extend>>
(Fetch BGG Game Data) ..> (Scrape BGG Page) : <<extend>>
(Scrape BGG Page) ..> (Solve Cloudflare via FlareSolverr) : <<extend>>
(Scrape BGG Page) ..> (Fetch Wayback Machine Copy) : <<extend>>
(Add Game by BGG Link) ..> (Parse Game Info from BGG Data) : <<include>>
(Add Game by BGG Link) ..> (Cache BGG JSON Data) : <<include>>
(Add Game by BGG Link) ..> (Upsert Game Record) : <<include>>

' Admin Functions (Admin only)
Admin --> (Manage Users)
Admin --> (Delete Game)
(Manage Users) ..> (Add User) : <<extend>>
(Manage Users) ..> (Delete User) : <<extend>>
(Manage Users) ..> (Update User Authorizations) : <<extend>>
Admin --> (Manage Game Groups)
(Manage Game Groups) ..> (Create Game Group) : <<extend>>
(Manage Game Groups) ..> (Edit Game Group) : <<extend>>
(Manage Game Groups) ..> (Delete Game Group) : <<extend>>
(Manage Game Groups) ..> (Manage Group Membership) : <<extend>>
(Manage Game Groups) ..> (Upload Group Logo) : <<extend>>
Admin --> (Update Game Images from BGG)
Admin --> (Delete Play Log Session)

@enduml
```


## Architecture

```plantuml
@startuml
actor User
actor Viewer
actor Contributor
actor Admin
'inheritance chain: Viewer > User, Contributor > Viewer, Admin > Contributor
Viewer --|> User
Contributor --|> Viewer
Admin --|> Contributor

rectangle "Self-Hosted Server (Docker Compose)" {
    component "Frontend" <<Docker Container>> <<Nginx>> {
        component "Brython App"
    }
    component "Backend" <<Docker Container>> <<FastAPI>> {
        component "FastAPI App"
    }
    component "FlareSolverr" <<Docker Container>> <<optional>> {
        component "Cloudflare Solver"
    }
    component "Database" <<Docker Container>> <<PostgreSQL>> {
        component "PostgreSQL DB"
    }
}
rectangle "External Services" {
    component "Email Service" <<External Service>> <<Forward Email SMTP>> {
    }
    component "BoardGameGeek" <<External Service>> {
    }
    component "Wayback Machine" <<External Service>> {
    }
}
"FastAPI App" -d-> "Email Service" : Send Auth Emails <<SMTP>>
"Brython App" -r-> "FastAPI App" : REST/JSON API calls <<HTTPS, via Nginx /api proxy>>
"FastAPI App" -r-> "PostgreSQL DB" : SQL Queries
"FastAPI App" -d-> "Cloudflare Solver" : Delegate BGG fetch <<request.get>>
"Cloudflare Solver" -d-> "BoardGameGeek" : Fetch BGG page <<browser, returns HTML + cookies>>
"FastAPI App" ..> "BoardGameGeek" : Direct fetch fallback
"FastAPI App" ..> "Wayback Machine" : Archived copy fallback

User --> "Brython App" : Interact with UI <<HTTPS>>
@enduml
```
### FastAPI Routes

All API routes are versioned under the `/api/v1` prefix.

All record identifiers exposed in routes and JSON payloads are **external IDs**: GUID7 UUIDs (`external_id` columns, generated by PostgreSQL 18 `uuidv7()`). Since the external-ids-only migration (2026-12-03) the `external_id` UUID is the *only* primary key on every entity table — the internal `SERIAL` keys are gone entirely.

#### Authentication (`/api/v1/auth`)
- `POST /api/v1/auth/action/request-link` - Request a one-time authentication link via email (only sends if email exists in user table); always one-time and the link is **never** returned in the response — the reusable-link path is admin-only (see `/api/v1/admin/user/magic-link`)
- `POST /api/v1/auth/action/verify-link` - Verify the one-time authentication link and return JWT token
- `GET /api/v1/auth/me` - Get current authenticated user information including authorizations
- `POST /api/v1/auth/action/set-pin` - Set or reset the PIN for the authenticated user (viewer access required)
- `POST /api/v1/auth/action/login-with-pin` - Authenticate using email and PIN backup, returning a JWT
- `GET /api/v1/auth/game-group` - List the game groups the current user belongs to, with `external_id`, `name`, and a `has_image` flag (viewer access required)
- `GET /api/v1/auth/game-group/{group_id}/image` - Serve a group's logo image by external GUID7 id; deliberately unauthenticated because `<img>` tags cannot send the Bearer header — the GUID7 id is the capability

#### Games (`/api/v1/game`)
- `GET /api/v1/game` - Retrieve the list of games with pagination, optional sorting, filtering, and full-text search; `game_group_id` (external GUID7) is **required** — results are limited to games whose owner is a member of that group and the caller must hold viewer in that group (missing param → 400, junk/unknown group → 404, non-member → 403)
- `POST /api/v1/game` - Add or update a game in the library (contributor access required)
- `POST /api/v1/game/action/add-game-by-bgg-link` - Add or update a game from a BoardGameGeek URL, optionally using cached BGG JSON first (contributor access required)
- `POST /api/v1/game/upload-csv` - Upload CSV file to bulk import games (contributor access required)
- `GET /api/v1/game/download-csv` - Download the selected game group's games as a CSV file; `game_group_id` (external GUID7) is **required** and rows are filtered to games owned by that group's members (missing param → 400, junk/unknown group → 404, non-member → 403)
- `DELETE /api/v1/game/{game_id}` - Delete a game from the library by external GUID7 id (**is_groups_admin** required — the catalog is global, so deletion is gated above per-group admin; owner decision 2026-12-04)
- `GET /api/v1/game/{game_id}/vote` - Get aggregate vote information for a game by external GUID7 id — `total_votes` plus the caller's own `user_has_voted`; individual vote rows are deliberately not returned (privacy, matching `/game-night/voters`), optionally scoped by `game_group_id` (viewer access required)
- `POST /api/v1/game/{game_id}/vote` - Record or remove a next-play vote for a game by external GUID7 id, optionally scoped by `game_group_id` (viewer access required)

#### Play Log (`/api/v1/game-night`)
- `GET /api/v1/game-night` - Retrieve paginated game night sessions in reverse chronological order, optionally filtered by `game_group_id` (external GUID7) (viewer access required). Each session carries `attendees` (member emails) plus `attendee_names` (usernames resolved server-side for display)
- `POST /api/v1/game-night` - Create a new game night session entry, optionally scoped to a `game_group_id` (contributor access required). Optional `attendees` is a list of group-member emails; any email not a member of the session's group is rejected with 400
- `GET /api/v1/game-night/group-members` - Retrieve the selected game group's members (email + username) for the session form's attendee multi-select, optionally filtered by `game_group_id` (viewer access required)
- `GET /api/v1/game-night/requested-games` - Retrieve the top voted games for next play, optionally filtered by `game_group_id` (viewer access required)
- `GET /api/v1/game-night/vote-counts` - Retrieve active next-play vote counts per game, optionally filtered by comma-separated external GUID7 game ids and by `game_group_id` (viewer access required)
- `DELETE /api/v1/game-night/{session_id}` - Delete a game night session by external GUID7 id (admin access required)
- `GET /api/v1/game-night/discussion` - Retrieve recent discussion comments for the upcoming game night session, optionally filtered by `game_group_id` (viewer access required)
- `POST /api/v1/game-night/discussion` - Post a comment to the upcoming game night discussion, optionally scoped to a `game_group_id` (viewer access required)
- `DELETE /api/v1/game-night/discussion/{comment_id}` - Delete a discussion comment by external GUID7 id (admin access required)

#### Admin (`/api/v1/admin`)
- `GET /api/v1/admin/authorization` - Get a list of all available authorizations/roles in the system (admin access required)
- `GET /api/v1/admin/vote-history` - Return each game's next-play vote counts for the last 12 calendar weeks, optionally filtered by `game_group_id` (external GUID7 id) (admin access required)
- `GET /api/v1/admin/game-group` - List all game groups with `external_id`, `name`, `description`, `member_count`, and a `has_image` flag (admin access required)
- `POST /api/v1/admin/game-group` - Upsert a game group (`GameGroupUpsert`; optional `external_id` for updates, keyed on `name` for creates) (**is_groups_admin** required)
- `POST /api/v1/admin/game-group/{group_id}/image` - Upload the group's logo (`GameGroupImageUpload`: base64 `image_base64` + `content_type`, sent as JSON; validated against a MIME allowlist + magic bytes with a 5 MB cap) (**is_groups_admin** required)
- `DELETE /api/v1/admin/game-group/{group_id}` - Delete a game group by external GUID7 id; `409` if the group is non-empty or is "Default" (**is_groups_admin** required)
- `GET /api/v1/admin/game-group/{group_id}/user` - List the users who are members of a game group, with filtering and pagination (admin access required)
- `POST /api/v1/admin/game-group/{group_id}/user` - Add an existing user to the group (`GameGroupMemberRequest`: `email`; `404` if the user does not exist) (**is_groups_admin** required)
- `DELETE /api/v1/admin/game-group/{group_id}/user/{user_email}` - Remove a user's membership row from the group (**is_groups_admin** required)
- `GET /api/v1/admin/user` - Get one or more users in the system with filtering and pagination (admin access required)
- `POST /api/v1/admin/user` - Upsert user information; `UserUpsert.game_group_id` selects which group's membership row carries the authorizations, falling back to Default (admin access required)
- `POST /api/v1/admin/user/magic-link` - Generate a reusable (non-one-time) magic link for an existing user and return it for out-of-band delivery (`MagicLinkRequest`: `email`; `404` if the user does not exist) (admin access required)
- `DELETE /api/v1/admin/user/{username}` - Delete a user from the system by username, including their `game_group_users` rows (admin access required)

<hr>

```plantuml
@startuml
title Passwordless Email Authentication Flow
actor User
participant "Brython App" as Brython
participant "FastAPI App" as FastAPI
participant "PostgreSQL DB" as DB
participant "Email Service" as EmailService
participant "Cloud Email SMTP" as CloudEmailSMTP
participant "Cloud Email Service" as CloudEmailService
User -> Brython : Request Auth Link
Brython -> FastAPI : POST /api/v1/auth/action/request-link
FastAPI -> EmailService : Send Auth Email
EmailService -> CloudEmailSMTP : Send Email via SMTP
CloudEmailSMTP -> CloudEmailService : Deliver Email
EmailService --> FastAPI : Email Sent Confirmation
FastAPI --> Brython : Auth Link Sent
User -> EmailService : Receive Auth Email
User -> Brython : Click Auth Link
Brython -> FastAPI : POST /api/v1/auth/action/verify-link
FastAPI -> DB : Retrieve Token
' DB --> FastAPI : Token Validated
FastAPI --> FastAPI : Verify Token and Generate JWT
FastAPI -> DB : Mark Token as Used
FastAPI --> Brython : Return JWT
@enduml
```
### Tech Requirements
- Stack
    - Frontend
        - Brython (latest, loaded from the jsDelivr CDN), running as static files served by Nginx
        - ONLY uses REST/JSON API of the backend (no form posts), calling same-origin `/api` which Nginx reverse-proxies to the backend
    - Business Logic
        - FastAPI served by uvicorn on Python
        - PyJWT (HS256) for tokens, argon2-cffi (Argon2id) for PIN hashing, psycopg2 for database access, curl-cffi for BGG scraping
    - Database
        - PostgreSQL (18+ required for the built-in `uuidv7()` used for GUID7 external IDs)
    - BGG scraping support
        - Optional FlareSolverr container to solve Cloudflare challenges, with Wayback Machine fallback
- Hosting
    - Self-hosted on a personal server, deployed entirely with Docker Compose (`compose.yml`, with `compose-dev.yml` overrides for dev)
    - All services (frontend, backend, PostgreSQL, FlareSolverr) run as containers on the Compose network
    - Configuration and secrets (DB credentials, JWT key, email credentials) supplied via per-environment `.env` files (`.env.dev` / `.env.prod`, selected by `make ENVIRONMENT=...`)
- Email Service
    - Third-party email service (Forward Email)
    - FastAPI backend interacts with the email service via SMTP over SSL (smtp.forwardemail.net, port 465) to send authentication emails
- Containerization
    - Docker Compose stack: postgres, backend, frontend, and flaresolverr services
    - Backend image: Python slim image running uvicorn
    - Frontend image: nginx image serving the Brython static files and proxying `/api`, `/docs`, `/redoc`, and `/openapi.json` to the backend; `client_max_body_size 8m` on `/api` so a 5 MB logo upload (~7 MB as base64 JSON) is not rejected by nginx's 1 MB default
- Security
    - HTTPS for all communications between the user and the frontend; Nginx terminates TLS and redirects HTTP to HTTPS
    - TLS certificates: self-signed for local dev (`make cert-dev`), Let's Encrypt via certbot for production (`make cert-prod`)
    - JWT (HS256) signed with a secret from the environment
    - User PINs stored hashed with Argon2id
    - CORS restricted to configured `ALLOWED_ORIGINS`
    - Frontend-to-backend proxying stays on the private Compose network (`http://backend:8000`)


### Code organization
```
backend/
├── main.py                        # Application class (FastAPI setup and startup)
├── database_service.py            # DatabaseService (shared DB access layer)
├── db_definition.py               # DatabaseDefinition (schema creation)
├── auth_dependencies.py           # AuthDependencies (JWT auth FastAPI deps)
├── default_group_logo.png         # Seed logo for the Default game group
├── requirements.txt
├── Dockerfile
└── routers/
    ├── __init__.py
    ├── admin/
    │   ├── __init__.py
    │   ├── router.py              # AdminRouter (user management routes)
    │   └── models.py              # Pydantic models: UserUpsert
    ├── auth/
    │   ├── __init__.py
    │   ├── router.py              # AuthRouter (login/verify/me routes)
    │   ├── models.py              # Pydantic models: AuthRequest, VerifyLinkRequest
    │   ├── auth_service.py        # AuthService (token generation/verification)
    │   └── email_service.py       # EmailService (SMTP magic-link delivery)
    ├── game/
    │   ├── __init__.py
    │   ├── router.py              # GameRouter (CRUD, vote, favorite, CSV routes)
    │   ├── models.py              # Pydantic models: GameCreate, AddGameByBGGLink, VoteRequest
    │   ├── helpers.py             # upsert_game_to_db() helper
    │   ├── bgg_scraper.py         # BGGScraper (BoardGameGeek scraper)
    │   ├── csv_service.py         # CSVService (bulk CSV upload/download)
    │   └── vote_service.py        # VoteService (game vote logic)
    └── game_night/
        ├── __init__.py
        ├── router.py              # GameNightRouter (session CRUD, requested-games)
        └── models.py              # Pydantic models: GameNightSessionCreate

frontend/
├── app.py                         # App class (main entry point, wires components)
├── auth.py                        # Auth (magic-link request handler)
├── config.py                      # Configuration (BASE_URL)
├── current_user.py                # CurrentUser (JWT/session state)
├── game_card.py                   # GameCard (renders individual game tile HTML)
├── game_library_updater.py        # GameLibraryUpdater (BGG bulk refresh)
├── games_grid.py                  # GamesGrid (pagination, sorting, search, votes/favorites)
├── games_library.py               # GamesLibrary (add-game and CSV upload forms)
├── navigation.py                  # Navigation (hash routing, auth-gated nav)
├── game_night.py                    # PlayLog (requested games, log form, past sessions)
├── user_admin.py                  # UserAdmin (admin user management panel)
├── user_login.py                  # UserLogin (login form, logout)
├── vote_mixin.py                  # VoteMixin (shared next-play vote toggle logic)
├── index.html                     # Main HTML page
├── main.css                       # Main stylesheet
├── nginx.conf                     # Nginx configuration
├── Dockerfile
└── auth/
    └── action/
        ├── config.py              # Verify-link page configuration
        ├── verify_link_handler.py # VerifyLinkHandler (token verification + JWT storage)
        ├── verify-link            # Verify link HTML page
        └── verify-link.css        # Verify link styles
```


### Class Diagram - Frontend

```plantuml
@startuml
skinparam linetype polyline
class App {
    - current_user: CurrentUser
    - library_updater: GameLibraryUpdater
    - user_admin: UserAdmin
    - user_login: UserLogin
    - games_grid: GamesGrid
    - games_library: GamesLibrary
    - game_night: GameNight
    - navigation: Navigation
    + _on_user_ready(): void
}

class Auth {
    - button_default_text: String
    + submit_login_request(email, email_input, message_div, submit_btn): void
    + submit_pin_login_request(email, pin, email_input, pin_input, message_div, submit_btn): void
    - _handle_login_response(req, email, email_input, message_div, submit_btn): void
    - _handle_login_error(req, message_div, submit_btn): void
}

class CurrentUser {
    - update_navigation: callback
    - on_ready: callback
    - current_user_info: dict
    - logged_in: bool
    + get_current_user_info(): void
}

class UserLogin {
    - auth: Auth
    - current_user: CurrentUser
    + handle_login(event): void
    + handle_pin_login(event): void
    + handle_logout(event): void
    + display_user_info(data): void
    - _restore_remembered_email(): void
    - _show_magic_link_tab(event): void
    - _show_pin_tab(event): void
}

class Navigation {
    - current_user: CurrentUser
    - user_admin: UserAdmin
    - games_grid: GamesGrid
    - user_login: UserLogin
    - game_night: GameNight
    + has_authorization(permission): bool
    + set_element_visibility(element_id, visible): void
    + redirect_to_about(): void
    + update_navigation(): void
    - _reload_user_groups(): void
    - _update_nav_logo(group_id): void
    - _set_switcher_visible(visible): void
    - _load_user_groups(): void
    - _render_group_selector(): void
    - _handle_group_change(event): void
}

class GamesLibrary {
    - games_grid: GamesGrid
    - add_game_form_visible: bool
    - csv_upload_form_visible: bool
    - add_game_by_bgg_form_visible: bool
    + show_notification(message, message_type, duration): void
    + show_add_game_form(): void
    + hide_add_game_form(): void
    + show_csv_upload_form(): void
    + hide_csv_upload_form(): void
    + show_add_game_by_bgg_form(): void
    + hide_add_game_by_bgg_form(): void
    + handle_add_game(event): void
    + handle_add_game_by_bgg(event): void
    + handle_csv_upload(event): void
}

class GamesGrid {
    - current_user: CurrentUser
    - current_page: int
    - games_per_page: int
    - sort_list: list
    - search_query: String
    - _search_timer: int
    + show_notification(message, message_type, duration): void
    + load_games(page): void
    + render_pagination(total_pages, current_page, container): void
    + handle_pagination_click(event): void
    + render_sort_controls(): void
    - _bind_sort_events(): void
    - _compute_filter(): String
    + add_sort_row(event): void
    + handle_sort_field_change(event): void
    + handle_direction_toggle(event): void
    + handle_remove_sort(event): void
    - _handle_search_input(event): void
    + handle_card_flip(event): void
    + delete_game(event): void
    + toggle_vote(event): void
    + toggle_favorite(event): void
}

class GameCard {
    - game: dict
    - current_user: CurrentUser
    - authorizations: dict
    + render(): String
}

class UserAdmin {
    - current_user: CurrentUser
    - add_user_form_visible: bool
    - update_auth_form_visible: bool
    - game_groups: list
    - current_group_id: String
    + has_authorization(permission): bool
    + show_notification(message, message_type, duration): void
    + show_add_user_form(): void
    + hide_add_user_form(): void
    + show_update_auth_form(): void
    + hide_update_auth_form(): void
    + handle_update_auth_submit(event): void
    + handle_add_user_submit(event): void
    + load_users(): void
    + load_vote_history(): void
    + get_selected_users(): list
    + delete_selected_users(): void
    + request_magic_link(): void
    + show_magic_link(magic_link, email): void
    + load_game_groups(): void
    + render_group_selector(): void
    + handle_group_select(event): void
    + get_current_group(): dict
    + show_group_form(mode): void
    + hide_group_form(): void
    + handle_group_form_submit(event): void
    - _upload_group_image(group_external_id, image_base64, content_type): void
    + delete_selected_group(): void
    + show_add_existing_user_form(): void
    + hide_add_existing_user_form(): void
    + handle_add_existing_user_submit(event): void
    + remove_selected_from_group(): void
}

class GameNight {
    - current_user: CurrentUser
    - _current_page: int
    - _all_games: list
    - _group_members: list
    - _pending_game_id: int
    - _pending_game_title: String
    + load(): void
    + toggle_vote(event): void
    - _next_tuesday_6pm(): String
    - _show_hide_log_play_button(): void
    - _has_contributor_or_admin(): bool
    - _bind_log_form_btn(): void
    - _show_log_form(): void
    - _hide_log_form(): void
    - _load_requested_games(): void
    - _render_log_form(): void
    - _load_all_games_for_dropdown(): void
    - _load_group_members(): void
    - _render_attendee_list(): void
    - _update_game_select(query): void
    - _handle_game_search(event): void
    - _handle_select_change(event): void
    - _handle_add_play_game_btn(event): void
    - _add_selected_game(game_id, game_title): void
    - _remove_selected_game(event): void
    - _get_selected_games(): list
    - _set_selected_games(games): void
    - _render_selected_games(): void
    - _populate_from_votes(event): void
    - _handle_submit(event): void
    - _clear_message(el): void
    - _load_sessions(page): void
    - _handle_delete_session(event): void
    - _render_sessions_pagination(total_pages, current_page, container): void
    - _handle_pagination_click(event): void
    - _is_guest(): bool
    - _load_discussion(): void
    - _render_discussion_comments(comments, container): void
    - _render_discussion_form(container): void
    - _handle_post_comment(event): void
    - _handle_delete_comment(event): void
}

class VoteMixin {
    + show_notification(message, message_type): void
    + toggle_vote(event): void
    - _fetch_vote_status(game_id, button, original_text): void
    - _submit_vote(game_id, vote_value, button, original_text): void
    - _fetch_updated_vote_state(game_id, button, original_text): void
    - _update_vote_button(button, count, user_voted): void
    - _restore_vote_button(button, original_text): void
}

class GameLibraryUpdater {
    + refresh_game_data(event): void
}

class VerifyLinkHandler {
    + get_query_param(param_name): String
    + verify_link(token): void
    - _set_step(state, icon, text): void
    - _add_step(state, icon, text): void
    - _close_or_redirect(): void
    - _show_pin_setup(jwt_token): void
}

App --> CurrentUser
App --> UserLogin
App --> Navigation
App --> GamesLibrary
App --> GamesGrid
App --> UserAdmin
App --> GameLibraryUpdater
App --> GameNight
UserLogin --> Auth
UserLogin --> CurrentUser
Navigation --> CurrentUser
Navigation --> UserLogin
Navigation --> UserAdmin
Navigation --> GamesGrid
Navigation --> GameNight
GamesLibrary --> GamesGrid
GamesGrid --> CurrentUser
GamesGrid --> GameCard
UserAdmin --> CurrentUser
GamesGrid --|> VoteMixin
GameNight --> CurrentUser
GameNight --|> VoteMixin
GameCard --> CurrentUser
@enduml
```

### Class Diagram - Backend

```plantuml
@startuml
left to right direction
skinparam linetype polyline 

' package "Application" {
    class Application {
        - db_service: DatabaseService
        - app: FastAPI
        - logger: Logger
        - _configure_logging(): void
        - _create_app(): FastAPI
        - _configure_cors(app): void
        - _register_startup_events(app): void
        - _include_routers(app): void
    }
' }

' package "Routers" {
    class AuthRouter {
        - db_service: DatabaseService
        - auth_service: AuthService
        - email_service: EmailService
        - auth_dependencies: AuthDependencies
        - router: APIRouter
        - _build_router(): APIRouter
        - _get_current_user_info(current_user): dict
        - _request_auth_link(auth_request, request): dict
        - _verify_auth_link(verify_request): dict
        - _set_pin(set_pin_request, current_user): dict
        - _login_with_pin(login_request): dict
        - _get_user_game_groups(current_user): dict
        - _get_game_group_image(group_id): Response
    }

    class AdminRouter {
        - db_service: DatabaseService
        - auth_dependencies: AuthDependencies
        - router: APIRouter
        - _build_router(): APIRouter
        - _get_authorizations(current_user): dict
        - _get_vote_history(current_user, game_group_id): dict
        - _get_users(limit, offset, sort_by, sort_order, filter_criteria, current_user): dict
        - _upsert_user(user, current_user): dict
        - _issue_magic_link(link_request, request): dict
        - _delete_user(username, current_user): dict
        - _resolve_game_group(group_external_id): int
        - _get_game_groups(current_user): dict
        - _upsert_game_group(group, current_user): dict
        - _upload_game_group_image(group_id, upload): dict
        - _delete_game_group(group_id, current_user): dict
        - _get_group_users(group_id, limit, offset, sort_by, sort_order, current_user): dict
        - _add_group_user(group_id, member, current_user): dict
        - _remove_group_user(group_id, user_email, current_user): dict
    }

    class GameRouter {
        - db_service: DatabaseService
        - auth_dependencies: AuthDependencies
        - bgg_scraper: BGGScraper
        - csv_service: CSVService
        - vote_service: VoteService
        - router: APIRouter
        - _build_router(): APIRouter
        - _get_games(limit, offset, sort_by, sort_order, filter_criteria, search, columns, current_user, game_group_id): dict
        - _upsert_game(game, current_user): dict
        - _upsert_game_by_bgg_link(request, current_user): dict
        - _upload_games_csv(file, current_user): dict
        - _download_games_csv(current_user): Response
        - _delete_game(game_id, current_user): dict
        - _get_game_votes(game_id, current_user, game_group_id): dict
        - _vote_on_game(game_id, vote_request, current_user, game_group_id): dict
        - _resolve_group_internal_id(game_group_external_id): int
    }

    class GameNightRouter {
        - db_service: DatabaseService
        - auth_dependencies: AuthDependencies
        - router: APIRouter
        - _build_router(): APIRouter
        - _get_game_night_sessions(limit, offset, current_user, filter_criteria, game_group_id): dict
        - _create_game_night_session(session, current_user): dict
        - _get_group_members(game_group_id): dict
        - _get_requested_games(limit, current_user, game_group_id): dict
        - _get_vote_cutoff(current_user, game_group_id): datetime
        - _get_vote_counts(game_ids, current_user, game_group_id): dict
        - vote_counts_by_game(game_ids, cutoff, game_group_id): dict
        - _delete_game_night_session(session_id, current_user): dict
        - _get_comment_cutoff(current_user, game_group_id): datetime
        - _get_discussion_comments(current_user, game_group_id): dict
        - _post_discussion_comment(comment, current_user): dict
        - _delete_discussion_comment(comment_id, current_user): dict
    }
' }

' package "Services" {
    class DatabaseService {
        - db_params: dict
        - definition: DatabaseDefinition
        + initialize_database(): void
        + get_connection(): Connection
        + read_table(table_name, filter_criteria, columns, sort_by, sort_order, limit, offset, count_only, search_query, search_columns): list
        + upsert_records(table_name, records, exclude_none): tuple
        + delete_records(table_name, records): tuple
        + parse_http_filter_criteria(raw): list
        - _get_table_columns(table_name): dict
        - _sql_value_expr(col, v, col_types): str
        - _require_known_columns(cols, col_types, table_name): void
        - _build_where_clause(...): str
    }

    class DatabaseDefinition {
        - db_service: DatabaseService
        + initialize(): void
        + create_auth_links_table(): void
        + create_games_table(): void
        + create_games_json_table(): void
        + create_users_table(): void
        - _parse_initial_users(): list
        + initialize_users_table(): void
        + create_game_votes_table(): void
        + create_game_night_sessions_table(): void
        + create_game_night_comments_table(): void
        + create_game_groups_table(): void
        + initialize_game_groups_table(): void
        + get_default_game_group_external_id(): str
        + create_game_group_users_table(): void
        + initialize_game_group_users_table(default_group_external_id): void
        + create_games_users_table(): void
        + create_games_with_users_view(): void
        + create_users_with_authorizations_view(): void
        + seed_default_group_image(): void
    }

    class AuthService {
        - base_url: String
        - db_service: DatabaseService
        - jwt_secret: String
        - jwt_algorithm: String
        + verify_user_exists(email): bool
        + generate_auth_token(): String
        + get_token_expiration(minutes): datetime
        + build_magic_link(email, minutes, base_url, one_time_link): String
        + verify_token(token): dict
        + store_auth_token(email, token, expires_at, one_time_link): void
        + mark_token_as_used(token): void
        + create_jwt(email, expires_in_hours): String
        + validate_pin_format(pin): void
        + set_pin(email, pin): void
        + verify_pin_and_reactivate_link(email, pin): void
        - _reactivate_last_token(email): void
    }

    class EmailService {
        - sender_email: String
        - password: String
        - from_email: String
        + send_auth_email(email, magic_link): void
    }

    class AuthDependencies {
        - jwt_secret: String
        - jwt_algorithm: String
        + verify_jwt_token(token): dict
        + get_current_user(authorization): dict
        + require_contributor(current_user): dict
        + require_admin(current_user): dict
        + require_groups_admin(current_user): dict
        + require_viewer(current_user): dict
        - _get_current_user_dependency(): callable
        - _get_require_contributor_dependency(): callable
        - _get_require_admin_dependency(): callable
        - _get_require_groups_admin_dependency(): callable
        - _get_require_viewer_dependency(): callable
    }

    class BGGScraper {
        - logger: Logger
        - _session: Session
        - _flaresolverr_enabled: bool
        - _flaresolverr_url: String
        - _flaresolverr_timeout: float
        - _flaresolverr_max_timeout: int
        + __init__()
        - _load_flaresolverr_config(): void
        - _is_bgg_url(url): bool
        + validate_bgg_url(url): bool
        + extract_bgg_id_from_url(url): Optional[int]
        - _fetch_via_flaresolverr(url): Optional[String]
        - _apply_flaresolverr_cookies(cookies): void
        - _fetch_web_page(url): String
        - _parse_image_url(html_content): Optional[String]
        - _parse_game_data(html_content): Optional[dict]
        + get_game_image_url(url): Optional[String]
        + get_game_data(url): Optional[dict]
        - _get_game_data_webarchive(url): Optional[dict]
        - _clean_description(description): String
        - _extract_rating(stats): Optional[float]
        - _extract_basic_fields(item): dict
        + extract_game_info(game_data, fallback_bgg_url): dict
    }

    class CSVService {
        - db_service: DatabaseService
        - required_columns: list
        + process_csv_upload(file, contributor_email): dict
        + generate_csv_download(games): String
    }

    class VoteService {
        - db_service: DatabaseService
        + vote_on_game(game_id, user_email, vote): dict
        + get_game_votes(game_id, user_email): dict
        - _cutoff_time(): datetime
        - _add_vote(game_id, user_email): dict
        - _remove_vote(game_id, user_email): dict
    }
' }

' package "Pydantic Models" {
    class AuthRequest {
        + email: EmailStr
    }

    class VerifyLinkRequest {
        + token: String
    }

    class SetPINRequest {
        + pin: String
    }

    class LoginWithPINRequest {
        + email: EmailStr
        + pin: String
    }

    class UserUpsert {
        + email: EmailStr
        + username: String
        + is_viewer: bool
        + is_contributor: bool
        + is_admin: bool
        + is_groups_admin: bool
        + game_group_id: Optional~String~
    }

    class GameGroupUpsert {
        + external_id: Optional~String~
        + name: String
        + description: Optional~String~
    }

    class GameGroupMemberRequest {
        + email: EmailStr
    }

    class MagicLinkRequest {
        + email: EmailStr
    }

    class GameGroupImageUpload {
        + image_base64: String
        + content_type: String
    }

    class GameCreate {
        + game_id: Optional~String~
        + title: String
        + owner: String
        + min_players: int
        + max_players: int
        + description: String
        + short_description: String
        + tags: list
        + image_url: String
        + bgg_link: String
        + bgg_rating: float
        + favorited_by: list
    }

    class AddGameByBGGLink {
        + bgg_url: String
        + owner: String
        + use_cached_info: bool
    }

    class VoteRequest {
        + vote: bool
    }

    class GameNightSessionCreate {
        + session_date: datetime
        + location: String
        + games_played: list
        + notes: String
    }

    class GameNightCommentCreate {
        + comment_text: String
        + contributor_name: String
    }
' }

/' Relationships '/
Application --> AuthRouter
Application --> AdminRouter
Application --> GameRouter
Application --> GameNightRouter
Application --> DatabaseService
AuthRouter --> DatabaseService
AuthRouter --> AuthService
AuthRouter --> EmailService
AuthRouter --> AuthDependencies
AdminRouter --> DatabaseService
AdminRouter --> AuthDependencies
GameRouter --> DatabaseService
GameRouter --> AuthDependencies
GameRouter --> BGGScraper
GameRouter --> CSVService
GameRouter --> VoteService
GameNightRouter --> DatabaseService
GameNightRouter --> AuthDependencies
AuthService --> DatabaseService
CSVService --> DatabaseService
VoteService --> DatabaseService
DatabaseService --> DatabaseDefinition
AuthRouter ..> AuthRequest : uses
AuthRouter ..> VerifyLinkRequest : uses
AuthRouter ..> SetPINRequest : uses
AuthRouter ..> LoginWithPINRequest : uses
AdminRouter ..> UserUpsert : uses
AdminRouter ..> GameGroupUpsert : uses
AdminRouter ..> GameGroupMemberRequest : uses
AdminRouter ..> GameGroupImageUpload : uses
AdminRouter ..> MagicLinkRequest : uses
GameRouter ..> GameCreate : uses
GameRouter ..> AddGameByBGGLink : uses
GameRouter ..> VoteRequest : uses
GameNightRouter ..> GameNightSessionCreate : uses
GameNightRouter ..> GameNightCommentCreate : uses
@enduml
```

### Database ERD
The diagram below reflects the database exactly as `backend/db_definition.py` creates it today
(ten tables plus the `games_with_users` and `users_with_authorizations` views). There are **no real foreign keys anywhere** —
every cross-table reference is a dotted "soft link" held in email / UUID columns that the
application joins (and cleans up) in code. Game Groups and Game Night share the same scoping
level, so they sit in one rectangle.

```plantuml
@startuml
title Current ERD - as implemented in backend/db_definition.py

rectangle "Authentication / Authorization" as auth_rect {
    entity "users" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * username : VARCHAR(255) <<UNIQUE>>
        * email : VARCHAR(255) <<UNIQUE>>
        pin_hash : TEXT
        created_at : TIMESTAMPTZ
        updated_at : TIMESTAMPTZ
    }

    entity "auth_links" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * token : VARCHAR(255) <<UNIQUE>>
        * email : VARCHAR(255) <<soft link>>
        created_at : TIMESTAMPTZ
        * expires_at : TIMESTAMPTZ
        used : BOOLEAN
        used_at : TIMESTAMPTZ
        one_time_link : BOOLEAN
    }
}


rectangle "Game Groups & Game Night (scoped per group)" as game_groups_rect {
    entity "game_groups" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * name : VARCHAR(255) <<UNIQUE>>
        description : TEXT
        image : BYTEA
        image_content_type : VARCHAR(64)
        created_at : TIMESTAMPTZ
        updated_at : TIMESTAMPTZ
    }
    ' note right of game_groups
    '     "Default" group is seeded at startup,
    '     with its image seeded from the site logo.
    '     image_content_type doubles as the "has an
    '     image" flag; list endpoints expose only
    '     has_image, never the bytes.
    ' end note

    entity "game_group_users" {
        * game_group_external_id : UUID <<PK, soft link>>
        * user_email : VARCHAR(255) <<PK, soft link>>
        --
        authorizations : TEXT <<per-group>>
        created_at : TIMESTAMPTZ
    }
    ' note right of game_group_users
    '     idx: user_email.
    '     authorizations: comma-separated is_viewer /
    '     is_contributor / is_admin / is_groups_admin,
    '     scoped per group;
    '     users_with_authorizations VIEW exposes the
    '     cross-group union for the REST layer / JWT.
    ' end note

    entity "game_votes" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * game_external_id : UUID <<soft link>>
        * game_group_external_id : UUID <<soft link>>
        * user_email : VARCHAR(255) <<soft link>>
        * vote : INTEGER
        created_at : TIMESTAMPTZ
    }
    ' note right of game_votes
    '     UNIQUE idx_game_votes_group_user_game
    '     (game_group_external_id, user_email,
    '     game_external_id)
    '     → one vote per user per game per group.
    ' end note

    entity "game_night_sessions" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * game_group_external_id : UUID <<soft link>>
        * session_date : TIMESTAMPTZ
        location : VARCHAR(500)
        games_played : UUID[] <<soft link>>
        notes : TEXT
        attendees : TEXT[] <<soft link>>
        * logged_by : VARCHAR(255) <<soft link>>
        created_at : TIMESTAMPTZ
        updated_at : TIMESTAMPTZ
    }

    entity "game_night_comments" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * game_group_external_id : UUID <<soft link>>
        * comment_text : TEXT
        * author_email : VARCHAR(255) <<soft link>>
        * display_name : VARCHAR(255)
        created_at : TIMESTAMPTZ
    }
}

rectangle "Game Library (shared, NOT group-scoped)" as games_rect {
    entity "games" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * title : VARCHAR(255)
        * min_players : INTEGER
        * max_players : INTEGER
        description : TEXT
        short_description : VARCHAR(2000)
        tags : TEXT[]
        image_url : VARCHAR(25000)
        bgg_link : VARCHAR(500)
        rules_link : VARCHAR(500)
        bgg_rating : DECIMAL(3,2)
        created_at : TIMESTAMPTZ
        updated_at : TIMESTAMPTZ
    }

    entity "games_users" as games_users {
        * game_external_id : UUID <<PK, soft link>>
        * user_email : VARCHAR(255) <<PK, soft link>>
        * role : VARCHAR(32) <<PK, CHECK owner / contributor / favorite>>
        --
        created_at : TIMESTAMPTZ
    }
    ' note right of games_users
    '     idx: user_email, (game_external_id, role).
    ' end note

    entity "games_json" {
        * external_id : UUID <<PK, uuidv7>>
        --
        * bgg_id : INTEGER <<UNIQUE>>
        * title : VARCHAR(255)
        * json_data : TEXT
        created_at : TIMESTAMPTZ
        updated_at : TIMESTAMPTZ
    }
}
auth_rect-[hidden]-games_rect
games_rect-[hidden]-game_groups_rect

' ---- every edge is a soft link: no FK constraints anywhere ----
users }o....o{ auth_links : "email → auth_links.email"
users }o....o{ games_users : "email → user_email"
users }o....o{ game_group_users : "email → user_email"
users }o....o{ game_votes : "email → user_email"
users }o....o{ game_night_sessions : "email → logged_by"
users }o....o{ game_night_sessions : "email → attendees[]"
users }o....o{ game_night_comments : "email → author_email"
games }o.u..o{ games_users : "external_id → game_external_id"
games }o....o{ game_votes : "external_id → game_external_id"
games ||....o{ game_night_sessions : "external_id → games_played[]"
games_json }o....o| games : "bgg_id / title (BGG identity)"
game_groups }o.r...o{ game_group_users : "external_id → game_group_external_id"
game_groups }o.u...o{ game_votes : "external_id → game_group_external_id"
game_groups }o....o{ game_night_sessions : "external_id → game_group_external_id"
game_groups }o.u...o{ game_night_comments : "external_id → game_group_external_id"

' note bottom of games
'   external_id : UUID (uuidv7) is the sole primary
'   key of every entity table — the legacy
'   id : SERIAL columns were removed by a
'   one-off migration on 2026-12-03
'   (file retired once applied).
'   The two junction tables (games_users,
'   game_group_users) have composite natural PKs and
'   no surrogate key.
' end note
@enduml
```

#### Notes on the current schema
1. **No real FK constraints exist** — every relationship is a soft link on email or UUID columns, and the REST layer deletes dependents in code (`delete_game_dependencies` removes a game's `game_votes` and `games_users` rows before deleting the game).
2. **`games_json` is a raw BGG scrape cache** keyed by `bgg_id`; it is not linked to `games` by a key, only by BGG identity.
3. **`game_groups` / `game_group_users`** hold group membership, and `game_votes`, `game_night_sessions`, `game_night_comments` each carry `game_group_external_id UUID NOT NULL` — a soft link to `game_groups.external_id` (no DEFAULT; the routers always resolve the group, falling back to the seeded "Default" group by name). `game_group_users.authorizations` (moved off `users`) stores the comma-separated `is_viewer` / `is_contributor` / `is_admin` / `is_groups_admin` roles **per group**
(`is_groups_admin` gates game group administration — see `AuthDependencies.require_groups_admin`); the `users_with_authorizations` VIEW exposes the cross-group union as the same comma-separated string the JWT consumes, and writes go to `users` + `game_group_users` (the admin router writes the selected group's row; requests without a group fall back to Default). `game_groups` also carries the group logo (`image BYTEA` + `image_content_type VARCHAR(64)`), so logos ride `pg_dump` backups and need no new volume; the columns are in `create_game_groups_table()` and `seed_default_group_image()` initializes the Default group's logo from `backend/default_group_logo.png` when it has none.
4. **`games_users` holds every game↔user association** — one row per (game, user, role) with role `owner` / `contributor` / `favorite` (`CHECK chk_games_users_role`); `games` itself has no user columns. The `games_with_users` VIEW exposes the API shape (`g.*` + scalar `owner`, `contributors TEXT[]`, `favorited_by TEXT[]`, scalar `contributor_email`) and adds `owner_email` (the owner resolved to a real email via `users`, since `games_users` historically stores usernames with case drift) so the group-scoped library filter (`GET /api/v1/game?game_group_id=...` → `owner_email IN <group member emails>`) can match membership; reads (grid, search, CSV) go through the view, writes go to `games` + `games_users` via `replace_games_users_role` / `add_games_users_contributor`.
5. **`game_votes` uniqueness is enforced** by `idx_game_votes_group_user_game UNIQUE(game_group_external_id, user_email, game_external_id)`; `vote_service._add_vote` upserts on that key (refreshing `created_at`) instead of inserting a duplicate.
6. **`games.next_play_vote_count` does not exist** — the Play Next count is computed from `game_votes` at query time.
7. **`users` seeding is env-driven, not hardcoded** (owner TODO 2026-12-06): the accounts live in **`INITIAL_USERS`** in `.env.<environment>` (gitignored; format `email:username:role,role` entries separated by `;`, roles from `is_viewer` / `is_contributor` / `is_admin` / `is_groups_admin`, documented in `.env.example` and passed to the backend by `compose.yml`). `initialize_users_table()` seeds the `users` rows (email + username) and `initialize_game_group_users_table()` seeds their Default-group membership rows carrying exactly those authorizations (including `is_groups_admin` where listed); an unset/empty variable means no user seeding at all. The "Default" `game_groups` row is still seeded by name via `initialize_game_groups_table()`; `auth_links` holds one-time magic-link tokens with `expires_at` / `used` flags, and `users.pin_hash` backs the reusable-link + PIN login path.
8. **All timestamps are `TIMESTAMPTZ`** and `external_id` (`uuidv7()`) is the sole primary key of every entity table; the junction tables (`games_users`, `game_group_users`) use composite natural PKs with no surrogate key.

### Code Review — 2026-12-03 (suggestions pending manual review)
Review findings, not yet approved TODOs. Each `Review:` item below becomes a TODO in the section above once the owner approves it. Findings were verified against the code and (where noted) the live dev database, which is synced from prod.

##### Access control — users can see data outside their groups
Status re-verified 2026-12-04 against the post-PR-#119 code (per-group `group_authorizations` JWT claim + payload-only `AuthDependencies.require_group_*` guards). The cross-group holes are closed: every game-night read enforces `require_group_viewer` on the resolved group (`game_night/router.py:44,66,83,96,108,127`), as do the scoped library read (`game/router.py:65`), the vote read (`:116`), vote/discussion writes (`:126-127`; `game_night/router.py:528-529`), session logging (`:300`, contributor), and session/comment deletes (`:460,:565`, admin). Two findings were fully resolved by that work — the `group-members` PII disclosure and "any viewer can act inside any group" — see the "Refactor the JWT to include the user's group authorizations" entry in the Completed section. The remaining open findings were approved by the owner on 2026-12-04, implemented the same day (branch `feature/group-scoping-validator`), and moved to the **Completed** section below: unscoped `GET /api/v1/game` (now requires `game_group_id`), unscoped `download-csv` (now group-scoped), the vote-read payload (now aggregates-only), and the game-write scoping decision (writes stay global; `DELETE /game` now requires `is_groups_admin`). Note the original fix shape ("one shared group resolver that also asserts membership, admin bypass") was superseded: membership checks are JWT-payload-only at the call sites, with no admin bypass — a global admin who is not a member 403s on that group's routes (owner-accepted; admin-panel endpoints keep the global gates by design).

##### To be done later:
- [ ] Review: **Back-channel wiring by attribute injection**: `Navigation` sets `current_user.update_navigation` from outside (`navigation.py:28`) while the constructor parameter for it (`current_user.py:12,20`) is never passed at the only construction site (`app.py:23`); `App` similarly injects `user_admin.current_user` (`app.py:39`). Pass dependencies through constructors instead.

##### Code smells
- [x] Review: **Three near-duplicate group-id resolvers**: `GameRouter._resolve_group_internal_id` (`game/router.py:387`), `GameNightRouter._resolve_group_internal_id` (`game_night/router.py:142`), `AdminRouter._resolve_game_group` (`admin/router.py:408`). Extract one shared helper. (The membership check this finding originally called for is now handled by the `require_group_*` JWT-payload guards since PR #119; the shared helper is still wanted for id validation.) Resolved 2026-12-04 by the shared `GroupIdValidator` (`backend/group_id_validator.py`) — see the Completed entry.
All six open items in this subsection were approved and implemented on 2026-12-05 (branch `fix/code-smells-batch`). They have been moved to the **Completed** section of the TODOs below, with write-ups of what was done and where.

##### Dead code / migration cruft
All six items in this subsection were approved and implemented on 2026-12-03. They have been moved to the **Completed** section of the TODOs below, with write-ups of what was done and where.

### TODOs
##### Functionality
- [ ] TODO: Add join functionality to database service
##### Security
- [ ] TODO: Ensure post-quantum crypto such as X25519MLKEM768 is used for all cryptography, including JWT signing and magic link generation. The current `HS256` symmetric signing is not post-quantum secure.
    - **Plan (2026-12-05, grounded in the current stack).** Crypto inventory: **TLS** = nginx 1.31.10 + OpenSSL 3.5.9 (`nginx:alpine`, Alpine 3.24.4, verified via apk db) with a Let's Encrypt ECDSA cert; `frontend/nginx.conf` sets no `ssl_ecdh_curve`, and prod currently negotiates plain `X25519` (checked live with `s_client`). **JWT** = PyJWT 2.15.1 `HS256` — encode at `auth_service.py:243`, decode at `auth_dependencies.py:32`, secret from `jwt_config.py`; `JWT_PRIVATE_KEY` in both `.env.dev` and `.env.prod` is 36 chars (GUID-shaped, ~122 bits of entropy). **Magic links** = `secrets.token_urlsafe(32)` (256-bit CSPRNG, `auth_service.py:45-47`), stored **plaintext** in `auth_tokens` and looked up by equality. **PINs** = Argon2id.
    - **Corrected threat model:** Grover only *squares* symmetric security — a 256-bit random HS256 secret and 256-bit magic-link tokens keep ~128-bit quantum security, so those primitives are fine. The real quantum exposure is Shor against *asymmetric* crypto: the TLS key exchange (harvest-now-decrypt-later on session traffic) and the ECDSA certificate. The current *weakness* in HS256 is the 122-bit GUID secret (Grover → ~61 bits), not the algorithm. The plan targets the actual exposure first.
    - **Phase 1 — hybrid PQ TLS key exchange (config-only, do first):** add `ssl_ecdh_curve X25519MLKEM768:X25519:prime256v1;` to both server blocks in `frontend/nginx.conf` — the prod image's OpenSSL 3.5.9 already supports X25519MLKEM768 (added in OpenSSL 3.5), X25519 stays as fallback for older clients, and ML-KEM applies on TLS 1.3 handshakes. `nginx.conf` is baked into the frontend image → `make ENVIRONMENT=<env> build && up`, dev first. Verify with an OpenSSL 3.5+ client or Chrome 124+ (the dev host's OpenSSL 3.0.13 cannot negotiate it): `s_client` should show `Server Temp Key: X25519MLKEM768`.
    - **Phase 2 — JWT signing (owner decision, A now / B optional later):**
        - **A (recommended):** keep HS256 but fix the secret — `get_jwt_secret()` gains an entropy floor (reject < 32 bytes of randomness, so GUID-shaped values fail at startup); regenerate `JWT_PRIVATE_KEY` with `secrets.token_urlsafe(32)` in `.env.dev`/`.env.prod`; bump `JWT_PAYLOAD_VERSION` to force re-login. HS256-with-256-bits is quantum-adequate; this fixes the real weakness.
        - **B (true PQ asymmetric, optional):** ML-DSA-65 (FIPS 204 Dilithium) via the `postquantum` PyPI package registered as a custom PyJWT algorithm — sign with a private key from env, verify with the public key, accept HS256 during a migration window then drop it. Costs: ~2.4 KB signatures bloat every token (tokens ride the `Authorization` header on every request), per-request verify cost, young library — which is why A is the default and B is opt-in.
    - **Phase 3 — magic links (no algorithm change; hardening only):** 256-bit CSPRNG tokens are quantum-adequate (Grover → ~128-bit guessing). Optional hardening: store `sha256(token)` in `auth_tokens` instead of plaintext (hash the presented token to look it up, constant-time compare); the 15-minute expiry makes migration trivial — just let old rows expire.
    - **Phase 4 — certificates (monitor, no action):** the LE ECDSA cert is Shor-vulnerable, but PQ server-auth certs aren't broadly issued yet; track the Let's Encrypt ML-DSA pilot and swap the cert PEMs when available — no code change (nginx just loads the files).
    - **Out of scope / already fine:** Argon2id PIN hashing (symmetric, PQ-adequate); no at-rest encryption changes proposed.
##### Deployment/Configuration
- [ ] TODO: Make options for remote hosting deployment 
##### Code Quality/Maintainability
##### Completed
- [x] TODO: Dead-code review with a focus on DB-migration items (2026-12-09). Resolved on branch `feature/dead-code-db-cleanup`:
    - **Verified alive (no action):** both read-compatibility VIEWs are the production read path — `games_with_users` queried by the library reads (`game/router.py`) and `users_with_authorizations` by the admin user list + JWT creation (`admin/router.py`). All 10 tables are actively queried; `auth_links.used`/`used_at`/`one_time_link` all live; startup `initialize()` is pure idempotent `CREATE … IF NOT EXISTS` with zero ALTERs (the 2026-12-03 cruft removal held); no orphan modules and no unused service methods; every `game_group_id` identifier in code is a UUID-valued local/param, not a legacy column reference.
    - **Dead column removed: `games.last_played_at`** — schema-only leftover from the pre-`game_night_sessions` design (sessions track `games_played`); zero reads/writes in backend, frontend, or tests. Dropped from `create_games_table` (`backend/db_definition.py`) and the ERD; existing databases drop it with the one-off `ALTER TABLE games DROP COLUMN IF EXISTS last_played_at;` (dev applied 2026-12-09; prod at deploy, after `db-backup`).
    - **Stale migration retired: `migrations/2026-12-03-external-ids-only.sql`** — one-off, already applied to dev and prod (dev DBs are prod-synced copies on the new schema), and fresh installs get the schema straight from `db_definition.py`. Deleted (with the now-empty `migrations/` dir); the docstring in `create_game_groups_table` and the ERD note now record the migration as history instead of pointing at the file. The 2026-12-03 Completed entry keeps its original write-up as the record.
- [x] TODO: Upcoming Session Discussion — the post form should toggle visibility like the site's other forms instead of always rendering under the comments. Resolved 2026-12-08 (branch `feature/discussion-form-toggle`) — **frontend only, Log a Play Session pattern; backend POST gate untouched; 178 backend + 272 frontend tests pass**:
    - **Collapsed state** (`frontend/game_night.py` `_render_discussion_post_button`): after the thread loads, contributor-or-above users see only a `#discussion-post-btn` ("Post a Comment") in `#game-night-discussion-form` — the form no longer renders on load. Viewers keep the read-only "Only contributors can post in the discussion." notice (no button).
    - **Expanded state** (`_show_discussion_form` → `_render_discussion_form`): clicking the button swaps the form in (button gone, mirroring how `_show_log_form` hides its trigger). The form gained a `#discussion-cancel-btn` ("Cancel") in its actions row; `_hide_discussion_form` swaps back to the button.
    - **Post success collapses**: `_handle_post_comment` success branch no longer clears the textarea / shows the 3 s "Comment posted!" timer — it just calls `_load_discussion()`, whose completion re-renders the collapsed button and the fresh thread (the posted comment appearing is the feedback, same as the log form hiding on submit). Failures keep the form open with the error in `#discussion-message` as before.
    - **Tests** (`test_game_night.py`): new `test_form_toggles_open_and_closed`, `test_cancel_collapses_without_posting`; success test rewritten as `test_success_collapses_form_and_reloads_thread`; posting/guest setups now click the toggle button before submitting; viewer-notice test also asserts no post button.
    - **Deploy note**: `game_night.py` is baked into the frontend image — needs `make ENVIRONMENT=<env> build && up` (dev already verified via bind mount); browser hard-refresh after deploy.
- [x] TODO: Align the admin UI gates with the backend authorization matrix (surfaced by the backend test suite, 2026-12-07). Resolved 2026-12-08 (branch `feature/admin-ui-matrix-alignment`) — **option 1 as recommended: frontend aligned, backend gates untouched; 178 backend + 270 frontend tests pass**:
    - **Backend matrix (unchanged, by design):** `require_admin` = panel reads + user CRUD (`GET /admin/authorization|vote-history|game-group|user`, `POST /admin/user`, magic link, `DELETE /admin/user/{username}`); `require_groups_admin` = group/catalog mutations (`POST/DELETE /admin/game-group*`, group image, member add/remove, `DELETE /game/{id}`). Neither role satisfies the other; `tests/test_admin_auth_routes_http.py` + `test_game_routes_http.py::TestGameDeleteHttp` keep pinning this.
    - **Navigation** (`frontend/navigation.py`): the `#admin_nav` item and the `#admin` section now open for `is_admin` **OR** `is_groups_admin` (previously `is_admin` only) — a groups-admin-only user can finally reach the panel their mutations work in. Viewers/contributors are still bounced to About.
    - **Game-card Delete** (`frontend/game_card.py`): the Delete button now gates on `is_groups_admin` via `Utils.has_authorization` (exact token membership), computed once as `can_delete_game` and reused in the actions block — it previously checked `is_admin`, which is the wrong role for `DELETE /game/{id}`. (The TODO text suspected substring `in`; on recon `Utils.authorizations_of` returns a list so membership was already exact — the real defect was checking the wrong role.)
    - **Admin panel controls** (`frontend/user_admin.py`): the four user-CRUD buttons in the users table (Add User / Delete Selected / Update Authorizations / Get Login Link — all `require_admin` endpoints) are rendered only for `is_admin`; the membership buttons and group CRUD buttons keep their existing `is_groups_admin` gating. In `load_game_groups`, a non-200 group-list read now also calls `render_group_selector()` so the static group buttons in `index.html` get shown/hidden per role even when the read 403s (previously they kept their raw un-gated markup state).
    - **Known limitation (deliberate):** for a groups-admin-only user the panel opens and group controls are available, but the `is_admin`-only list reads (`GET /admin/game-group`, `/admin/user`) still 403 by design — the selector is empty and the users list shows "Access denied." Via the UI they can therefore reach New Group (works — it's a groups-admin endpoint) but not Edit/Delete Group or member add/remove, which need a group selected from the list they cannot read; relaxing those panel reads to either role was explicitly NOT done (option 2 rejected in the original TODO). The seeded admin holds all four roles, so nothing changes for existing users.
    - **Tests**: `test_navigation.py` — `test_admin_nav_shown_for_either_admin_role` (replaces the exact-is_admin pin), new `test_admin_section_opens_for_groups_admin`; `test_game_card.py` — `test_delete_button_requires_is_groups_admin` flips the old pin (is_admin alone → no Delete; is_groups_admin → Delete); `test_user_admin.py` — new `test_user_crud_buttons_require_is_admin` and `test_non_200_groups_still_gates_static_group_buttons_by_role`; `test_games_grid.py` `FULL_USER` now includes `is_groups_admin` (its card-delete tests need the correct role).
    - **Deploy note**: `navigation.py`, `game_card.py`, `user_admin.py` are baked into the frontend image — deploy needs `make ENVIRONMENT=<env> build && up` (dev first; prod only with explicit approval); browser hard-refresh after deploy.
- [x] TODO: Game Night — fix checkboxes not persisting across refreshes/updates of the Game Night page. Selections should only clear on a full page refresh or when the "Populate from votes" button is pressed. Also add a select all/clear all checkbox in the header. Resolved 2026-12-08 (branch `feature/game-night-checkbox-persistence`) — **frontend only, no backend change; 178 backend + 267 frontend tests pass**:
    - **Persistence** (`frontend/game_night.py`): `GameNight` gained `self._checked_game_ids` (set of game ids ticked in the Requested Games table). The instance is created once at app start (`app.py:35`), so the set survives every in-app rebuild — vote toggles (`on_votes_changed` re-renders the table), section re-shows, opening the log form (`_show_log_form` calls `load()`) — and is naturally cleared only by a full page refresh (new instance). After each `_load_requested_games` rebuild, `_restore_requested_checks()` re-ticks saved rows by `data-game-id` (survives vote reordering) and binds a `change` handler per row (fresh elements each rebuild — no handler accumulation) to keep the set in sync.
    - **Select all/clear all**: static checkbox in the table `<thead>` (`#requested-games-select-all`, `frontend/index.html`); checking ticks every row and fills the set, unchecking clears both. `_sync_select_all()` keeps it checked only when the table has rows and ALL are ticked (empty/failed table → unchecked); bound once via a `_select_all_bound` guard, mirroring the quick-vote pattern.
    - **Populate from Votes** now consumes the selection: after adding the checked rows (or all rows when none are checked, the existing fallback) to the form's selected games, it clears `_checked_game_ids`, unticks the rendered checkboxes, and resets the header checkbox.
    - **Tests**: new `TestRequestedGamesCheckboxPersistence` (9): ticked AND unticked states survive rebuilds, one change handler per row per rebuild, select-all both directions, header auto-sync semantics incl. empty table, one-time binding across `load()`, populate clears and stays cleared after the next rebuild. `frontend_tests/harness.py` `Page.STANDARD` now carries the thead + `#requested-games-select-all`.
    - **Deploy note**: `index.html` and `game_night.py` are baked into the frontend image — after merge, deploy dev first (already verified live via the dev bind mount), prod only with explicit approval.
- [x] TODO: View-only users (`is_viewer`) should not be able to post Upcoming Session Discussion items — posting requires `is_contributor` or above. Reading the thread stays viewer-accessible. Resolved 2026-12-08 (branch `feature/discussion-contributor-gate`) — **178 backend + 258 frontend tests, all passing**:
    - **Backend** (`backend/routers/game_night/router.py`): `POST /api/v1/game-night/discussion` now depends on `require_contributor` instead of `require_viewer` (flat claim: rejects unless `is_contributor` or `is_admin`), and the group check inside `_post_discussion_comment` switched from `require_group_viewer` to `require_group_contributor` (same rule against the `group_authorizations` claim for the resolved group — no other group's contributor role leaks in). `GET …/discussion` stays viewer-gated; the admin-only `DELETE` is untouched. No changes to `auth_dependencies.py` — both dependencies already had exactly the required semantics.
    - **Frontend** (`frontend/game_night.py`): in `_load_discussion`, the post form renders only when `self._has_contributor_or_admin()` (the existing flat helper); view-only users get `<p class='discussion-empty'>Only contributors can post in the discussion.</p>` in `#game-night-discussion-form` instead. The frontend check is cosmetic convenience — the backend group gate is the enforcement.
    - **Consequence for guests**: guest accounts (`GameGroupGuest-*`) are ordinary DB users, so a guest whose only role is `is_viewer` can no longer post — its group role must include `is_contributor` for posting (with its name field) to work. The two guest HTTP tests now mint tokens carrying `is_contributor` flat + group.
    - **Tests**: backend `TestDiscussionHttp` — posting tests moved to `Emails.CONTRIBUTOR` (display name "Contrib User"), new `test_post_comment_requires_contributor` (viewer → 403 "Contributor access required"), `test_post_comment_requires_group_membership` switched to a contributor so the 403 comes from the **group** gate ("this game group"). Frontend `TestDiscussionComments` — new `test_viewer_sees_no_form_only_readonly_notice` (no `#discussion-form`, read-only notice rendered); guest/member form tests grant `authorizations=CONTRIBUTOR` so the form still renders.
    - **Deploy note**: unlike the test-suite PRs this changes served code (backend route + frontend `.py`, both baked into images) — deploy **dev first**, prod only with explicit approval. Because roles are baked into the JWT at login, an existing viewer's token keeps working against the old gates until they log out/in after the deploy.
- [x] TODO: Unit Testing - add unit tests for the frontend components to ensure they render correctly and handle user interactions as expected. Also split the test targets: `make test-backend`, `make test-frontend`, and `make test` running both suites. Resolved 2026-12-07 (branch `feature/frontend-unit-tests`) — **257 tests, all passing**, no production code changed:
    - **Runner** (`Makefile`): the old `test` target became `make test-backend`; new `make test-frontend` (`docker run --rm -v $PWD:/app -w /app gamegroup-dev-backend sh -c "pip install -q -r backend/requirements-dev.txt && python -m pytest frontend_tests -q"` — reuses the dev backend image and `backend/requirements-dev.txt`, mounting the whole repo so the Brython modules import under CPython); `make test` runs both (177 backend + 257 frontend). Nothing is baked into served images, so **no deploy is needed**.
    - **Test double** (`frontend_tests/fake_browser.py`, ~780 lines): a fake `browser` package registered in `sys.modules` before any frontend import. `FakeElement` (attrs/classes/style/textContent/`innerHTML` **parsed** by `HtmlParser` into live queryable children with parent links, `value`/`checked`/`disabled` incl. `select.value` from the `selected` option, bound handlers + `handlers_for`); `FakeDocument` selector engine supporting `.class`, `#id`, `tag`, `[attr]`, `[attr='v']`, `:checked`, `:disabled`, descendant chains and comma groups; `FakeAjax` recording every request (method/url/headers/body incl. `FakeFormData`) with `complete`/`error` fired on demand by the harness; `FakeTimer` (records `set_timeout` ms, `clear_timeout`, `fire_timeouts`); `FakeWindow` (alerts, scripted `confirm`s, event handlers + `dispatchEvent`, `scrollTo` recording, `eval("new FileReader()")` → synchronous `FakeFileReader`, clipboard, `Date` with `set_offset`, `encodeURIComponent`); `FakeStorage`; `FakeEvent`. `frontend_tests/harness.py`: `Harness.setup(page_html)` resets the single fake set **in place** (fixed `Page.STANDARD` skeleton carrying every id the components touch; custom pages per file) so import-time element lookups stay valid; `FakeUser` stands in for `CurrentUser`; helpers `get/all/text/value/set_value/set_checked/fire/click/submit/change/input`, `respond/network_error/request_body_json`, `set_group/set_token/fire_timeouts/make_file`.
    - **Per-module coverage** (11 test files): `test_utils.py`, `test_current_user.py`, `test_auth.py` (magic-link/PIN request state machines), `test_vote_mixin.py`, `test_user_login.py` (bound widgets, remembered email, validation messages, tab toggle, logout, auth badges, guest pin visibility), `test_navigation.py` (hashchange wiring, login/section gating incl. `#admin` redirect, group switcher options/storage/logo/stale-group fallback, group-change persist + section reload, fetch-failure retry, guest redirect), `test_game_card.py` (pure renderer: required-key `KeyError`s, image/player-count/rating formatting, BGG + rulespal links, auth-gated buttons, favorite JSON), `test_games_grid.py` (URL builder, load + live vote-count enrichment, empty/non-200 paths, 1 s search debounce with timer clearing, sort rows, pagination shapes incl. ellipsis window, card flip, delete confirm flow, favorite round trip), `test_games_library.py` (three contributor forms: show/hide toggles, validation chains, manual/BGG/CSV request state machines incl. FormData upload with no Content-Type), `test_game_library_updater.py` (filtered + group-scoped fetch URL, per-game POST chain with exactly total−1 × 10000 ms gaps and direct last-game call, `use_cached_info` checkbox, success/failure result renders), `test_user_admin.py` (65 tests: constructor state, auth gating, group-scoped vs global `load_users` + chained vote history, table rendering, select-all/indeterminate, add-user form, auth-update `done == total` aggregation, bulk delete, magic-link panel + clipboard + 2000 ms timer, group selector fallback chain, group create/edit incl. name/size/type validation, logo round trip `FileReader` → base64 → `POST …/game-group/{id}/image` → `group-image-updated` window event, Default-group delete guard, add-existing-user incl. 201, `remove_selected_from_group`), `test_game_night.py` (54 tests: the six load GETs with/without group, date seams `_utc_string_to_local`/`_local_input_to_utc_iso`/`_next_tuesday_6pm`, requested-games rows, quick-vote one-time binding vs re-bound `#log-a-play-btn`, game-picker filter, hidden `#games-played-data` round trip, submit payload + 201 + 4000 ms timer, session cards/delete/pagination, discussion comments).
    - Out of scope: `frontend/app.py` (module-level `App()`/`AuthTokenWatcher()` instantiation at import — unit-testing it needs a refactor) and the `frontend/auth/action/` verify-link page.
    - Style: no-unbound-functions respected — all machinery is classes, tests are `Test*` classes with `setup_method` (no fixtures), module-level constants only.
    - **Quirks pinned by the tests (nothing fixed — candidates for future TODOs)**: `game_card.py` compares `repr(email)` (quoted string) against `favorited_by`, so a user who HAS favorited a game still renders `Favorite 🤍` on a fresh card; `games_grid.render_pagination` binds `.pagination-btn` via a global `document.select`, so top-container buttons get the click handler twice when the bottom container renders; authorization checks are exact-token membership everywhere frontend-side (`is_groups_admin` alone renders no delete button and no admin nav — the frontend half of the matrix TODO above); guest detection substring `"gamegroupguest"` is case-sensitive in `navigation.py`/`user_login.py`; non-numeric player counts in `games_library.py` raise an uncaught `ValueError`; CSV upload schedules the 3 s auto-hide for any 200 even with row errors; `user_admin.py` — update-form pre-check splits `authorizations` on `","` without strip, `load_game_groups` non-200 still calls `load_users()`, logo upload reads `group_id` (a create with no current group posts to `/game-group/None/image`), `remove_selected_from_group` never parses `detail`, `delete_selected_users` interpolates usernames raw into the URL, the empty-selection update-auth error uses `window.alert`, and session/comment/user deletes have no `confirm()` gate; `#log-a-play-btn` accumulates one click handler per `GameNight.load()`; empty library early-returns skip the scroll-to-top.
- [x] TODO: Unit Testing - add unit tests for the backend services and routers to ensure proper functionality and prevent regressions. Resolved 2026-12-07 (branch `feature/backend-unit-tests`) — **177 tests, all passing**, no production code changed:
    - **Runner**: new `make test` target (`Makefile`) — `docker run --rm -v $PWD/backend:/app -w /app gamegroup-dev-backend sh -c "pip install -q -r requirements-dev.txt && python -m pytest tests -q"` (same image as dev, deps from new `backend/requirements-dev.txt`: `pytest==8.3.4`, `httpx>=0.24,<0.28`; nothing added to the runtime image, so **no deploy is needed** — tests/Makefile aren't served).
    - **Test double** (`backend/tests/harness.py`): `FakeDatabaseService` implements the real `DatabaseService` surface — `read_table` (filter ops `= != IN > >= < <= IS NULL IS NOT NULL ILIKE`, search, sort with None-last, offset/limit, column projection, `count_only`), `upsert_records` (key-field match, insert-vs-update, `exclude_none=True`), `delete_records` (str-or-dict, real error strings), plus `get_connection`/`initialize_database` for the raw-SQL routes. Endpoints that run their own SQL (`requested-games`, `vote-counts`, `voters`, session/comment delete, group image) consume canned result sets from `fake.queue_sql(...)` — one result set per `cursor.execute()`, FIFO. `Dataset.build` seeds 2 groups, 6 users, memberships, 2 games (with `Decimal` `bgg_rating`), 3 votes, a session, a comment, and the `users_with_authorizations` view. `TokenFactory.mint` mints real HS256 tokens with the exact login claim shape (`authorizations`, `group_authorizations`, `token_version`). `Harness` patches the four live handler instances' `DatabaseService` methods (game_night's live handler is `_router_instance` in the package `__init__`, not `router.py`'s `_handler`) and swaps the auth handler's `email_service` for a `RecordingEmailService`. `TestClient(main.app)` **without** `with` — starlette 0.27 skips lifespan, so no real DB init.
    - **Unit modules**: `test_request_helpers.py` (Decimal→float rows), `test_escaping_jwt.py` (wire escaping incl. `quote=True` entities, dict keys untouched, `render()`; `JWTConfig` secret handling incl. placeholder rejection; every `AuthDependencies` gate — coarse gates are payload-only and `require_admin`/`require_viewer` deliberately do **not** accept `is_groups_admin`), `test_auth_service.py` (magic-link store/verify/reuse/24h-retire — note `store_auth_token` never writes `used`, the DB column default makes a fresh link usable; JWT claim shape per group), `test_vote_service.py`, `test_group_id_validator.py` (404 junk/unknown, Default fallback, 500 missing-Default), `test_csv_service.py` (upload validation, per-row error tolerance, download header order — export leads with `external_id`).
    - **HTTP modules** (real routes, real gates, wire assertions): `test_game_routes_http.py` (401/400/404/403 gates incl. per-group scoping, list shape + Decimal→float on the wire, HTML escaping, search/pagination/`filter_criteria` 400, upsert create/update/junction-only-favorite/422, vote add→409-duplicate→remove cycle incl. `response_model_exclude_none`, catalog delete gated on **is_groups_admin**), `test_game_night_routes_http.py` (session list enrichment + create member validation, next-play vote endpoints via `queue_sql`, session/comment delete with the group gate fed from the row's own group, guest display names), `test_admin_auth_routes_http.py` (admin gate matrix incl. groups_admin≠admin, vote history, group CRUD incl. rename-409 and delete-guard 409s, logo upload validation order — MIME allowlist 415 → base64 400 → empty 400 → 5 MB 413 → magic-byte mismatch 400, membership add/remove 201/409/404, user upsert group-scoped authorizations CSV, magic-link, PIN set/verify flow, public group-image endpoint).
    - Style: follows the no-unbound-functions rule — `conftest.py` has zero functions (sets `JWT_PRIVATE_KEY`/email env **before** backend imports, since `EmailService`/`JWTConfig` raise at import), all machinery is classes, tests are `Test*` classes with `setup_method` (no fixtures).
    - Gotchas caught while writing: package `__init__` attribute shadowing means `import routers.auth.router as x` returns the APIRouter, not the module (harness uses `importlib.import_module`); the fake can't apply raw `DELETE`/`UPDATE` SQL — for those routes the observable effects are the `queue_sql` result sets and `fake.commits`; a query-param search must match seeded titles as substrings (`El Dorado` has a space).
- [x] TODO: No unbound (module-level) functions — every function must be a method on a class; create a class with the needed methods and convert (owner policy 2026-12-07, recorded as the **Code style policy** section in `CLAUDE.md`). Resolved 2026-12-07 (branch `feature/response-models`) — converted every module-level function in the codebase:
    - `backend/routers/request_helpers.py` → `RequestHelpers` class with instance methods `rows_decimals_to_float` / `extract_base_url`; all four router classes (`GameRouter`, `AuthRouter`, `GameNightRouter`, `AdminRouter`) hold `self.request_helpers = RequestHelpers()` and call through it.
    - `backend/jwt_config.py` → `JWTConfig` class with `get_jwt_secret()` (constants `JWT_PAYLOAD_VERSION`/`_PLACEHOLDER_SECRETS` stay module-level — the policy covers functions); callers `backend/auth_dependencies.py` and `backend/routers/auth/auth_service.py` use `JWTConfig().get_jwt_secret()`.
    - `backend/escaping_response.py` → `escape_strings` moved onto `EscapingJSONResponse` as a method; recursion and `render()` go through `self.escape_strings`.
    - `frontend/utils.py` → `Utils` class (`rulespal_url`, `show_inline_notification`, `authorizations_of`, `has_authorization`, `group_suffix`); `GamesGrid`, `GameNight`, `GameCard`, `Navigation`, `UserAdmin`, `GameLibraryUpdater` set `self.utils = Utils()` in `__init__` and all call sites go through it; `VoteMixin._group_suffix` requires `self.utils` from its subclasses (documented in its docstring, both subclasses comply).
    - `frontend/app.py` → `AuthTokenWatcher` class (constructor starts the 5-second `timer.set_interval`; `_check_auth_token` is a method), replacing the module-level `_check_auth_token` function and its `_previous_auth_token`/`_poll_interval` globals.
    - Verified: zero module-level `def` remain (grep of backend+frontend), every changed file byte-compiles, ruff on the changed backend files is byte-identical to `main` and the frontend is back to its 2 pre-existing baseline errors (a transient unused `Utils` import in `vote_mixin.py` was removed), dev smoke: `GET /game` and `GET /game-night/requested-games` still return `bgg_rating` as float, `/auth/me` 200 (JWT mint/verify through `JWTConfig`), vote add/remove 200, headless-Chrome boot with a clean console.
- [x] TODO: Routers need to use response models and proper status codes instead of just returning dicts with messages and 200 status. Resolved 2026-12-07 (branch `feature/response-models`):
    - **Response models**: every JSON route in all four routers now declares `response_model=` (the CSV `StreamingResponse` download and the raw-`Response` group-logo endpoint deliberately have none). Models live with their router in `backend/routers/{game,auth,game_night,admin}/models.py`: game — `GameListResponse`, `GameUpsertResponse`, `AddGameByBGGResponse`, `CSVUploadResponse`, `GameDeleteResponse`, `VoteStatusResponse`, `VoteToggleResponse`; auth — `MessageResponse`, `CurrentUserResponse`, `GameGroupSummary`, `UserGameGroupsResponse`, `VerifyLinkResponse`; game_night — `GameNightSessionListResponse`, `SessionCreateResponse`/`SessionDeleteResponse`, `RequestedGamesResponse`, `VoteCountsResponse`, `VotersResponse`, `GroupMemberItem`/`GroupMembersResponse`, `DiscussionCommentsResponse`, `CommentCreateResponse`/`CommentDeleteResponse`; admin — `AuthorizationListResponse`, `VoteHistoryWeek`/`VoteHistoryGameItem`/`VoteHistoryResponse`, `GameGroupAdminItem`/`GameGroupListResponse`, `GroupUpsertResponse`, `GroupImageUploadResponse`, `GroupDeleteResponse`, `GroupUserListResponse`, `GroupMemberAddResponse`/`GroupMemberRemoveResponse`, `UserListResponse`, `UserUpsertResponse`, `MagicLinkResponse`, `UserDeleteResponse`. `/openapi.json` now documents every response schema (previously none).
    - **Status codes**: three unambiguous creates now return **201** — `POST /api/v1/game-night`, `POST /api/v1/game-night/discussion`, `POST /api/v1/admin/game-group/{id}/user`. Duplicate vote: **404→409** — new `DuplicateVoteError(ValueError)` in `game/vote_service.py` (subclassing `ValueError` keeps existing catches working) is mapped to 409 in the router. Re-adding an existing member: 200-with-message dict → **409** with a `detail`. Deliberately kept at 200, with code comments: upsert-semantics POSTs (`/game`, `/admin/game-group`, `/admin/user`, the BGG-link add, vote toggles, auth actions), DELETEs that return a message body, the CSV import's partial-success 200 with its `errors` list, and `request-link` (identical 200 for unknown emails — anti-enumeration).
    - **Typed vs raw rows**: DB-view rows (`games_with_users`, `users_with_authorizations`, session rows) stay `List[Dict[str, Any]]` — the games list shape follows the dynamic `columns` query param (a strict model would silently drop requested columns) and psycopg2 returns uuid/Decimal/datetime objects inside rows; fixed-shape rows are strictly typed. **Gotcha 1: pydantic 2.5.0 rejects `uuid.UUID` objects for `str` fields and for dict keys** (jsonable_encoder used to stringify them on the wire), so every model-validated id is `str()`-wrapped at the return site (group `external_id` loops in auth/admin lists, `vote_counts` keys, `game_id`/`user_id`/`group_id`/`session_id`/`comment_id`/`vote_id` returns) — wire output byte-identical to before. `POST /game/{id}/vote` uses `response_model_exclude_none=True` so the remove branch omits `vote_id` exactly as before. **Gotcha 2 (caught by the owner in dev): pydantic v2 serializes `Decimal` inside `Any`-typed fields as a JSON *string*** — the old untyped `jsonable_encoder` path emitted a float — so `bgg_rating` reached the frontend as `"5.38"` and `game_card.py`'s `{bgg_rating:.1f}` raised `ValueError: Unknown format code 'f'`. Fixed with the `RequestHelpers.rows_decimals_to_float()` helper (`backend/routers/request_helpers.py`) applied to the two row-returning endpoints (`GET /game`, `GET /game-night/requested-games`); `bgg_rating` is the only DECIMAL column. Both endpoints re-verified returning floats on the wire.
    - **Frontend**: the three create gates (`game_night.py` session save and comment post, `user_admin.py` add-member) accept `(200, 201)` for rollout safety; the member-add 409 falls into the existing `detail` branch. The two error paths that embedded raw `req.text` in notifications (`user_admin.py` bulk user delete, `games_grid.py` favorite toggle) now parse `detail`. All other gates were verified unaffected (nothing frontend-side reads `"message"`; hard-coded 401/403/404 branches keep their codes).
    - Verified on dev (bind mount + `--reload`): `py_compile` clean; ruff unchanged from baseline (2 pre-existing frontend, 1 pre-existing backend errors); nginx smoke test — all GET routes 200 with the new shapes (stringified `game_id`/`external_id`/vote-count keys), session+comment create→delete round-trips 201→200 (cleaned up), duplicate vote 409, already-a-member 409, game/group/user upsert no-ops 200 with `game_id`/`group_id`/`user_id`; headless-Chrome boot clean (zero console errors; `app.py` imports all three edited frontend modules at startup). Prod deploy needs `make ENVIRONMENT=prod db-backup` then `build && up` (backend and frontend `.py` are baked into the images).
- [x] TODO: Move initial user seeding to a .env file or a separate script to avoid hardcoding sensitive information in the codebase. Resolved 2026-12-06 (branch `feature/seed-users-env`) — chose the **.env** route over a separate script: it matches the existing config pattern (`JWT_PRIVATE_KEY`, `CONTACT_EMAIL`), keeps the startup seeding idempotent, and keeps fresh-install admin bootstrap automatic:
    - `backend/db_definition.py`: the hardcoded account (`users` row + full-authorization Default-group membership) is gone. `initialize_users_table()` and `initialize_game_group_users_table()` now seed from the **`INITIAL_USERS`** env var via the new `_parse_initial_users()` helper — entries `email:username:role,role` separated by `;`; role names outside `_SEEDABLE_AUTHORIZATIONS` (`is_viewer` / `is_contributor` / `is_admin` / `is_groups_admin`) are dropped with a warning, malformed entries are skipped with a warning, and unset/empty skips seeding entirely (logged). The authorizations string keeps the comma-joined form the DB/JWT consume, and membership authorizations are still rewritten on every startup (same semantics as before, now env-sourced).
    - `compose.yml`: backend environment gains `INITIAL_USERS: ${INITIAL_USERS:-}`; format documented in `.env.example`. The real value (owner account + full roles) was added only to the gitignored `.env.dev` / `.env.prod` (local-only files).
    - Docs: ERD note 7 rewritten — it still described "three default accounts" hardcoded in `Initialize_users_table()` and named the personal email — now describes the env-driven seeding with snake_case method names; the `DatabaseDefinition` class diagram's stale PascalCase method names (left from the 2026-12-05 rename) fixed and `_parse_initial_users()` added.
    - Verified on dev: backend container recreated with the new env; startup logs show `Initialized 1 users successfully` and `Initialized 1 game group memberships successfully` with no warnings; grep for the old hardcoded email across `backend/` is empty; backend ruff unchanged (1 pre-existing RUF013 in `group_id_validator.py`, not a touched file). Prod deploy needs `make ENVIRONMENT=prod build && up` (backend `.py` baked into the image; the compose/env change needs a recreate) — and `.env.prod` already carries the value on the deploy host.
- [x] TODO: New feature for a quick vote selection and button just below the Requested Games header on the Game Night screen. It should be a simple dropdown that contains all the games visible in the game library (scoped to the current group) and a vote toggle button. Resolved 2026-12-06 (branch `feature/quick-vote-dropdown`):
    - `frontend/index.html`: new `#quick-vote-row` directly under the Requested Games `<h3>` — label, `#quick-vote-select` dropdown, and `#quick-vote-btn` reusing the existing `game-card-next-play-vote-btn` styling (incl. the green `voted` state).
    - `frontend/game_night.py`: the dropdown is fed from the **existing** group-scoped library fetch (`_load_all_games_for_dropdown` → `GET /api/v1/game?limit=1000&offset=0&game_group_id=…` — exactly the games visible in the current group's library, member-filtered), sorted by title (`_render_quick_vote_select`). Selecting a game (`_handle_quick_vote_change`) stamps the button's `data-game-id` and shows the game's live vote state via `GET /game/{id}/vote` (`_refresh_quick_vote_state`, success path reuses `VoteMixin._update_vote_button`); the button click delegates to `VoteMixin.toggle_vote` — the same status-fetch → toggle-POST → refresh flow as the library/requested-games vote buttons — and the `on_votes_changed` hook (fired by both the quick-vote button and the row-item buttons) now refreshes the voters line **and reloads the requested-games table**, so counts and ordering track every vote (owner request mid-PR; checked checkboxes in the table are cleared by that reload). The row is hidden unless `is_contributor`/`is_admin`, matching vote-button gating elsewhere. `load()` re-runs whenever the section is shown or the log form opens, so the change/click handlers bind once via a `_quick_vote_bound` flag (static widgets, unlike the innerHTML-rebuilt table rows), and `_reset_quick_vote_button` re-disables/re-labels the button whenever the dropdown options are rebuilt.
    - `frontend/main.css`: `.quick-vote-row` flex styles placed next to the (unique) requested-games styles near the end of the file so they win the cascade over the file's legacy duplicate blocks; the disabled button gets `pointer-events: none` so the red hover state cannot show.
    - Rename (owner request, same branch): vote button text **"Play Next" → "Vote +/-"** in all UI text — `game_card.py` (library cards), `game_night.py` (requested-games cells + quick-vote labels), `vote_mixin.py` (`_update_vote_button`), `index.html` (quick-vote button). Historical doc/completed-TODO wording left as written.
    - Verified on dev: `py_compile` clean, ruff unchanged from baseline (2 pre-existing errors); headless-Chrome boot of `/#game-night` fetched `game_night.py`/`vote_mixin.py`/`game_card.py` (all 200) with zero console errors and the quick-vote markup in the DOM. No backend change — the dropdown and toggle use the already-proven library-read and vote endpoints. Logged-in click-through left for the user in dev (hard-refresh; dev serves via bind mount). Prod deploy needs `make ENVIRONMENT=prod build && up` (frontend `.py`, `index.html`, and CSS are baked into the image).
- [x] Review: **`GameNightRouter.vote_counts_by_game` is public but only used internally; `_get_vote_cutoff`/`_get_comment_cutoff` call the fully-enriched `_get_game_night_sessions` just to read one date (N+1)**. Resolved 2026-12-05 (branch `fix/code-smells-batch`):
    - `backend/routers/game_night/router.py`: `vote_counts_by_game` renamed `_vote_counts_by_game` (definition + both internal call sites; grep confirms no other backend/frontend references).
    - New `_latest_session_column(column, game_group_id)` helper: one minimal `read_table` on `game_night_sessions` selecting only the needed column (`created_at` for the vote cutoff, `session_date` for the comment cutoff), group-filtered, `session_date DESC LIMIT 1` — the same row `_get_game_night_sessions` returned first. `_get_vote_cutoff`/`_get_comment_cutoff` now use it instead of the fully-enriched read (which ran per-session game-detail queries + username lookups on every requested-games/vote-counts/discussion request). The already-unused `current_user` parameter was left in place; the old path never filtered by it (`_get_game_night_sessions` filters only when `game_group_id is not None`).
    - Verified on the dev DB: with two temporary sessions (older `created_at` on the max-`session_date` row) the new path picks the same row and the cutoff math is identical; an empty group still defaults both cutoffs to 14 days ago; temp rows deleted.
- [x] Review: **`read_table` docstring wrong about parameterization; array-literal builder doesn't escape `,`/`}` inside elements**. Resolved 2026-12-05 (branch `fix/code-smells-batch`):
    - `backend/database_service.py`: the `read_table` docstring now says values are **not** bound as query parameters — they are inlined as base64 `convert_from(decode('<b64>','base64'),'UTF8')` casts (see `_sql_value_expr`); the base64 payload can't escape the string literal (injection-safe) but is not parameterized.
    - New `_pg_array_literal` static helper: every element is double-quoted with `\` and `"` escaped inside, so elements containing `,` `{` `}` or whitespace no longer silently split into or corrupt multiple elements; `_sql_value_expr` calls it.
    - Verified: elements containing commas, braces, quotes, backslashes and whitespace round-tripped correctly through a PostgreSQL array-literal parse.
- [x] Review: **CORS broader than the app needs** (`allow_methods=["*"]` + `allow_headers=["*"]` + `allow_credentials=True`). Resolved 2026-12-05 (branch `fix/code-smells-batch`):
    - `backend/main.py` `_configure_cors`: `allow_credentials=False`, `allow_methods=["GET", "POST", "DELETE"]`, `allow_headers=["Authorization", "Content-Type"]` (docstring updated). Routers use only GET/POST/DELETE (OPTIONS preflight is handled by CORSMiddleware itself); the Brython frontend sets only `Authorization`/`Content-Type`; no `Set-Cookie` anywhere (auth is a Bearer JWT in localStorage, so dropping credentials is safe). `ALLOWED_ORIGINS` env behavior unchanged.
    - Verified: live preflight against dev returns `access-control-allow-methods: GET, POST, DELETE`.
- [x] Review: **Duplicated frontend logic** (`show_notification` ×3, `has_authorization` ×2 + 4 inline re-implementations, `_group_suffix` hand-rolled in 5 places). Resolved 2026-12-05 (branch `fix/code-smells-batch`):
    - `frontend/utils.py` gains shared helpers: `show_inline_notification(element_id, message, message_type, duration)`, `authorizations_of(current_user)`, `has_authorization(current_user, permission)`, `group_suffix(sep="&")` (the `?`-vs-`&` first-param convention now lives in one place).
    - `show_notification`: `games_grid.py` and `user_admin.py` keep one-line delegators to their own message divs (`#games-grid-message` / `#admin-message`); the third copy in `games_library.py` was already gone (verified — no definition remains). `VoteMixin.show_notification`'s `window.alert` fallback kept (different purpose).
    - `has_authorization`: `navigation.py` and `user_admin.py` delegate to the shared helper; the 4 inline re-implementations replaced — `game_night.py`'s `_has_contributor_or_admin` and both inline `is_admin` blocks (session-delete button, discussion-comment delete), and `game_card.py`'s constructor now uses `authorizations_of(self.current_user)`.
    - `_group_suffix`: `VoteMixin._group_suffix` delegates to shared `group_suffix`; the 5 hand-rolled copies replaced (`games_grid.py` ×2, `game_night.py` dropdown fetch, `game_library_updater.py` BGG fetch). The `?game_group_id=` in `user_admin.py`'s vote-history URL intentionally left — it uses the admin-selected `current_group_id`, not the nav-storage group.
- [x] Review: **Very long methods** (`user_admin.load_users` ~178 lines, `games_grid.load_games` ~130 lines with nested callbacks, `navigation.update_navigation` ~114 lines). Resolved 2026-12-05 (branch `fix/code-smells-batch`):
    - `user_admin.load_users` → `_render_users_table(users)` (table HTML, badges, action buttons) + `_bind_users_table_events()` (checkbox + button wiring); `on_complete` reduced to fetch/status handling.
    - `games_grid.load_games` → `_build_games_url(offset)` + `_render_games_page(...)`; the empty-page early return (which skips the scroll) and the vote-counts-then-render ordering preserved exactly.
    - `navigation.update_navigation` → `_update_nav_visibility()` (login/logout links, permission-gated nav items, group switcher) + `_show_section(hash_value)` (hash routing + section loading); the orchestrator keeps the hash read and hide-all-sections. Bodies moved verbatim — pure refactor, no behavior change.
- [x] Review: **Debug leftovers shipped** (inline `from browser import console` + ~12 `console.log` calls on the game-pick path; `print("CurrentUser: ", ...)`). Resolved 2026-12-05 (branch `fix/code-smells-batch`):
    - `frontend/game_night.py`: both inline `from browser import console` imports and all 12 `console.log` calls removed from `_handle_select_change`/`_handle_add_play_game_btn`.
    - `frontend/current_user.py`: `print("CurrentUser: ", ...)` and the adjacent `print("Failed to fetch user info")` removed.
- [x] Review: **Naming**: `Initialize_users_table` / `Initialize_game_groups_table` / `Initialize_game_group_users_table` are PascalCase methods. Resolved 2026-12-05 (branch `fix/code-smells-batch`):
    - `backend/db_definition.py`: all three renamed to snake_case; the 3 call sites in `initialize()` plus docstring/error-message cross-references updated; grep confirms zero remaining `Initialize_*` references.
    - Batch verification (all items above): every touched file passes `python -m py_compile`; `make ruff` unchanged from the main baseline (2 pre-existing errors, `auth.py` F401 + `vote_mixin.py` PIE790); headless-Chrome boot on dev fetched the full module graph including `utils.py`, called `/auth/me`, zero console errors; the dev backend reloaded cleanly with the CORS and router changes.
- [x] TODO: Refactor module-level functions that are service methods in disguise. Resolved 2026-12-05 (branch `refactor/module-level-functions`):
    - Backend: `backend/routers/game/helpers.py` deleted; its five free functions became methods of a new `GameDataService` class (`backend/routers/game/game_service.py`) whose constructor takes the `DatabaseService` — matching the sibling `CSVService`/`VoteService` pattern. `upsert_game_to_db` renamed `upsert_game` (the `_to_db` suffix is redundant on a service method); `_games_users_rows` stays private. `GameRouter.__init__` builds `self.game_service` and injects it into `CSVService(db_service, game_service)`; all 8 router call sites and the 2 CSV call sites updated. Bodies unchanged (still raise `HTTPException`, matching codebase style) — pure refactor, no behavior/API/DB change.
    - Frontend: new `frontend/utils.py` holds public `rulespal_url(title)` (was private `_rulespal_url` in `game_card.py` imported across modules by `game_night.py`); both now `from utils import rulespal_url`. `_utc_string_to_local`/`_local_input_to_utc_iso` moved into `GameNight` as `@staticmethod`s (its only user). `extract_base_url` (`backend/routers/request_helpers.py`) left as a module-level pure function, per the review's own note.
    - Verified: ruff adds no new errors (routers/game 113→107; the 2 frontend errors are pre-existing in untouched `auth.py`/`vote_mixin.py`); headless-Chrome boot on dev (with `boot.js` temporarily calling `brython({indexeddb:false})` — reverted after) fetched every module including `utils.py` right after `game_night.py`, called `/api/v1/auth/me`, and logged zero console errors. Prod needs `make ENVIRONMENT=prod build && up` (frontend `.py` and backend are baked into images).
- [x] TODO: Fix the contact email link in the footer (`mailto:contact@gamegroup.com` we don't own → `mailto:gamegroup-contact@marklesh.com`) and make it configurable in the .env / config instead of hard-coded. Resolved 2026-12-04 (branch `fix/contact-email-config`):
    - `frontend/index.html:224` now hard-codes the correct default `mailto:gamegroup-contact@marklesh.com` (works even with JS off or if the rewrite below is removed).
    - Configurable via **`CONTACT_EMAIL`** in `.env.<environment>`: `compose.yml` passes it into the frontend nginx container (default = the same address), and `frontend/nginx.conf` adds a `sub_filter` — the nginx conf is already envsubst-templated at container start (`${HTTP_PORT}` etc.), so the filter swaps the footer mailto in served `text/html` for the configured address. Changing the address later is a `.env` edit + `make ENVIRONMENT=<env> up` (container recreate, **no image rebuild**). Caveat: the `sub_filter` search string must stay in sync with the footer link in `index.html`; if they drift the filter no-ops and the hard-coded default is served.
    - `CONTACT_EMAIL` added to `.env.example`, `.env.dev`, `.env.prod` (the latter two are gitignored, local-only).
    - Verified on dev: with `CONTACT_EMAIL=dev-substitution-test@marklesh.com` the served footer showed the test address (proving the substitution end-to-end), then with the real value the footer shows `gamegroup-contact@marklesh.com`; index returns 200. Prod deploy pending (nginx.conf change requires `make ENVIRONMENT=prod build`).
- [x] TODO: Look at bug where auth emails appear to be sent twice. Resolved 2026-12-04: the backend was never at fault — the **frontend booted Brython twice**, so `app.py` ran twice, every event handler was bound twice, and each login click POSTed `request-link` twice (the backend correctly sent one email per request). Root cause: commit `6bb6a52` (2026-11-30, CSP hardening) replaced the inline `<body onload="brython()">` with `frontend/boot.js` adding a window-`load` listener that calls `brython()`. But Brython 3.14.3 also auto-boots itself: on DOMContentLoaded (a **window**-level listener) it sees `document.body.onload` unset and installs `body.onload = brython()`. Its internal `status.brython_called` flag only guards observer setup — `run_scripts()` executes on **every** call — so the auto-boot plus boot.js's listener ran `app.py` twice. (With the old inline onload, Brython wrapped it and skipped its own call, which is why the bug is a regression.) Evidence: prod `auth_links` rows duplicated 10–25 ms apart only from Dec 2 on, and nginx showed exactly two `GET /app.py?ts` + two `GET /auth/me` per page load.
    - Fix in `frontend/boot.js`: register a window-`DOMContentLoaded` listener (runs *after* Brython's, since boot.js loads after `brython.min.js` and same-target listeners fire in registration order) that clears the `body.onload` hook Brython installed, then keep the single explicit `brython()` call on window `load`. Wrapping `window.brython` in a once-guard does **not** work — Brython's auto-boot calls its closure-local `brython`, not the global.
    - Verified on dev (headless Chrome + nginx log counts, with Brython's `indexeddb` page option disabled to make the task queue deterministic): fixed boot.js → exactly **1** `GET /app.py` and **1** `GET /auth/me` per load; old buggy shape (control, same flag) → **2** and **2**. The `verify-link` page (which also loads `boot.js`, Brython 3.12.0) now issues a single `POST /api/v1/auth/action/verify-link` per load. Note: `boot.js` is bind-mounted on dev (live on refresh) but baked into the prod frontend image — prod needs `make ENVIRONMENT=prod build && up`.
- [x] TODO: Frontend should detect a stale JWT that lacks the `group_authorizations` claim and force logout/re-login instead of surfacing 403s. Tokens minted before the per-group authorizations change (PR #119) carry no claim, so every group-scoped call (game-night, votes, group-scoped library) 403s with no hint that logging out and back in is the fix — this bit marklesh on dev right after the change went live. Resolved 2026-12-04 with a JWT payload **version** (owner direction) instead of client-side claim detection: a `token_version` claim baked at login drives the logout/re-login flow, and a token with no version claim at all is treated as stale the same way.
    - `backend/jwt_config.py`: new `JWT_PAYLOAD_VERSION = 1` constant (single source of truth; bump it whenever the claim schema changes to retire every older token). `AuthService.create_jwt` (`backend/routers/auth/auth_service.py`) now bakes `token_version` into every payload.
    - `AuthDependencies.verify_jwt_token` (`backend/auth_dependencies.py`) — the single decode point — rejects any token whose `token_version` is missing or not equal to `JWT_PAYLOAD_VERSION` with **401** "Token is outdated; please log out and log back in". This replaces the confusing 403s on group-scoped routes (the version gate runs before any group guard), and `/auth/me` 401s at startup, which the existing `current_user.py` non-200 handling already turns into "clear `auth_token` + show login view" — no frontend change needed.
    - Verified on dev with minted JWTs: pre-119 token (no version, no group claim) → 401; post-119 token (group claim, no version) → 401; current token (`token_version: 1`) → 200 on `/auth/me` and on `GET /game?game_group_id=Tuesday` for a real member; future version (2) → 401; same member's token with the version claim stripped → 401 instead of the old 403. `create_jwt` output confirmed to carry `token_version: 1`.
- [x] TODO: Consolidate the three duplicated game-group id resolvers into a new `backend/group_id_validator.py` module containing a `GroupIdValidator` class (constructor takes the `DatabaseService`; no unbound module-level functions) with methods named for what they actually do now that ids are external-only — `validate_group_id(game_group_id)` (UUID-format check → 404 on junk instead of a `::UUID` cast error 500; existence check → 404 before writes create dangling `game_group_external_id` soft links; returns the validated GUID7 string) and `validate_group_id_or_default(game_group_id)` (same, falling back to the seeded Default group by name for the optional-`game_group_id` endpoints). Replace `GameRouter._resolve_group_external_id`, `GameNightRouter._resolve_group_external_id`, and `AdminRouter._resolve_game_group` (the admin variant also returns the `external_id`/`name` row for the delete/image/member endpoints — give it a `validate_group`-style method returning the row) with calls to the shared class; the "resolve" naming is a leftover from the retired integer-translation step and should not survive the move. Approved 2026-12-04 as the shared foundation for the Security scoping TODOs above (library read, CSV export, and the existing vote read/write call sites); `GET /game` and `download-csv` use `validate_group_id` (required param, no Default fallback).
    - Implemented `backend/group_id_validator.py`: `GroupIdValidator(db_service)` with `validate_group_id` (UUID-format check → 404 on junk; existence check → 404; returns the GUID7 string), `validate_group_id_or_default` (Default-group-by-name fallback; 500 if the seeded Default row is missing), and `validate_group` (returns the `external_id`/`name` row for the admin delete/image/member endpoints). The validator only validates the id — membership stays with the `require_group_*` JWT-payload guards at the call sites (stated in the module docstring).
    - Call sites replaced: `GameRouter._resolve_group_external_id` deleted (vote get/post → `validate_group_id_or_default`; library read and CSV export → `validate_group_id`), `GameNightRouter._resolve_group_external_id` deleted (8 call sites → `validate_group_id_or_default`), `AdminRouter._resolve_game_group` deleted (7 call sites → `validate_group`). Now-unused `import uuid` removed from the game and admin routers.
    - Verified on dev: junk group id → 404 (previously a `::UUID` cast-error 500), valid-but-unknown UUID → 404, game-night and admin group reads still 200.
- [x] TODO: Make `game_group_id` required on `GET /api/v1/game` (owner decision 2026-12-04) — the group check in `backend/routers/game/router.py:61-65` only runs when `?game_group_id=` is supplied, and `_get_games` (`:136-148`) applies the member filter only when scoped, so an unscoped call still returns the entire cross-group library to any viewer. Fix: 400 when the parameter is missing, then resolve + `require_group_viewer` on every call — no Default-group fallback for this endpoint; the library read always names a group. Frontend impact: `games_grid.py:180-182` already sends the nav-selected group, but `game_library_updater.py:167` (bulk BGG import) and `game_night.py:359` (session-form game multi-select) send no group and must start sending `storage["game_group_id"]`. Pairs with the `GroupIdValidator` TODO under Code Quality (use `validate_group_id`, not the Default-fallback variant).
    - `get_games` (`backend/routers/game/router.py`) now raises 400 when `game_group_id` is missing, then `validate_group_id` (404 on junk/unknown) + `require_group_viewer` (403) on every call — no Default-group fallback; `_get_games` always applies the member-email filter.
    - Frontend: `game_library_updater.py` (bulk BGG refresh) and `game_night.py` (session-form game picker) now append `&game_group_id=` from `storage["game_group_id"]` (the nav-selected group); `games_grid.py` already sent it.
    - Verified on dev with minted JWTs: no param → 400; junk id → 404; member → 200 scoped (Tuesday 115 games vs Super Sunday 100); non-member (dlesh vs Super Sunday and Default) → 403.
- [x] TODO: Scope `GET /api/v1/game/download-csv` by game group — the endpoint (`backend/routers/game/router.py:92-97`) takes no `game_group_id` at all and `_download_games_csv` (`:352-361`) reads `games_with_users` with no filter, so any viewer can export every group's whole library. Fix (consistent with the required-param decision above): require `?game_group_id=`, resolve + `require_group_viewer`, and reuse the member-email filter from `_get_games`. Backend-only change: the frontend has no export caller (the UI wires CSV *upload* only, `index.html:118-122`). Update the FastAPI Routes section entry when done.
    - `download_games_csv` now requires `?game_group_id=` (400 when missing), validates via `validate_group_id` (404) and enforces `require_group_viewer` (403); `_download_games_csv` reads the group's member emails from `game_group_users` and filters `games_with_users` by `owner_email IN <members>` (no members → no rows), mirroring `_get_games`. Backend-only as predicted — no frontend export caller existed.
    - Verified on dev: 400 (no param), 403 (non-member), 200 (members); CSV record counts match the scoped library counts exactly (Tuesday 115, Super Sunday 100).
- [x] TODO: Raise the game-delete gate to groups-admin (owner decision 2026-12-04: game-catalog writes stay global) — `games` is a deliberately shared global catalog, so `POST /game`, add-by-BGG-link, and CSV upload keep the flat `require_contributor` union and `_upsert_game` (`backend/routers/game/router.py:188-194`) stays owner/group-unchecked. But `DELETE /game/{game_id}` (`:99-105`) must require `is_groups_admin` instead of the flat `is_admin` — use the existing `_get_require_groups_admin_dependency()` (same pattern as `admin/router.py:46-48`). Update the FastAPI Routes section entry when done.
    - `delete_game` now depends on `_get_require_groups_admin_dependency()` (flat `is_groups_admin` union — group administration is cross-site by design) instead of the flat `require_admin`; `POST /game`, add-by-BGG-link, and CSV upload keep `require_contributor`, and `_upsert_game` stays owner/group-unchecked.
    - Verified on dev: DELETE of a random nonexistent id → 403 for dlesh (no groups_admin; the gate runs before the handler, nothing deleted) and 404 for marklesh (groups_admin; gate passed).
- [x] TODO: Trim the vote-read payload — `GET /api/v1/game/{game_id}/vote` still returns full vote rows (`"votes": active_votes`, including every voter's `user_email` and `created_at`) from `backend/routers/game/vote_service.py:191-196`. Now group-scoped (`game/router.py:116`), so only group members see it, but the within-group exposure contradicts the `/game-night/voters` privacy intent ("only *that* a member voted — never the vote value or which game"). The frontend consumes only `total_votes` + `user_has_voted` — verify against `vote_mixin.py`/game cards, then return aggregates + the caller's own vote state and drop the `votes` list.
    - `VoteService.get_game_votes` (`backend/routers/game/vote_service.py`) now returns only `{game_id, total_votes, user_has_voted}` — the `votes` list (every voter's `user_email` + `created_at`) is no longer exposed; the active-window query still drives the counts. Confirmed the frontend consumes only `total_votes`/`user_has_voted` (`vote_mixin.py` and the game cards).
    - Verified on dev: vote GET payload contains no `votes` key.
- [x] TODO: Add game group maintenance to the admin user page (`user_admin.py`) — see "Game Group Administration" above for the full design; implemented and merged to `main` (branches `group-admin` + `authz-move`).
    - Backend: `GET /api/v1/admin/game-group` — list all groups with `external_id`, `name`, `description`, and `member_count`
    - Backend: `POST /api/v1/admin/game-group` — upsert a group (`GameGroupUpsert` model; optional `external_id` for updates, keyed on `name` for creates)
    - Backend: `DELETE /api/v1/admin/game-group/{group_id}` — delete by external GUID7 id, with a `409` guard when the group still has votes/sessions/comments or is the seeded "Default" group; also remove its `game_group_users` rows
    - Backend: membership endpoints — `GET`/`POST` `/api/v1/admin/game-group/{group_id}/user` and `DELETE /api/v1/admin/game-group/{group_id}/user/{user_email}` (validate the email exists in `users`; two-step member lookup, no join dependency)
    - Backend: extend `_delete_user` to also delete the user's `game_group_users` rows (soft-link cleanup, like `delete_game_dependencies`)
    - Backend: optional `game_group_id` filter on `GET /api/v1/admin/vote-history`
    - Frontend: group selector bar (`<select id="group-select">` + New / Edit / Delete Group buttons) above the user table, defaulting to "Default"
    - Frontend: re-scope the user table to the selected group's members whenever the group changes
    - Frontend: "Add Existing User to Group" and "Remove from Group" actions (membership only — account and authorizations untouched)
    - Frontend: "Add User" also creates membership in the selected group
    - Frontend: filter the 12-week vote history table to the selected group
    - Tests: unit tests for group CRUD and membership endpoints (including the non-empty/"Default" delete guards)
- [x] TODO: Add multiple game group capability — nav group switcher with group-scoped game-night/vote/discussion endpoints (PR #98), game library scoped to the selected group via `owner_email` membership (PR #99), and per-group logo upload shown in the nav logo (PR #100)
- [x] TODO: Add an attended list to the game_night_sessions table (and the session form) so the host can mark who attended should be a multi-select of the group's members, stored as an array of emails in the session row. The session view should show the list of attendees, and the CSV export should include it too.
    - Implemented: `game_night_sessions.attendees TEXT[]` (CREATE + idempotent `add_session_attendees_column_if_missing()` ALTER), `attendees: Optional[List[EmailStr]]` on `GameNightSessionCreate` with group-membership validation (400 for non-members), new `GET /api/v1/game-night/group-members` feeding the form's checkbox multi-select, and the session view showing attendees as usernames (`attendee_names` resolved server-side; emails never displayed).
    - Follow-up (deferred by choice): the CSV half is not done — the app has no game-night session CSV export (only the game-library export), so "the CSV export should include it" needs a new sessions export first.
- [x] TODO: Show the usernames of the people who have cast a next-play vote just below the Requested games grid — only *that* they voted, not what they voted for or how many votes were cast. Purpose: let the host see at a glance which members haven't put in their opinion yet.
    - Implemented: `GET /api/v1/game-night/voters` (`require_viewer`, `?game_group_id=` GUID7 scoping with the same Default-group fallback as the other game-night endpoints) returns `{"voters": [...], "cutoff": ...}` — `SELECT DISTINCT COALESCE(NULLIF(u.username,''), v.user_email)` from `game_votes` LEFT JOIN `users`, using the same activity window as the grid (`_get_vote_cutoff`: since the last logged session, at most 14 days back) and the same group scoping, so the list always matches the votes shown above it. Frontend: `<p id="requested-games-voters">` under the table in `index.html`, filled by `GameNight._load_voters()` ("Voted: name, name…" / "No one has voted yet."), refreshed after any vote toggle via a new `VoteMixin.on_votes_changed()` hook (no-op by default, called from `_submit_vote` on success). Verified in dev against prod-synced data: Tuesday group → dlesh, kim, lesh; Family Nights → empty (its votes predate the last logged session — same expiry the grid applies); unauthenticated → 401, bad group id → 404.
- [x] TODO: Play log notes entries should respect line feeds / carriage returns in the data — the notes were interpolated straight into the session-card HTML, where whitespace collapsing drops them.
    - Implemented: `.game-night-session-notes { white-space: pre-wrap; }` in `frontend/main.css`, placed at the top level, plus a `<br>` after the `Notes:` label in the session-card template (`frontend/game_night.py`) so multi-line notes sit below the heading instead of running on from it (the existing session-card block lives only inside the 576px media queries, so a mobile-scoped rule would miss desktop). No code change elsewhere: the form's textarea submits real newlines, `EscapingJSONResponse`'s `html.escape` leaves `\n`/`\r` untouched, and `pre-wrap` treats LF, CR, and CRLF all as line breaks while still wrapping long lines. Safe without per-template escaping because every API string is already HTML-escaped at the boundary (see the stored-XSS TODO).
- [x] TODO: Fix stored XSS in discussion posts (the "cross-site request" TODO — confirmed by code review to be cross-site *scripting*, not CSRF). `_render_discussion_comments` (`frontend/game_night.py:672`) interpolates `comment_text`, `display_name`, and `comment_id` into an HTML string assigned via `innerHTML` with no escaping, and `_post_discussion_comment` (`backend/routers/game_night/router.py:369`) stores the text and the guest-supplied `contributor_name` raw. A comment body or guest display name like `<img src=x onerror=…>` executes in every viewer's browser (including admins) and can steal the JWT from `localStorage`. Fix: escape on render (or build nodes with `textContent`). The same unescaped f-string→`innerHTML` pattern appears elsewhere (session notes, game titles) — audit it too.   Fixed at the API boundary instead of per-template (an earlier per-template slot pattern was reverted — it broke rendering): `backend/escaping_response.py` defines `EscapingJSONResponse`, set as the FastAPI `default_response_class` (with exception handlers so `HTTPException`/`RequestValidationError` payloads are escaped too). Every string value in every JSON response has `<`, `>`, `&`, `"`, `'` replaced with HTML entities, so all f-string→`innerHTML` interpolation sites — discussion comments, session notes, game titles, the single-quoted `data-favorited-by` attribute — render injected markup as text. Storage stays raw; escaping happens only on the way out. Routes returning `Response`/`FileResponse` directly (group logo image, CSV export) bypass it, and no API route serves HTML. Verified in dev: a game created with `<script>`/`<img onerror>`/quote payloads came back fully escaped from the API while the DB kept the raw text (test game deleted). Follow-up (owner decision, later effort): unescape case-by-case in the UI where the original characters are wanted (edit-form prefills, copy-to-clipboard links); watch for double-escaping if escaped display strings are ever POSTed back — session saves already send game ids, not titles.
- [x] TODO: Close the unauthenticated magic-link disclosure on `POST /api/v1/auth/action/request-link` (auth bypass). Fixed on branch `fix/magic-link-disclosure`: the public endpoint always issues one-time links and never returns them (the client-controlled `one_time_link` flag is gone from `AuthRequest`); the admin resend path moved to `POST /api/v1/admin/user/magic-link` (`require_admin`, `MagicLinkRequest`, `404` for unknown users, shared `extract_base_url` helper); `verify_token` now enforces `expires_at` for every link regardless of `one_time_link` (reusable links keep the 24 h reuse window, bounded by expiry).
- [x] TODO: Stop logging secrets and tokens. `AuthDependencies.verify_jwt_token` prints the JWT secret and every token (`backend/auth_dependencies.py:32,54,67`) and `AuthService.create_jwt` prints the secret and payload (`backend/routers/auth/auth_service.py:208`) — these end up in `docker logs`. Remove or redact. Fixed on branch `fix/magic-link-disclosure`: the JWT secret, the JWT itself, the magic-link token, and the `Authorization` header are no longer printed anywhere; the decoded/created JWT **payload** is still logged deliberately (per owner preference — it carries email/username/authorizations, useful for debugging). Verified against dev: an authenticated request logs the payload, and greps of `docker logs` for the live token and the signing secret both return zero hits.
- [x] TODO: Fail startup when `JWT_PRIVATE_KEY` is unset instead of falling back to the hardcoded `"your-secret-key-change-in-production"` default in `AuthService` (`backend/routers/auth/auth_service.py:22`); `AuthDependencies` already 500s without it, so a misconfigured deploy silently signs tokens with a well-known key. Fixed on branch `fix/magic-link-disclosure`: `backend/jwt_config.py` provides `get_jwt_secret()`, which raises `ValueError` when `JWT_PRIVATE_KEY` is unset, empty, or a known placeholder (the old Python default *and* the old compose default `00000000-…`); both `AuthService` and `AuthDependencies` use it, so the app crashes at import/startup instead of signing forgeable tokens. `compose.yml` now uses `${JWT_PRIVATE_KEY:?…}` so compose itself errors out rather than injecting the well-known key. Verified: unset and placeholder secrets both crash `import main`; a real secret imports cleanly; dev backend healthy.
- [x] TODO: Rate-limit the auth endpoints (`request-link`, `verify-link`, `login-with-pin`). There is no throttling or lockout; the backup PIN is only 4–8 digits, so `login-with-pin` is brute-forceable, and `request-link` can be used to spam email sends. Fixed on branch `fix/magic-link-disclosure` with nginx flood control: a `limit_req_zone` keyed on `$binary_remote_addr` (`rate=5r/m`, `burst=15 nodelay`, `limit_req_status 429`) applied via one regex location covering all three paths (regex wins over the `/api` prefix; everything else under `/api` is unthrottled). Chosen over app-level per-account lockout because PIN guessing also requires the magic link *and* the email account, so it is not a realistic threat (owner decision); IP-based limits are therefore sufficient as a spam/flood gate. Verified in dev: 25 rapid `request-link` POSTs → 15×200 then 429s; `verify-link`/`login-with-pin` share the zone; other `/api` routes unaffected; security headers present on 429s.
- [x] TODO: Add security headers in `frontend/nginx.conf` — no CSP, HSTS, `X-Frame-Options`, or `X-Content-Type-Options` are set; a CSP would blunt the stored XSS above. Fixed on branch fix/magic-link-disclosure: a `security-headers.conf` snippet (X-Content-Type-Options, X-Frame-Options, Referrer-Policy, Permissions-Policy, HSTS) is included in every HTTPS location (nginx does not inherit `add_header` into locations that declare their own), and a CSP is set on the two HTML-document locations. The CSP omits `script-src 'unsafe-inline'` — the inline `window.CONFIG` script and `onload="brython()"` handler moved to `frontend/config.js`/`boot.js` — so injected inline handlers from the stored-XSS path are blocked; Brython still works via `'unsafe-eval'` (it evals Python-compiled JS; `<script type="text/python">` blocks are read by Brython, not executed by the browser) and jsDelivr in `script-src`. `/docs`/`/redoc` deliberately carry no CSP (Swagger UI uses inline scripts). The snippet is COPYed into the frontend image (Dockerfile change → image rebuild needed).
- [x] TODO: Make options for local dev and local hosting deployment
- [x] Update docs to include the new Next Play discussion feature.
- [x] TODO: Refactor the JWT to include the user's group authorizations in the payload, so that the routers can check for group-level permissions without having to query the database on every request. This will improve performance and reduce database load. The JWT should include a list of group IDs and for each group, a list of the user's authorizations (is_viewer, is_contributor, is_admin, is_groups_admin). The routers can then check the JWT payload for the user's authorizations for the requested group, instead of querying the database.
    - JWT: `create_jwt` (`backend/routers/auth/auth_service.py`) now reads `game_group_users` directly (plus `users` for the username) and bakes a `group_authorizations` claim — `{game group external id: [authorizations]}` — alongside the existing flat `authorizations` union, which is kept for `/auth/me`, the frontend UI gating, and the coarse `require_*` gates on non-group-scoped endpoints. Authorizations still bake at login; changes take effect only after logout/login.
    - `AuthDependencies` (`backend/auth_dependencies.py`): new payload-only guards `get_group_authorizations` / `require_group_viewer` / `require_group_contributor` / `require_group_admin` — no DB query. Routers call them after resolving the request's group id (the id arrives in query/body, so a FastAPI dependency cannot see it for POST bodies).
    - Enforcement (strict per-group, owner-approved 2026-12-03): every group-scoped endpoint now requires the role **in that group** — game-night sessions / requested-games / vote-counts / voters / group-members / discussion reads and comment post (viewer), session create (contributor), session and comment delete (admin; the group is taken from the row since the request carries none), library `?game_group_id=` reads and vote get/post (viewer). Admin-panel endpoints (group CRUD, members, vote history, logo) keep the global admin/groups_admin gates — group administration is cross-site by design, and per-group groups_admin would lock a groups admin out of groups where they hold no membership row.
    - Consequences: tokens minted before this change carry no `group_authorizations` claim, so every group-scoped call 403s until logout/login (verified). A user with no Default membership gets 403 on group-less calls that fall back to Default — the nav switcher always sends a group the user belongs to, so normal frontend use is unaffected.
    - Data fix (applied to dev; **prod needs the same UPDATE at deploy**): the two empty Family Nights memberships (`dlesh@distributedworks.com`, `marklesh@yahoo.com`) were set to `is_viewer` — strict per-group checks would otherwise 403 them: `UPDATE game_group_users SET authorizations = 'is_viewer' WHERE game_group_external_id = '01a22a23-4a07-7e16-8a95-ad798bb6d765' AND user_email IN ('dlesh@distributedworks.com','marklesh@yahoo.com') AND (authorizations IS NULL OR btrim(authorizations) = '');`. Note marklesh is viewer-only in Family Nights — logging a Family Nights session needs a contributor bump via the admin UI.
    - Verified in dev with minted JWTs (marklesh / dlesh / kim): member-group reads 200, non-member-group reads 403, Default-fallback 403 for non-members, claim-less legacy token 403; dlesh creates a Tuesday session (contributor) but 403s creating a Family Nights session (viewer-only there) and 403s deleting the Tuesday session (not admin in Tuesday) while marklesh deletes it (admin); comment delete follows the same per-group admin pattern; vote toggle 200 in both of dlesh's groups; `/auth/me` shape unchanged; admin-panel gates unchanged. Frontend untouched (the flat claim is preserved) — hard-refresh still needed after a prod deploy.
- [x] TODO: Remove integer internal IDs from the database leaving only the external UUIDs (v7) as the primary key for all tables. This will simplify the database schema and make it easier to work with in the future.
    - Schema: `id SERIAL PRIMARY KEY` dropped from all 8 entity tables (`auth_links`, `users`, `games`, `games_json`, `game_groups`, `game_votes`, `game_night_sessions`, `game_night_comments`); `external_id UUID NOT NULL DEFAULT uuidv7()` is now the sole PK (`<table>_pkey`). The integer soft-link column `game_group_id` became `game_group_external_id UUID NOT NULL` (no DEFAULT — routers always resolve it, Default-group fallback by name), and `game_group_users`' PK is now `(game_group_external_id, user_email)`. Vote uniqueness index rebuilt as `idx_game_votes_group_user_game UNIQUE(game_group_external_id, user_email, game_external_id)`.
    - Migration: one-off `migrations/2026-12-03-external-ids-only.sql` (single transaction) — drops the two views first (`g.*`/`u.*` expand at creation), translates every integer group link to the UUID while `game_groups.id` still exists, `SET NOT NULL` as an orphan guard, then drops columns/PKs and rebuilds. Written against the **actual dev-DB object names** (standalone `idx_<table>_external_id` unique indexes, `game_groups_external_id_key`), verified via `psql` first. Applied to dev; prod runs it after `make ENVIRONMENT=prod db-backup`, before the code deploy (no old/new overlap window).
    - `db_definition.py`: all `create_*` DDL updated to the new shape; `get_default_game_group_id(): int` → `get_default_game_group_external_id(): str`; seeding passes the group's external id.
    - `database_service.py`: `upsert_records` keys on `external_id` for entity tables (`has_external_id = "external_id" in col_types`) and on the supplied key fields for junction tables; the keyless-INSERT `RETURNING next(iter(update_fields))` wrong-column pitfall is gone (`RETURNING external_id`, explicit `ValueError` for junction tables without keys). `delete_records` int-id branch deleted — str ids are external ids, dict ids match external id or key fields. psycopg2 UUID typecast keeps UUIDs as plain strings end-to-end, so filters/upserts against UUID columns work through the existing base64-inlined `_sql_value_expr`.
    - Routers: `game/router.py` `_resolve_group_internal_id` → `_resolve_group_external_id` (returns GUID7); `vote_service.py`, `game_night/router.py`, `admin/router.py`, `auth/router.py` all filter/write `game_group_external_id`; `_upload_game_group_image` writes `WHERE external_id = %s`; `_get_game_groups` no longer selects/pops `id`. API contract unchanged — `game_group_id` request fields still carry GUID7 strings, so **no frontend changes were needed**.
    - Verified on dev after migration: clean startup ("Database schema initialization complete."), and smoke-tested through a minted dev JWT — group lists (auth + admin, `member_count` via UUID), vote history (all + group-scoped), group-scoped library + CSV export, vote add/remove round-trip, game-night sessions/requested-games/voters/discussion/group-members (migrated Tuesday data reads back through the new UUID links), comment post/delete, session create/delete, and full group lifecycle incl. logo upload/fetch (bytes round-trip) and delete. ERD + schema notes in this doc updated to match.
- [x] TODO: Retire the functionally-dead startup data migrations in `db_definition.py` (11 functions deleted; fresh-install constraints folded into the `create_*` functions)
    - Verified against **both** dev and prod schemas (read-only `psql`): no legacy columns (`users.authorizations`, `games.owner`/`contributor_email`/`favorited_by`, `game_votes.game_id`), `games_played` is `uuid[]`, all timestamps `timestamptz`, no FK on `game_votes`, and every migrated column (`pin_hash`, `external_id`, `game_group_id`, `image`, `image_content_type`, `attendees`) already exists — every guard was permanently false.
    - Deleted from `db_definition.py` (1186 → 660 lines): `add_pin_hash_column_if_missing`, `add_session_attendees_column_if_missing`, `add_game_group_image_columns_if_missing`, `add_game_group_id_columns_if_missing`, `add_external_id_columns_if_missing`, `migrate_authorizations_to_game_group_users`, `migrate_game_user_links_to_games_users`, `migrate_game_votes_to_external_game_ref`, `migrate_games_played_to_external_ids`, `migrate_timestamp_columns_to_timestamptz`, `drop_game_votes_fk_if_exists`.
    - Fresh-install constraints moved into the `create_*` functions first, per the caveat: `pin_hash TEXT` into `create_users_table`; `game_group_id INTEGER NOT NULL DEFAULT 1` + `idx_*_game_group_id` + the UNIQUE `idx_game_votes_group_user_game` into `create_game_votes_table`/`create_game_night_sessions_table`/`create_game_night_comments_table`; `image BYTEA` + `image_content_type` into `create_game_groups_table`. (`DEFAULT 1` is correct: the seeded Default group is id 1 on fresh DBs.) Legacy external_id uniqueness was enforced by `idx_<table>_external_id` UNIQUE indexes verified present on prod; fresh installs get it from the `CREATE TABLE` `UNIQUE` constraint.
    - `initialize()` slimmed to schema creation + seeding only. Dev backend reloads cleanly after the change ("Database schema initialization complete.") and all four `game_group_id`/vote indexes confirmed still present.
- [x] TODO: Delete `upsert_records_v2.py` at the repo root (unreferenced rewrite of `DatabaseService.upsert_records`)
    - Inspected before deleting: an orphaned method fragment (starts with a bare `def`), never imported anywhere. Deleted outright — the ON CONFLICT approach was not folded into `database_service.py` (owner chose delete).
- [x] TODO: Delete `tools/backfill_tuesday_play_log.sql` (one-off backfill script)
    - Verified the backfill was already applied (dev DB shows all 7 Tuesday sessions, 2026-01-06…2026-03-03) before deleting; the now-empty `tools/` directory was removed too.
- [x] TODO: Delete dead `BGGScraper` methods (`get_game_image_url`, `validate_bgg_url`)
    - Also removed transitively dead code: `_parse_image_url` (its only caller was `get_game_image_url`) and the then-unused `import html`. `validate_bgg_url` had unreachable code after its `return True`. Kept `_is_bgg_url`, `_fetch_web_page`, `_get_game_data_webarchive` (all live call sites in `get_game_data`).
- [x] TODO: Remove unreachable `game_group_id=None` branches in `VoteService`
    - `vote_on_game`, `_add_vote`, `_remove_vote`, `get_game_votes` now require `game_group_id: int` (no default); the `if game_group_id is not None:` branches are gone and the id is always in the filter / `_add_vote` key_fields (matching the UNIQUE index). Router wrappers in `game/router.py` updated to `game_group_id: int`; `_resolve_group_internal_id` always returns an int (falls back to the Default group). The `if user_email else False` guard in `user_has_voted` was kept deliberately.
- [x] TODO: Remove dead frontend code (write-only flags, no-op methods, dead assignments, `storage["user_email"]`, `SORT_OPTIONS` filter slot)
    - `games_library.py`: removed the no-op `show_notification` and the three `*_form_visible` flags (inits + assignments); `user_admin.py`: removed its two `*_form_visible` flags (kept its real, heavily-used `show_notification`).
    - `game_night.py`: removed write-only `_pending_game_id`/`_pending_game_title` (the real value flows through the `#pending-game-id` DOM input); `game_card.py`: removed the `card_html = """blah"""` dead assignment.
    - `storage["user_email"]`: removed the write in `auth.py` **and** a second write the review had missed at `auth/action/verify_link_handler.py:109`, plus the four `storage.pop("user_email", None)` calls (`current_user.py`, `user_login.py` ×3). `auth_token` and `link_verification_semaphore` are untouched.
    - `games_grid.py`: `SORT_OPTIONS` is now 3-tuples (filter slot dropped), `SORT_OPTIONS_MAP` lost its `filter` key, `_compute_filter` and the unreachable `&filter_criteria=` URL branch deleted.
    - **Correction to the review item**: `frontend/auth/action/config.py` is *not* dead — the verify-link page lives in that directory and `boot.js` calls `brython()` with no `python_path`, so Brython resolves its `from config import BASE_URL` relative to the page directory and fetches `/auth/action/config.py`. Both config files are live; neither was deleted.
    - `frontend/Game Night Log.html`: `git rm`'d (tracked, unreferenced markdown-export artifact).
- [x] TODO: Add per-group logo image upload (BYTEA on `game_groups`, MIME/magic-bytes/size validation, public unauthenticated serving, Default group seeded with the site logo) shown in the nav logo
- [x] TODO: Scope the game library to the selected game group (`GET /api/v1/game?game_group_id=`, `owner_email` column on the `games_with_users` view)
- [x] TODO: Add nav group switcher with group-scoped game-night and vote endpoints (`GET /api/v1/auth/game-group`)
- [x] TODO: Make separate deployment configurations for local development and production
- [x] TODO: Add a "Discussion posts" for the upcoming play session where users can post comments. This would be a simple comment section where users can post comments about the upcoming game night session. The backend would need to store the comments and then only show the comments for the last 14 days or since the last game night session was logged. 
- [x] TODO: Fix bug on game library Play Next voting toggle. It currently accepts the vote but doesn't show the updated vote count or the user's vote status after refresh.
- [x] TODO: Add rules link to rulespal site for each game and allow for override where it can't be computed.
- [x] TODO: Fix the TZ handling to correctly account for different time zones in the voting and elsewhere.
- [x] TODO: Fix blocking issue on BGG since BGG is also blocking wayback machine requests.  
- [x] TODO: Default logged in users with no navigation hash to the Game Night page
- [x] TOOD: Fix About section not showing up on the frontend
- [x] TODO: Change Requested games to show last 14 days of votes or votes since the last play session was logged. 
- [x] TODO: Add a 'remember my email' checkbox to the login form that stores the user's email in local storage and pre-populates the email field on subsequent visits to make it more convenient for users who don't want to type their email every time but still want to use the passwordless magic link authentication
- [x] TODO: Modify Makefile to determine the version of docker and docker compose installed and use the appropriate syntax for running the containers (docker compose vs. docker-compose) to make it more flexible for different development environments
- [x] TODO: Implemement a one-time reuse for the last magic link if a pin code is supplied as well. 
- [x] Fix the window close/redirect semantics on the magic link verification page - maybe utilize a session cookie to determine if the current browser session is the one that initiated the login request and only close the window if it is, otherwise just show a success message and redirect to the homepage after a few seconds
- [x] TODO: Fix bug where the card flip on the game cards doesn't work correctly on Firefox -- Aaron assigned
- [x] TODO: Implement field validation on sorting columns in the routes
- [x] TODO: Make filter_criteria safer by accepting a JSON object for expression of the WHERE clause with types associated with each value instead of accepting raw SQL fragments. Table/object names should be validated against a whitelist of known tables/columns and values should be base64 encoded on the middle tier and decoded on the database to prevent SQL injection while still allowing for flexible querying.
- [x] TODO: Clean up the date handling in the game night router to not be a roll-your-own date parser and instead use a library like dateutil to parse the dates in a more flexible and robust way
- [x] TODO: Make the frontend nginx configuration ports (8082 and 8443) configurable via environment variables for flexible deployment
- [x] TODO: Make the frontend nginx server_name configurable via environment variables for flexible domain configuration
- [x] TODO: Add a Play Log section recording when users play games and with whom, etc.
    - Requested Games table (top 5 by vote, checkbox-selectable, with inline vote toggle for contributors)
    - Log entry form: date/time, location, game multi-select with search, Populate from Votes button, notes, submit/cancel
    - Paginated past sessions view (5 per page) with admin delete
- [x] TODO: Add vote-toggle buttons to the Play Log requested-games table (contributors only)
- [x] TODO: Extract vote-toggle logic into a shared `VoteMixin` so `GamesGrid` and `GameNight` stay DRY
- [x] TODO: Add full-text search to the games grid (title + owner, debounced, parameterized ILIKE on the backend)
- [x] TODO: Rework the Authorizations in the JWT to use an Authorization object that is a list of the authorization levels of the user instead of the current dict of booleans
- [x] TODO: Move database table creation from the DatabaseService into the DatabaseDefinition class initialization to separate concerns and keep the DatabaseService focused on providing a flexible interface for executing queries and managing connections
- [x] TODO: Fix the button binding in game night router to not be a hacky global event listener and instead be properly bound to the buttons when they are rendered. There probably needs to be separate forms for adding by votes vs. manually selecting the games to avoid the complexity of trying to determine which form the user is submitting when they click the submit button.
- [x] TODO: Add a Next Play section showing which games people want to play next and allowing people to vote on which games they want to play next
- [x] TODO: Add an automatic population by providing BGG link and scraping BGG for the info
- [x] TODO: Add router and tags to categorize the API endpoints better and make them more maintainable
- [x] TODO: Fix the whole db_util class to be flexible instead of one-off per query and table
- [x] TODO: Make the forwarded port/host detection in the backend configurable from application config instead of using hardcoded conditional logic
- [x] TODO: Update the admin user retrieval in the backend to allow filtering by email or other parameters for frontend admin panel management

