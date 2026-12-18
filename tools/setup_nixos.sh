#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"

DEFAULT_DATA_DIR="/var/lib/compallette"
DEFAULT_INSTALLATION_ID="6cb490b5-fdeb-4372-a197-a93ca7b5e92e"

HOST=""
IP_ADDR=""
DATA_DIR="$DEFAULT_DATA_DIR"
BUILD_REVISION=""
INSTALLATION_ID="$DEFAULT_INSTALLATION_ID"
USE_MQTT=1
FORCE_ENV=0
FORCE_CERTS=0
RESET_DOCKER=0
START_STACK=0
DRY_RUN=0

WORKDIR=""

cleanup() {
  if [[ -n "$WORKDIR" && -d "$WORKDIR" ]]; then
    rm -rf "$WORKDIR"
  fi
}
trap cleanup EXIT

info() {
  printf '[setup-nixos] %s\n' "$*"
}

warn() {
  printf '[setup-nixos] WARNING: %s\n' "$*" >&2
}

die() {
  printf '[setup-nixos] ERROR: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
ComPallette NixOS / Linux setup helper

Prepares host storage under /var/lib/compallette with container-matched Linux
ownership (UID 10001 Django/worker, UID 101 Nginx, UID 1883 Mosquitto),
generates local TLS certificates and MQTT secrets, writes a Linux .env file,
and optionally resets/builds/migrates/starts the Docker Compose stack.

Usage:
  nix-shell -p openssl mosquitto --run "bash tools/setup_nixos.sh [OPTIONS]"

Options:
  --host <hostname>         Primary server hostname (default: <hostname>.local)
  --ip <ipv4>               LAN IPv4 address for SAN/ALLOWED_HOSTS (default: auto-detect)
  --data-dir <abs-path>     Host state root (default: /var/lib/compallette)
  --revision <rev>          Build revision tag (default: git short SHA or v2.0.0-nixos)
  --installation-id <uuid>  COMPALLETTE_INSTALLATION_ID UUIDv4
  --no-mqtt                 Use only docker-compose.yml (skip MQTT secrets & broker)
  --force-env               Overwrite an existing .env file
  --force-certs             Regenerate TLS certs and MQTT password files
  --reset-docker            Tear down this project's compose containers/volumes/local images
  --start                   Build, migrate, bootstrap_pilot, start, and verify readiness
  --dry-run                 Print resolved config, .env preview, and commands without changes
  -h, --help                Show this help and exit

Examples:
  nix-shell -p openssl mosquitto --run "bash tools/setup_nixos.sh --start"
  nix-shell -p openssl mosquitto --run "bash tools/setup_nixos.sh --reset-docker --start"
  bash tools/setup_nixos.sh --dry-run --host nixos.local --ip 192.168.1.50
EOF
}

require_value() {
  local flag="$1"
  local remaining="$2"
  if [[ "$remaining" -lt 2 ]]; then
    die "Missing value for $flag"
  fi
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --host)
        require_value "$1" "$#"
        HOST="$2"
        shift 2
        ;;
      --ip)
        require_value "$1" "$#"
        IP_ADDR="$2"
        shift 2
        ;;
      --data-dir)
        require_value "$1" "$#"
        DATA_DIR="$2"
        shift 2
        ;;
      --revision)
        require_value "$1" "$#"
        BUILD_REVISION="$2"
        shift 2
        ;;
      --installation-id)
        require_value "$1" "$#"
        INSTALLATION_ID="$2"
        shift 2
        ;;
      --no-mqtt)
        USE_MQTT=0
        shift
        ;;
      --force-env)
        FORCE_ENV=1
        shift
        ;;
      --force-certs)
        FORCE_CERTS=1
        shift
        ;;
      --reset-docker)
        RESET_DOCKER=1
        shift
        ;;
      --start)
        START_STACK=1
        shift
        ;;
      --dry-run)
        DRY_RUN=1
        shift
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        die "Unknown option: $1 (use --help for usage)"
        ;;
    esac
  done
}

detect_default_host() {
  local raw=""
  if command -v hostname >/dev/null 2>&1; then
    raw="$(hostname 2>/dev/null | tr -d '[:space:]' || true)"
  fi
  if [[ -z "$raw" ]]; then
    raw="localhost"
  elif [[ "$raw" != *.* && "$raw" != "localhost" ]]; then
    raw="${raw}.local"
  fi
  printf '%s' "$raw"
}

detect_default_ip() {
  local candidate=""
  if command -v ip >/dev/null 2>&1; then
    candidate="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") {print $(i+1); exit}}' || true)"
    if [[ -z "$candidate" ]]; then
      candidate="$(ip -4 -o addr show scope global 2>/dev/null | awk 'NR==1 {split($4,a,"/"); print a[1]}' || true)"
    fi
  fi
  if [[ -z "$candidate" ]] && command -v hostname >/dev/null 2>&1; then
    candidate="$(hostname -I 2>/dev/null | tr -d '\r' | awk '{for (i=1;i<=NF;i++) if ($i ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$/ && $i !~ /^127\./) {print $i; exit}}' || true)"
  fi
  if [[ "$candidate" == 127.* ]]; then
    candidate=""
  fi
  printf '%s' "$candidate"
}

detect_default_revision() {
  local rev=""
  if command -v git >/dev/null 2>&1 && git -C "$REPO_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    rev="$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null | tr -d '[:space:]' || true)"
  fi
  if [[ -z "$rev" ]]; then
    rev="v2.0.0-nixos"
  fi
  printf '%s' "$rev"
}

validate_ipv4() {
  local addr="$1"
  local o1 o2 o3 o4
  [[ "$addr" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  o1="${BASH_REMATCH[1]}"
  o2="${BASH_REMATCH[2]}"
  o3="${BASH_REMATCH[3]}"
  o4="${BASH_REMATCH[4]}"
  (( 10#$o1 <= 255 && 10#$o2 <= 255 && 10#$o3 <= 255 && 10#$o4 <= 255 ))
}

join_unique_csv() {
  local -a seen=()
  local item dup out=""
  for item in "$@"; do
    [[ -n "$item" ]] || continue
    dup=0
    for existing in "${seen[@]+"${seen[@]}"}"; do
      if [[ "$existing" == "$item" ]]; then
        dup=1
        break
      fi
    done
    if [[ "$dup" -eq 0 ]]; then
      seen+=("$item")
      if [[ -n "$out" ]]; then
        out+=",$item"
      else
        out="$item"
      fi
    fi
  done
  printf '%s' "$out"
}

detect_compose_cmd() {
  COMPOSE_CMD=()
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
  elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD=(docker-compose)
  elif [[ "$DRY_RUN" -eq 1 ]]; then
    COMPOSE_CMD=(docker compose)
  else
    die "Neither 'docker compose' nor 'docker-compose' was found. Enable virtualisation.docker.enable on NixOS."
  fi
}

run_priv() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  else
    die "Root privileges (sudo) are required to manage $DATA_DIR"
  fi
}

check_not_dir_bind_target() {
  local target="$1"
  if [[ -d "$target" ]]; then
    die "Bind-mount target '$target' is a directory (likely created by Docker before files existed). Remove it first with: sudo rmdir '$target'"
  fi
}

check_bind_targets() {
  check_not_dir_bind_target "$HTTPS_DIR/fullchain.pem"
  check_not_dir_bind_target "$HTTPS_DIR/privkey.pem"
  if [[ "$USE_MQTT" -eq 1 ]]; then
    check_not_dir_bind_target "$MQTT_DIR/passwords"
    check_not_dir_bind_target "$MQTT_DIR/acl"
    check_not_dir_bind_target "$MQTT_DIR/worker-password"
    check_not_dir_bind_target "$MQTT_DIR/certs/ca.crt"
    check_not_dir_bind_target "$MQTT_DIR/certs/server.crt"
    check_not_dir_bind_target "$MQTT_DIR/certs/server.key"
  fi
}

format_cmd() {
  local out="" arg
  for arg in "$@"; do
    out+="$(printf '%q ' "$arg")"
  done
  printf '%s' "${out% }"
}

render_env_content() {
  local secret_val="$1"
  local db_pass_val="$2"
  cat <<EOF
SECRET_KEY=$secret_val
DEBUG=0
COMPALLETTE_BUILD_REVISION=$BUILD_REVISION

ALLOWED_HOSTS=$ALLOWED_HOSTS_CSV
CSRF_TRUSTED_ORIGINS=$CSRF_ORIGINS_CSV

POSTGRES_DB=compallette_db
POSTGRES_USER=compallette_user
POSTGRES_PASSWORD=$db_pass_val

DB_HOST=db
DB_PORT=5432

COMPALLETTE_INSTALLATION_ID=$INSTALLATION_ID
COMPALLETTE_DEVICE_KEY_DIR=$DEVICE_KEY_DIR
HTTPS_CERT_DIR=$HTTPS_DIR
SECURE_HSTS_SECONDS=0
EOF
  if [[ "$USE_MQTT" -eq 1 ]]; then
    printf 'MQTT_SECRETS_DIR=%s\n' "$MQTT_DIR"
  else
    printf '# MQTT disabled during setup (--no-mqtt); configure before enabling docker-compose.mqtt.yml\n# MQTT_SECRETS_DIR=%s\n' "$MQTT_DIR"
  fi
  cat <<'EOF'

COMPALLETTE_STALE_SEC=20
COMPALLETTE_OFFLINE_SEC=45
EOF
}

check_docker_ready() {
  command -v docker >/dev/null 2>&1 || die "docker CLI not found in PATH."
  local ostype
  ostype="$(docker info --format '{{.OSType}}' 2>/dev/null || true)"
  [[ "$ostype" == "linux" ]] || die "Docker daemon is not running in Linux container mode (ensure docker.service is running and your user is in the 'docker' group)."
}

ensure_certificates() {
  local need_https=0
  local need_mqtt=0

  if [[ "$FORCE_CERTS" -eq 1 ]]; then
    need_https=1
    if [[ "$USE_MQTT" -eq 1 ]]; then
      need_mqtt=1
    fi
  else
    if [[ ! -f "$CA_KEY_PATH" || ! -f "$CA_CERT_PATH" || ! -f "$HTTPS_DIR/fullchain.pem" || ! -f "$HTTPS_DIR/privkey.pem" ]]; then
      need_https=1
    fi
    if [[ "$USE_MQTT" -eq 1 ]]; then
      if [[ ! -f "$MQTT_DIR/certs/ca.crt" || ! -f "$MQTT_DIR/certs/server.crt" || ! -f "$MQTT_DIR/certs/server.key" || ! -f "$MQTT_DIR/passwords" || ! -f "$MQTT_DIR/worker-password" || ! -f "$MQTT_DIR/acl" ]]; then
        need_mqtt=1
      fi
    fi
  fi

  run_priv install -d -m 755 -o root -g root "$DATA_DIR"
  run_priv install -d -m 700 -o 10001 -g 10001 "$DEVICE_KEY_DIR"
  run_priv install -d -m 755 -o 101 -g 101 "$HTTPS_DIR"
  if [[ "$USE_MQTT" -eq 1 ]]; then
    run_priv install -d -m 755 -o root -g root "$MQTT_DIR" "$MQTT_DIR/certs"
  fi

  if [[ "$need_https" -eq 0 && "$need_mqtt" -eq 0 ]]; then
    info "Existing certificates and secrets found; preserving files and enforcing permissions."
    run_priv chown root:root "$CA_KEY_PATH" "$CA_CERT_PATH"
    run_priv chmod 600 "$CA_KEY_PATH"
    run_priv chmod 644 "$CA_CERT_PATH"
    run_priv chown 101:101 "$HTTPS_DIR/fullchain.pem" "$HTTPS_DIR/privkey.pem"
    run_priv chmod 644 "$HTTPS_DIR/fullchain.pem"
    run_priv chmod 600 "$HTTPS_DIR/privkey.pem"
    if [[ "$USE_MQTT" -eq 1 ]]; then
      run_priv chown 1883:1883 "$MQTT_DIR/certs/ca.crt" "$MQTT_DIR/certs/server.crt" "$MQTT_DIR/certs/server.key" "$MQTT_DIR/passwords" "$MQTT_DIR/acl"
      run_priv chmod 644 "$MQTT_DIR/certs/ca.crt" "$MQTT_DIR/certs/server.crt"
      run_priv chmod 600 "$MQTT_DIR/certs/server.key" "$MQTT_DIR/passwords" "$MQTT_DIR/acl"
      run_priv chown 10001:10001 "$MQTT_DIR/worker-password"
      run_priv chmod 600 "$MQTT_DIR/worker-password"
    fi
    return 0
  fi

  command -v openssl >/dev/null 2>&1 || die "openssl not found. Run: nix-shell -p openssl mosquitto --run \"bash tools/setup_nixos.sh\""
  if [[ "$need_mqtt" -eq 1 && ( "$FORCE_CERTS" -eq 1 || ! -f "$MQTT_DIR/passwords" || ! -f "$MQTT_DIR/worker-password" ) ]]; then
    command -v mosquitto_passwd >/dev/null 2>&1 || die "mosquitto_passwd not found. Run: nix-shell -p openssl mosquitto --run \"bash tools/setup_nixos.sh\""
  fi

  WORKDIR="$(mktemp -d)"
  chmod 700 "$WORKDIR"

  # Obtain or generate the local root CA in user-owned $WORKDIR (NixOS sudo resets PATH).
  if [[ "$FORCE_CERTS" -eq 0 && -f "$CA_KEY_PATH" && -f "$CA_CERT_PATH" ]]; then
    run_priv cat "$CA_KEY_PATH" > "$WORKDIR/ca.key"
    chmod 600 "$WORKDIR/ca.key"
    cp "$CA_CERT_PATH" "$WORKDIR/ca.crt"
    chmod 644 "$WORKDIR/ca.crt"
  else
    info "Generating local CA certificate..."
    openssl req -x509 -newkey rsa:2048 -nodes -days 825 \
      -keyout "$WORKDIR/ca.key" -out "$WORKDIR/ca.crt" \
      -subj "/CN=ComPallette-Local-CA" \
      -addext "basicConstraints=critical,CA:TRUE" \
      -addext "keyUsage=critical,keyCertSign,cRLSign" >/dev/null 2>&1
    run_priv install -m 600 -o root -g root "$WORKDIR/ca.key" "$CA_KEY_PATH"
    run_priv install -m 644 -o root -g root "$WORKDIR/ca.crt" "$CA_CERT_PATH"
    need_https=1
    if [[ "$USE_MQTT" -eq 1 ]]; then
      need_mqtt=1
    fi
  fi

  local https_san="DNS:localhost"
  if validate_ipv4 "$HOST"; then
    if [[ "$HOST" != "127.0.0.1" ]]; then
      https_san+=",IP:${HOST}"
    fi
  elif [[ "$HOST" != "localhost" ]]; then
    https_san+=",DNS:${HOST}"
  fi
  https_san+=",IP:127.0.0.1"
  if [[ -n "$IP_ADDR" && "$IP_ADDR" != "127.0.0.1" && "$IP_ADDR" != "$HOST" ]]; then
    https_san+=",IP:${IP_ADDR}"
  fi

  if [[ "$need_https" -eq 1 ]]; then
    info "Generating HTTPS Cockpit certificate (SAN: $https_san)..."
    cat > "$WORKDIR/https-san.ext" <<EOF
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=${https_san}
EOF
    openssl req -newkey rsa:2048 -nodes \
      -keyout "$WORKDIR/privkey.pem" -out "$WORKDIR/https.csr" \
      -subj "/CN=${HOST}" >/dev/null 2>&1
    openssl x509 -req -in "$WORKDIR/https.csr" \
      -CA "$WORKDIR/ca.crt" -CAkey "$WORKDIR/ca.key" -CAcreateserial \
      -out "$WORKDIR/https.crt" -days 825 -extfile "$WORKDIR/https-san.ext" >/dev/null 2>&1
    cat "$WORKDIR/https.crt" "$WORKDIR/ca.crt" > "$WORKDIR/fullchain.pem"
    run_priv install -m 644 -o 101 -g 101 "$WORKDIR/fullchain.pem" "$HTTPS_DIR/fullchain.pem"
    run_priv install -m 600 -o 101 -g 101 "$WORKDIR/privkey.pem" "$HTTPS_DIR/privkey.pem"
  fi

  if [[ "$USE_MQTT" -eq 1 && "$need_mqtt" -eq 1 ]]; then
    local mqtt_san="DNS:mqtt,${https_san}"
    if [[ "$FORCE_CERTS" -eq 1 || ! -f "$MQTT_DIR/certs/ca.crt" || ! -f "$MQTT_DIR/certs/server.crt" || ! -f "$MQTT_DIR/certs/server.key" ]]; then
      info "Generating Mosquitto MQTTS server certificate (SAN: $mqtt_san)..."
      cat > "$WORKDIR/mqtt-san.ext" <<EOF
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=${mqtt_san}
EOF
      openssl req -newkey rsa:2048 -nodes \
        -keyout "$WORKDIR/server.key" -out "$WORKDIR/server.csr" \
        -subj "/CN=mqtt" >/dev/null 2>&1
      openssl x509 -req -in "$WORKDIR/server.csr" \
        -CA "$WORKDIR/ca.crt" -CAkey "$WORKDIR/ca.key" -CAcreateserial \
        -out "$WORKDIR/server.crt" -days 825 -extfile "$WORKDIR/mqtt-san.ext" >/dev/null 2>&1
      run_priv install -m 644 -o 1883 -g 1883 "$WORKDIR/ca.crt" "$MQTT_DIR/certs/ca.crt"
      run_priv install -m 644 -o 1883 -g 1883 "$WORKDIR/server.crt" "$MQTT_DIR/certs/server.crt"
      run_priv install -m 600 -o 1883 -g 1883 "$WORKDIR/server.key" "$MQTT_DIR/certs/server.key"
    fi

    if [[ "$FORCE_CERTS" -eq 1 || ! -f "$MQTT_DIR/passwords" || ! -f "$MQTT_DIR/worker-password" ]]; then
      info "Generating Mosquitto ingestion password files..."
      local worker_pass
      worker_pass="$(openssl rand -hex 24)"
      printf '%s' "$worker_pass" > "$WORKDIR/worker-password"
      mosquitto_passwd -b -c "$WORKDIR/passwords" compallette-ingestion "$worker_pass" >/dev/null 2>&1
      unset worker_pass
      run_priv install -m 600 -o 10001 -g 10001 "$WORKDIR/worker-password" "$MQTT_DIR/worker-password"
      run_priv install -m 600 -o 1883 -g 1883 "$WORKDIR/passwords" "$MQTT_DIR/passwords"
    fi

    if [[ "$FORCE_CERTS" -eq 1 || ! -f "$MQTT_DIR/acl" ]]; then
      run_priv install -m 600 -o 1883 -g 1883 "$REPO_ROOT/deploy/mosquitto/acl.example" "$MQTT_DIR/acl"
    fi
  fi
}

ensure_env_file() {
  local env_path="$REPO_ROOT/.env"
  if [[ -f "$env_path" && "$FORCE_ENV" -eq 0 ]]; then
    info "Preserving existing .env at $env_path (pass --force-env to overwrite)."
    return 0
  fi

  command -v openssl >/dev/null 2>&1 || die "openssl not found. Run: nix-shell -p openssl mosquitto --run \"bash tools/setup_nixos.sh\""
  local secret_key db_pass tmp_env
  secret_key="$(openssl rand -base64 48 | tr -d '\r\n')"
  db_pass="$(openssl rand -hex 24)"
  tmp_env="$(mktemp "$REPO_ROOT/.env.tmp.XXXXXX")"
  chmod 600 "$tmp_env"
  render_env_content "$secret_key" "$db_pass" > "$tmp_env"
  unset secret_key db_pass
  mv -f "$tmp_env" "$env_path"
  chmod 600 "$env_path"
  info "Wrote Linux .env to $env_path (mode 0600)."
}

ensure_mosquitto_conf_readable() {
  local conf="$REPO_ROOT/deploy/mosquitto/mosquitto.conf"
  if [[ -f "$conf" ]]; then
    chmod 644 "$conf" 2>/dev/null || run_priv chmod 644 "$conf"
  fi
}

run_compose() {
  "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" "$@"
}

print_dry_run() {
  cat <<EOF
=== ComPallette NixOS Setup (DRY RUN — no changes made) ===
Repository root : $REPO_ROOT
Host / LAN IP   : $HOST / ${IP_ADDR:-<none>}
Data directory  : $DATA_DIR
Build revision  : $BUILD_REVISION
Installation ID : $INSTALLATION_ID
MQTT enabled    : $USE_MQTT
Compose command : $(format_cmd "${COMPOSE_CMD[@]}")
Compose files   : $(format_cmd "${COMPOSE_FILES[@]}")
Force .env      : $FORCE_ENV
Force certs     : $FORCE_CERTS
Reset Docker    : $RESET_DOCKER
Start stack     : $START_STACK

Planned directories & permissions:
  $DATA_DIR                  (0755, root:root)
  $DEVICE_KEY_DIR      (0700, 10001:10001)
  $HTTPS_DIR      (0755, 101:101)
    fullchain.pem            (0644, 101:101)
    privkey.pem              (0600, 101:101)
  $CA_KEY_PATH           (0600, root:root)
  $CA_CERT_PATH           (0644, root:root)
EOF
  if [[ "$USE_MQTT" -eq 1 ]]; then
    cat <<EOF
  $MQTT_DIR     (0755, root:root)
    acl                      (0600, 1883:1883)
    passwords                (0600, 1883:1883)
    worker-password          (0600, 10001:10001)
    certs/                   (0755, root:root)
      ca.crt, server.crt     (0644, 1883:1883)
      server.key             (0600, 1883:1883)
EOF
  fi

  printf '\n.env preview (%s/.env):\n' "$REPO_ROOT"
  render_env_content "<REDACTED_GENERATED_ON_APPLY>" "<REDACTED_GENERATED_ON_APPLY>" | sed 's/^/  /'

  printf '\nPlanned Docker commands:\n'
  if [[ "$RESET_DOCKER" -eq 1 ]]; then
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" --profile maintenance down -v --rmi local --remove-orphans)"
  fi
  if [[ "$START_STACK" -eq 1 ]]; then
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" build --no-cache)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" --profile maintenance run --rm maintenance python manage.py migrate)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" --profile maintenance run --rm maintenance python manage.py bootstrap_pilot)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" up -d --force-recreate)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" --profile maintenance run --rm maintenance python manage.py check_deployment_readiness)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" ps)"
  else
    printf '  (pass --start to execute build, migrate, bootstrap_pilot, up, and readiness checks)\n'
  fi
}

main() {
  parse_args "$@"

  [[ -f "$REPO_ROOT/docker-compose.yml" ]] || die "docker-compose.yml not found under $REPO_ROOT"
  [[ -f "$REPO_ROOT/deploy/mosquitto/acl.example" ]] || die "deploy/mosquitto/acl.example not found under $REPO_ROOT"

  if [[ -z "$HOST" ]]; then
    HOST="$(detect_default_host)"
  fi
  [[ -n "$HOST" && ! "$HOST" =~ [[:space:],] ]] || die "Invalid --host value: '$HOST'"

  if [[ -z "$IP_ADDR" ]]; then
    IP_ADDR="$(detect_default_ip)"
  else
    validate_ipv4 "$IP_ADDR" || die "Invalid IPv4 address for --ip: '$IP_ADDR'"
  fi

  case "$DATA_DIR" in
    /*) ;;
    *) die "--data-dir must be an absolute path: '$DATA_DIR'" ;;
  esac
  if [[ "$DATA_DIR" != "/" ]]; then
    DATA_DIR="${DATA_DIR%/}"
  fi
  if [[ "$DATA_DIR" =~ [\'\$[:space:]] ]]; then
    die "--data-dir contains characters unsupported by Compose interpolation: '$DATA_DIR'"
  fi

  if [[ -z "$BUILD_REVISION" ]]; then
    BUILD_REVISION="$(detect_default_revision)"
  fi
  case "$BUILD_REVISION" in
    ""|development|unknown|replace-with-source-revision)
      die "--revision must be an immutable non-placeholder value (got '$BUILD_REVISION')"
      ;;
  esac

  [[ "$INSTALLATION_ID" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]] \
    || die "--installation-id must be a valid UUID (got '$INSTALLATION_ID')"

  DEVICE_KEY_DIR="$DATA_DIR/device-keys"
  HTTPS_DIR="$DATA_DIR/https-certs"
  MQTT_DIR="$DATA_DIR/mqtt-secrets"
  CA_KEY_PATH="$DATA_DIR/ca.key"
  CA_CERT_PATH="$DATA_DIR/ca.crt"

  ALLOWED_HOSTS_CSV="$(join_unique_csv "localhost" "127.0.0.1" "$HOST" "$IP_ADDR")"
  local -a origins=("https://localhost" "https://127.0.0.1" "https://${HOST}")
  if [[ -n "$IP_ADDR" ]]; then
    origins+=("https://${IP_ADDR}")
  fi
  CSRF_ORIGINS_CSV="$(join_unique_csv "${origins[@]}")"

  detect_compose_cmd
  COMPOSE_FILES=(-f "$REPO_ROOT/docker-compose.yml")
  if [[ "$USE_MQTT" -eq 1 ]]; then
    COMPOSE_FILES+=(-f "$REPO_ROOT/docker-compose.mqtt.yml")
  fi

  check_bind_targets

  if [[ "$DRY_RUN" -eq 1 ]]; then
    print_dry_run
    exit 0
  fi

  if [[ "$RESET_DOCKER" -eq 1 || "$START_STACK" -eq 1 ]]; then
    check_docker_ready
  fi

  ensure_certificates
  if [[ "$USE_MQTT" -eq 1 ]]; then
    ensure_mosquitto_conf_readable
  fi
  ensure_env_file

  if [[ "$RESET_DOCKER" -eq 1 ]]; then
    info "Tearing down existing ComPallette containers, volumes, and local images..."
    run_compose --profile maintenance down -v --rmi local --remove-orphans
  fi

  if [[ "$START_STACK" -eq 1 ]]; then
    info "Building containers without cache..."
    run_compose build --no-cache

    info "Running database migrations..."
    run_compose --profile maintenance run --rm maintenance python manage.py migrate

    info "Bootstrapping pilot site and superuser account..."
    if ! run_compose --profile maintenance run --rm maintenance python manage.py bootstrap_pilot; then
      if run_compose --profile maintenance run --rm maintenance python manage.py check_deployment_readiness >/dev/null 2>&1; then
        info "Database is already bootstrapped and passes readiness checks; continuing."
      else
        die "bootstrap_pilot failed and deployment readiness check did not pass."
      fi
    fi

    info "Starting ComPallette services..."
    run_compose up -d --force-recreate

    info "Checking deployment readiness..."
    run_compose --profile maintenance run --rm maintenance python manage.py check_deployment_readiness

    info "Service status:"
    run_compose ps
    info "Setup complete. Open https://${HOST} (or https://localhost) in your browser."
  else
    info "Host storage, certificates, and .env are ready. Next commands:"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" build --no-cache)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" --profile maintenance run --rm maintenance python manage.py migrate)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" --profile maintenance run --rm maintenance python manage.py bootstrap_pilot)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" up -d --force-recreate)"
    printf '  %s\n' "$(format_cmd "${COMPOSE_CMD[@]}" "${COMPOSE_FILES[@]}" --project-directory "$REPO_ROOT" --profile maintenance run --rm maintenance python manage.py check_deployment_readiness)"
  fi
}

main "$@"
