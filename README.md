# README
## Purpose
This project appears as a simple game group management system built using Brython, FastAPI, and PostgreSQL. The actual intention is to provide a reference/sample implementation for a properly formed web application using these technologies, and to demonstrate secure, scalable practices in application development.

## Technologies Used
- **Brython**: A Python 3 implementation for client-side web programming, allowing developers to write Python code that runs in the browser.
- **FastAPI**: A modern, fast (high-performance) web framework for building APIs with Python 3.7+ based on standard Python type hints.
- **PostgreSQL**: A powerful, open-source object-relational database system known for its robustness, extensibility, and standards compliance.

## Features

### Authentication & Authorization
- **Passwordless Email Authentication**: Magic link-based login system
- **PIN Backup Login**: Argon2id-hashed PIN reactivates the last magic link when email isn't available
- **Three-tier Authorization**: Viewer, Contributor, and Admin roles with inheritance, plus a `is_groups_admin` flag for game group administration
- **Per-group Authorizations**: Roles are stored per game group (`game_group_users`); the JWT carries the cross-group union
- **JWT Token Management**: Secure token-based session management

### Game Groups
- **Multiple Groups**: Create, edit, delete groups and manage membership (admin panel)
- **Nav Group Switcher**: A dropdown in the navbar re-scopes the Games Library, Game Night, votes, and discussion to the selected group
- **Group-scoped Data**: Votes, play sessions, and discussion comments are keyed per group; the library shows games owned by members of the selected group
- **Per-group Logos**: Groups admins upload a PNG/JPEG/WebP/GIF logo (max 5 MB) shown in the nav; falls back to the site logo

### Play Log & Discussion
- **Log Play Sessions**: Date/time, location, game multi-select with search, Populate from Votes, notes
- **Requested Games**: Top-voted games for next play, with inline vote toggles
- **Discussion Comments**: Comment section for the upcoming game night (last 14 days or since the last logged session)

### Game Library Management
- **Card Grid Display**: Visual game cards with pagination (20 per page)
- **Sorting & Navigation**: Sort by title, owner, player count, or BGG rating
- **Detailed Game View**: Flip cards to see full details, descriptions, and links
- **Multiple Add Methods**:
  - Manual form entry
  - BoardGameGeek URL scraping with auto-population
  - Bulk CSV upload
- **Game Tracking**: Vote for next play and favorite games (per-user, per-group)
- **Contributor Control**: Delete games from library

### Admin Features
- **User Management**: Add, view, update authorizations, and delete users (scoped to the selected group)
- **Game Group Management**: Group CRUD, membership, and logo upload (requires `is_groups_admin`)
- **Vote History**: Per-game next-play vote counts for the last 12 weeks, filterable by group
- **Image Updates**: Batch update missing game images from BoardGameGeek
- **System Administration**: Manage all aspects of the application

### Technical Features
- **RESTful API**: JSON-based communication between frontend and backend
- **Responsive Design**: Modern CSS with card-based layout
- **Real-time Updates**: Dynamic content loading without page refreshes
- **Docker Containerization**: Easy deployment and development
- **TLS/HTTPS Support**: Secure communications with certificate generation

## Architecture and Design Documentation
- [Architecture and Design Documentation](https://leshmark.github.io/gamegroup/Game%20Group%20Site.html)

## Installation

### Prerequisites

- **Docker** (version 20.10 or higher)
- **Docker Compose** (version 2.0 or higher)
- **Make** (for using Makefile commands)
- **Git** (for version control)

### Steps

1. **Clone the repository**
   ```bash
   git clone <repository-url>
   cd gamegroup
   ```

2. **Create environment file(s)**

   The Makefile loads `.env.<environment>` based on `ENVIRONMENT` (default: `dev`):
   ```bash
   cp .env.example .env.dev    # and/or .env.prod
   ```
   Edit the file(s) and configure required variables:
   - Database credentials (`DB_USER`, `DB_PASSWORD`, `DB_NAME`)
   - Email service credentials (`FORWARD_EMAIL_USER`, `FORWARD_EMAIL_PASSWORD`)
   - JWT secret key (`JWT_PRIVATE_KEY`)
   - Domain names, ports, and allowed origins

3. **Generate TLS certificates**
   
   For local development (self-signed):
   ```bash
   make cert-dev
   ```
   
   For production (Let's Encrypt):
   ```bash
   make cert-prod DOMAIN=yourdomain.com EMAIL=admin@yourdomain.com
   ```

4. **Build and start services**
   ```bash
   make ENVIRONMENT=dev dev
   ```
   (`ENVIRONMENT` defaults to `dev`; use `ENVIRONMENT=prod` for the production stack. Always deploy to dev first.)
   This command will:
   - Build Docker images for frontend and backend
   - Start PostgreSQL database
   - Initialize database tables
   - Start all services
   - Follow logs for monitoring

5. **Access the application**

   | | dev | prod |
   |---|---|---|
   | Frontend | `https://localhost:8444` (self-signed) | `https://gamegroup.marklesh.com` |
   | Backend API | `https://localhost:8444/api` | `https://gamegroup.marklesh.com/api` |
   | API Documentation | `https://localhost:8444/docs` | `https://gamegroup.marklesh.com/docs` |

## Startup/Development Instructions

### Common Commands

All targets take `ENVIRONMENT=dev|prod` (default: `dev`). Compose projects are
`gamegroup-dev` (`compose.yml` + `compose-dev.yml`) and `gamegroup-prod`
(`compose.yml` only). Use the Makefile rather than raw `docker compose` — it
loads `.env.<environment>` through make, which expands make-syntax values like
`BACKEND_URL`.

```bash
# Start development environment (rebuild + start + logs)
make dev

# Build Docker images
make build

# Start services in background
make up

# Stop services
make down

# Restart services
make restart

# View logs
make logs

# Follow logs in real-time
make logs-follow

# View running containers
make ps

# Clean up (remove containers and volumes)
make clean
```

### Code Quality

```bash
# Run ruff linting
make ruff

# Format code with ruff
make ruff-format

# Auto-fix linting issues
make ruff-fix
```

### Database Management

```bash
# Backup database to backup-<environment>-<timestamp>.tar.gz
make ENVIRONMENT=dev db-backup

# Restore from the newest backup for the environment, or pick one:
make ENVIRONMENT=dev db-restore
make ENVIRONMENT=dev db-restore LAST_BACKUP=backup-dev-2026-11-27_234053.tar.gz
```

Take a backup before any prod deploy: `make ENVIRONMENT=prod db-backup`.

### Upgrading PostgreSQL

The stack runs `postgres:18-alpine` (Postgres 18+ is required for the built-in
`uuidv7()` function used for GUID7 external IDs). Postgres data directories are
not forward-compatible across major versions, so an existing Postgres 15 volume
must be migrated via dump/restore:

```bash
# 1. Back up from the old (15) stack
make ENVIRONMENT=dev db-backup

# 2. Stop the stack and remove the old data volume
make ENVIRONMENT=dev clean

# 3. Start the new (18) stack — creates a fresh empty volume
make ENVIRONMENT=dev up

# 4. Restore the backup into the new volume
make ENVIRONMENT=dev db-restore LAST_BACKUP=backup-dev-<timestamp>.tar.gz
```

Repeat for prod (`ENVIRONMENT=prod`). Do this while the app is idle to avoid
losing writes between the backup and restore.

### Development Workflow

1. **Start the development environment**
   ```bash
   make dev
   ```

2. **Make code changes**
   - Frontend code: `frontend/` directory (Brython/Python)
   - Backend code: `backend/` directory (FastAPI/Python)
   - Changes are reflected based on volume mounts

3. **Run code quality checks**
   ```bash
   make ruff-fix
   ```

4. **Rebuild if needed**
   ```bash
   make rebuild
   ```

5. **View logs for debugging**
   ```bash
   make logs-follow
   ```

### Troubleshooting

- **Port conflicts**: dev uses 8083 (HTTP) / 8444 (HTTPS) / 8001 (backend) / 5433 (Postgres); prod uses 8082 / 8443 / 8000 / 5432 — ensure the ports for your environment are available
- **Database connection issues**: Check `.env.dev` / `.env.prod` for correct credentials
- **Certificate errors**: Regenerate certificates with `make cert-dev`
- **Permission issues**: Run `sudo chown -R $USER:$USER certs/` after certificate generation

For complete command reference, run:
```bash
make help
```

