# Active environment: `make ENVIRONMENT=prod ...` (default: dev)
ENVIRONMENT ?= dev
ENV_FILE  := .env.$(ENVIRONMENT)

# Load environment variables from .env and .env.<ENVIRONMENT>
-include $(ENV_FILE)
export

# Configuration
DOMAIN ?= example.com
EMAIL ?= admin@$(DOMAIN)
# CERT_PATH ?= ./certs

ifeq ($(ENVIRONMENT),dev)
DOCKER_FILES := -f compose.yml -f compose-dev.yml
else
DOCKER_FILES := -f compose.yml
endif
# Database backup naming: backups/backup-<ENVIRONMENT>-<YYYY-MM-DD_HHMMSS>.tar.gz
# Override with: make db-backup BACKUP_TS=2026-11-04
BACKUP_DIR  ?= backups
BACKUP_TS   ?= $(shell date +%Y-%m-%d_%H%M%S)
BACKUP_FILE ?= $(BACKUP_DIR)/backup-$(ENVIRONMENT)-$(BACKUP_TS).tar.gz
# Latest backup for the active environment (used as db-restore default)
LAST_BACKUP      ?= $(shell ls -1t $(BACKUP_DIR)/backup-$(ENVIRONMENT)-*.tar.gz 2>/dev/null | head -n 1)

# Print configuration banner before any target runs
$(info )
$(info Configuration)
$(info ------------)
$(info ENVIRONMENT: $(ENVIRONMENT))
$(info DOMAIN:      $(DOMAIN))
$(info EMAIL:       $(EMAIL))
$(info CERT_PATH:   $(CERT_PATH))
$(info DOCKER_FILES: $(DOCKER_FILES))
$(info BACKUP_FILE: $(BACKUP_FILE))
$(info LAST_BACKUP:      $(LAST_BACKUP))
$(info ------------)

# Detect docker binary
DOCKER := $(shell command -v docker 2>/dev/null || echo docker)

# Detect docker compose command: prefer V2 plugin (docker compose), fall back to V1 (docker-compose)
DOCKER_COMPOSE := $(shell if $(DOCKER) compose version >/dev/null 2>&1; then echo "$(DOCKER) compose"; elif command -v docker-compose >/dev/null 2>&1; then echo "docker-compose"; else echo "$(DOCKER) compose"; fi)

.PHONY: help dev rebuild build up down restart logs logs-follow clean ps cert-dev cert-prod cert-renewal ruff ruff-format ruff-fix
.PHONY: db-backup db-restore sync-dev test test-backend test-frontend

##@ General
help: ## Show this help message
	@echo 
	@echo "\033[1mGameGroup Development Commands\033[0m"
	@echo "\033[1m==============================\033[0m"
	@awk 'BEGIN {FS = ":.*##"; printf "\n"} /^[a-zA-Z_-]+:.*?##/ { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 } /^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } ' $(MAKEFILE_LIST)

##@ Docker Development
dev: down build up logs-follow ## Rebuild and start all services for development
rebuild: dev ## Rebuild and start all services for development

build: ## Build all services
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT}  build 

up: ## Start all services in detached mode
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} ${DOCKER_FILES} up -d

down: ## Stop and remove all containers
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} ${DOCKER_FILES} down

restart: ## Restart all services
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} restart

logs: ## View logs from all services
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} logs

logs-follow: ## Follow logs from all services
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} logs -f

clean: ## Stop containers and remove volumes
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} down -v

ps: ## List running containers
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} ps

##@ Local Database Backup & Restore
db-backup: ## Backup the database to backups/backup-<ENVIRONMENT>-<date>.tar.gz
	@echo "Creating database backup..."
	@mkdir -p $(BACKUP_DIR)
	$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} exec -T postgres pg_dump -U $${DB_USER:-postgres} -F t $${DB_NAME:-gamegroup} > $(BACKUP_FILE:.tar.gz=.tar)
	gzip -f $(BACKUP_FILE:.tar.gz=.tar)
	@echo "Database backup saved to ./$(BACKUP_FILE)"

db-restore: ## Restore the database from a backup (LAST_BACKUP=<file>, default: newest for ENVIRONMENT)
	@if [ -z "$(LAST_BACKUP)" ] || [ ! -f "$(LAST_BACKUP)" ]; then \
		echo "Error: no backup found in $(BACKUP_DIR)/ for $(ENVIRONMENT). Use: make db-restore BACKUP=$(BACKUP_DIR)/backup-$(ENVIRONMENT)-<date>.tar.gz"; \
		exit 1; \
	fi
	@echo "Restoring database from $(LAST_BACKUP)..."
	gunzip -c $(LAST_BACKUP) | $(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} exec -T postgres pg_restore -U $${DB_USER:-postgres} -d $${DB_NAME:-gamegroup} -c --if-exists
	@echo "Database restored from $(LAST_BACKUP)"

sync-dev: ## Sync the dev database from the latest prod backup (always targets gamegroup-dev)
	@PROD_BACKUP=$$(ls -1t $(BACKUP_DIR)/backup-prod-*.tar.gz 2>/dev/null | head -n 1); \
	if [ -z "$$PROD_BACKUP" ]; then \
		echo "Error: no prod backup found in $(BACKUP_DIR)/. Run: make ENVIRONMENT=prod db-backup"; \
		exit 1; \
	fi; \
	echo "Syncing dev database from $$PROD_BACKUP..."; \
	gunzip -c $$PROD_BACKUP | $(DOCKER_COMPOSE) -p gamegroup-dev exec -T postgres pg_restore -U $${DB_USER:-postgres} -d $${DB_NAME:-gamegroup} -c --if-exists; \
	echo "dev synced from $$PROD_BACKUP"

##@ Code Quality
ruff: ## Run ruff linting on Python code
	@echo "Running ruff linting on frontend Python code..."
	$(DOCKER) run --rm -v $(PWD)/frontend:/app -w /app python:3.13-slim sh -c "pip install -q ruff && ruff check *.py"
	@echo "Running ruff linting on backend Python code..."
	$(DOCKER) run --rm -v $(PWD)/backend:/app -w /app python:3.13-slim sh -c "pip install -q ruff && ruff check *.py"

ruff-format: ## Format Python code with ruff
	@echo "Formatting frontend Python code with ruff..."
	$(DOCKER) run --rm -v $(PWD)/frontend:/app -w /app python:3.13-slim sh -c "pip install -q ruff && ruff format *.py"
	@echo "Formatting backend Python code with ruff..."
	$(DOCKER) run --rm -v $(PWD)/backend:/app -w /app python:3.13-slim sh -c "pip install -q ruff && ruff format *.py"

ruff-fix: ## Format Python code with ruff
	@echo "Formatting frontend Python code with ruff..."
	$(DOCKER) run --rm -v $(PWD)/frontend:/app -w /app python:3.13-slim sh -c "pip install -q ruff && ruff check --fix *.py"
	@echo "Formatting backend Python code with ruff..."
	$(DOCKER) run --rm -v $(PWD)/backend:/app -w /app python:3.13-slim sh -c "pip install -q ruff && ruff check --fix *.py"

##@ Testing
test-backend: ## Run backend unit tests (pytest) — requires the dev backend image (make build)
	$(DOCKER) run --rm -v $(PWD)/backend:/app -w /app gamegroup-dev-backend sh -c "pip install -q -r requirements-dev.txt && python -m pytest tests -q"

test-frontend: ## Run Brython frontend unit tests under CPython (fake browser) — requires the dev backend image (make build)
	$(DOCKER) run --rm -v $(PWD):/app -w /app gamegroup-dev-backend sh -c "pip install -q -r backend/requirements-dev.txt && python -m pytest frontend_tests -q"

test: test-backend test-frontend ## Run both backend and frontend unit test suites

##@ TLS Certificates
cert-dev: ## Generate self-signed certificate for local development
	@echo "Generating self-signed certificate for localhost development..."
	@mkdir -p $(CERT_PATH)/live/certificate
	$(DOCKER) run --rm \
		-v $(PWD)/$(CERT_PATH)/live/certificate:/certs \
		alpine/openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
		-keyout /certs/privkey.pem \
		-out /certs/fullchain.pem \
		-subj "/C=US/ST=State/L=City/O=Development/CN=localhost" \
		-addext "subjectAltName=DNS:localhost,DNS:*.localhost,IP:127.0.0.1"
	@sudo chown -R $(USER):$(USER) $(CERT_PATH)
	@chmod 644 $(CERT_PATH)/live/certificate/privkey.pem
	@chmod 644 $(CERT_PATH)/live/certificate/fullchain.pem
	@echo "Self-signed certificate generated in $(CERT_PATH)/live/certificate/"
	@echo "  privkey.pem  - Private key"
	@echo "  fullchain.pem - Certificate"


# Webroot challenge via SiteProxy: certbot's webroot plugin writes tokens to
# ./acme-challenge/.well-known/acme-challenge/ (the webroot is mounted
# read-write); SiteProxy's nginx uses `root` semantics for that location, so
# it serves the same nested path on both its HTTP and HTTPS listener ports
# for rostered hosts. certbot binds no ports, so this no longer conflicts
# with the running frontend (the old --standalone flow required stopping it).
# Re-running this target while the cert is still valid prints certbot's
# interactive keep/renew prompt (pick 2), or run the same command with
# --force-renewal when driving it non-interactively.
cert-prod: ## Generate TLS certificate using certbot (webroot via SiteProxy) for DOMAIN
	@echo "Generating TLS certificate for $(DOMAIN)..."
	@mkdir -p $(CERT_PATH)/live/certificate
	$(DOCKER) run --rm \
		-v $(CERT_PATH):/etc/letsencrypt \
		-v $(PWD)/acme-challenge:/var/www/acme-challenge \
		certbot/certbot certonly \
		--webroot -w /var/www/acme-challenge \
		--preferred-challenges http \
		--email $(EMAIL) \
		--agree-tos \
		--no-eff-email \
		-d $(DOMAIN)
	@sudo chown -R $(USER):$(USER) $(CERT_PATH)
	@cd $(CERT_PATH)/live && ln -sfn $(DOMAIN) certificate
	@echo "Certificate generated in $(CERT_PATH)/live/certificate/"


# Renewal runs the authenticator recorded in $(CERT_PATH)/renewal/<DOMAIN>.conf.
# That file is webroot now (flipped by the webroot certonly run on 2026-12-27),
# so plain `cert-renewal` works with no RENEW_FLAGS; the flag is only needed if
# a future lineage ever gets created with a different authenticator. There is
# no certbot --deploy-hook here: the certbot container has no Docker CLI or
# socket, so SiteProxy's reload runs on the host (nginx loads certs at config
# load), and restarting the host-network frontend refreshes its own copy under
# /etc/letsencrypt.
RENEW_FLAGS ?=
cert-renewal: ## Renew prod certs, then reload SiteProxy (nginx loads certs at config load)
	@if [ "$(ENVIRONMENT)" != "prod" ]; then \
		echo "cert-renewal targets the prod stack and SiteProxy — run: make ENVIRONMENT=prod cert-renewal"; \
		exit 1; \
	fi
	$(DOCKER) run --rm \
		-v $(CERT_PATH):/etc/letsencrypt \
		-v $(PWD)/acme-challenge:/var/www/acme-challenge \
		certbot/certbot renew $(RENEW_FLAGS)
	$(DOCKER) exec siteproxy nginx -s reload
	-$(DOCKER_COMPOSE) -p gamegroup-${ENVIRONMENT} $(DOCKER_FILES) restart frontend


