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
    - Three authorization levels: Viewer, Contributor, Admin, and Groups Admin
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
actor "Group Admin"
Viewer --|> User
Contributor --|> User
Admin --|> User
"Group Admin" --|> User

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
├── game_night.py                  # PlayLog (requested games, log form, past sessions)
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

### TODOs

##### Functionality
- N/A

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
- [ ] TODO: Front the site with SiteProxy (`../siteproxy`) — move ACME to webroot and restore real client IPs. SiteProxy is already running (host `:9080`/`:9443`, container `:80`/`:443`) and rosters this stack as `gamegroup-prod`, reading `DOMAIN`/`HTTP_PORT`/`HTTPS_PORT`/`CERT_PATH` from this project's `.env.prod` (its compose mounts `../gamegroup` read-only). The router still forwards external `:80/:443` → `:8082/:8443`; until that forward moves to `:9080/:9443`, the webroot steps below cannot be tested — keep the current standalone method working until the cutover.
  - [x] `Makefile` `cert-prod` (line 158): replace the standalone authenticator with webroot. Tokens land in this repo's `acme-challenge/`, which SiteProxy serves at `/.well-known/acme-challenge/` on both its `:80` and `:443` servers for rostered hosts:

        $(DOCKER) run --rm \
                -v $(CERT_PATH):/etc/letsencrypt \
                -v $(PWD)/acme-challenge:/var/www/acme-challenge \
                certbot/certbot certonly \
                --webroot -w /var/www/acme-challenge \
                --preferred-challenges http \
                --email $(EMAIL) --agree-tos --no-eff-email \
                -d $(DOMAIN)

        (drops `-it`, `--network host`, and the `--http-01-port/--https-port` flags — certbot no longer binds any port; the webroot mount must be read-write so certbot can write the token. Keep the existing `chown` and `ln -s $(DOMAIN) certificate` follow-up lines unchanged.)
  - [x] `Makefile`: **add** a `cert-renewal` target — none exists today (`.PHONY`, line 46, lists only `cert-dev cert-prod`; add it there too). As implemented it also passes `-p gamegroup-$(ENVIRONMENT)` to compose (the sketch omitted it — without it compose derives the wrong project name), refuses to run unless `ENVIRONMENT=prod`, and takes `RENEW_FLAGS` (see cutover-order note below):

        cert-renewal: ## Renew prod certs, then reload SiteProxy (nginx loads certs at config load)
                $(DOCKER) run --rm \
                        -v $(CERT_PATH):/etc/letsencrypt \
                        -v $(PWD)/acme-challenge:/var/www/acme-challenge \
                        certbot/certbot renew
                docker exec siteproxy nginx -s reload
                -$(DOCKER_COMPOSE) $(DOCKER_FILES) restart frontend

        A certbot `--deploy-hook` is not usable here: the certbot container has no Docker CLI or socket, so the reload must run on the host after renewal. SiteProxy needs the reload because nginx loads certificate files at config load, not per connection; the frontend restart refreshes its own copy under `/etc/letsencrypt`.
  - [ ] `certs.prod/renewal/gamegroup.marklesh.com.conf`: no manual edit — certbot rewrites `authenticator = standalone` (+ `http01_port = 8082`) into `webroot` + `webroot_path` the first time `cert-prod` runs with `--webroot`, and `renew` then inherits it. Verify the file after that first run.
  - [x] `frontend/nginx.conf`: added to the `http { }` context, next to `limit_req_zone` (verified live 2026-12-27: the prod frontend's access log shows SiteProxy's source as `192.168.80.2` — the frontend runs `network_mode: host`, so SiteProxy's connection arrives with its `siteproxy_default` IP untranslated, **not** the `172.17.0.0/16` this entry originally guessed):

        set_real_ip_from 192.168.80.0/20;   # siteproxy_default — re-check `docker network inspect siteproxy_default` if SiteProxy's stack is ever recreated
        real_ip_header X-Forwarded-For;
        real_ip_recursive on;

        Without these, after cutover `$remote_addr` is SiteProxy's bridge IP: the `auth_action` `limit_req` zone (keyed `$binary_remote_addr`, 5r/m) would throttle every visitor as a single client, and access/audit logs lose real client IPs.
  - [ ] `certs.prod/renewal/gamegroup.marklesh.com.conf`: still `authenticator = standalone` + `http01_port = 8082` (checked 2026-12-27). certbot rewrites it to `webroot` + `webroot_path` the first time a webroot challenge actually **runs** against this cert — but `renew` on a not-yet-due cert with a stale `standalone` config would try to bind `:8082` (occupied by the host-network frontend) and fail. So the first post-cutover flip is: `make ENVIRONMENT=prod cert-renewal RENEW_FLAGS=--force-renewal` (one forced renewal is fine — Let's Encrypt's duplicate-cert limit is 5/week). After the conf flips, plain `cert-renewal` works forever. Verify the conf file after that run.
  - [ ] Cutover order: (1) apply the Makefile + nginx.conf edits and redeploy the frontend — **done on dev 2026-12-27** (branch `feature/siteproxy-cutover-step1`); prod deploy pending merge + explicit approval; (2) move the router port-forwards to `:80→:9080`, `:443→:9443` (the old `:8082/:8443` forwards go away — the prod stack stops being publicly addressed but keeps serving host/LAN on those ports); (3) `make ENVIRONMENT=prod cert-renewal RENEW_FLAGS=--force-renewal` — exercises the webroot path and flips the renewal config (see entry above); (4) confirm `openssl s_client -servername gamegroup.marklesh.com -connect <public-ip>:443` still presents the Let's Encrypt cert and frontend access logs show real client IPs. Pre-router-move sanity check once prod runs the new config: `docker exec siteproxy curl -k -H 'X-Forwarded-For: 203.0.113.7' https://host.docker.internal:8443/` — the prod frontend log should then show `203.0.113.7` as the client (proves real_ip works over the exact real source range; a `203.0.113.7` entry from a *direct* host curl must NOT appear).
- [ ] TODO: (follow-up, owner-approved 2026-12-27 to defer until after cutover) Move the frontend off `network_mode: host` onto the compose bridge network. Findings from the 2026-12-27 cutover work that shape the design:
    - **Do NOT keep SiteProxy's `host.docker.internal` upstream once the frontend is bridged:** SiteProxy hairpinning into a bridge-published host port is blocked by this host's firewall today (2026-12-27 probe: siteproxy container → `host.docker.internal:18080` one-off nginx → connection failed, while the same source reaches the host-network `:8443` fine). Instead join the siteproxy container to `gamegroup-prod_default` (`external: true` in `../siteproxy/docker-compose.yml`) and set `SITEPROXY_UPSTREAM_HOST=gamegroup-prod-frontend` in `../siteproxy/.env.prod` — same-bridge traffic, no hairpin, no firewall interaction.
    - Bridge frontend: drop `network_mode: "host"`, publish `"${HTTP_PORT}:${HTTP_PORT}"` + `"${HTTPS_PORT}:${HTTPS_PORT}"`, and change `BACKEND_URL` in `.env.dev`/`.env.prod` from `http://localhost:$(BACKEND_PORT)` to `http://backend:$(BACKEND_PORT)` (localhost doesn't resolve inside a bridge container).
    - Pin `networks: default:` subnets per environment — prod in `compose.yml`, dev override in `compose-dev.yml` — and pass the value to the frontend as `REAL_IP_SUBNET`, so nginx.conf becomes `set_real_ip_from ${REAL_IP_SUBNET};` (the nginx entrypoint envsubst yields an empty value → container fails loudly if the var is missing; that's the desired failure mode). The trust range is then the frontend's OWN subnet: hairpin/docker-proxy SNATs proxied connections to the network gateway (verified 2026-12-27: host → published port arrives as the bridge gateway), so `siteproxy_default` is no longer the right anchor.
    - Accepted regression: host-local processes then sit inside the trust range (source = gateway) and could forge `X-Forwarded-For` against the prod frontend.

##### Code Quality/Maintainability
- N/A

##### Completed
Completed TODOs and their write-ups now live in **[Game Group Site - Completed](<Game Group Site - Completed.md>)**. When a TODO is finished, move it there (newest first).
