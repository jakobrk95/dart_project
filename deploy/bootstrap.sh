#!/usr/bin/env bash
# bootstrap.sh — run once on a fresh Ubuntu 24.04 Droplet (as root)
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/YOUR_USER/YOUR_REPO/main/deploy/bootstrap.sh | bash
# or after cloning:
#   sudo bash deploy/bootstrap.sh
#
# What this does:
#   1. Updates system packages
#   2. Installs Docker + Docker Compose plugin
#   3. Formats and mounts the Block Storage volume at /mnt/dart_data
#   4. Clones the repo
#   5. Prompts you to fill in .env

set -euo pipefail

REPO_URL="${REPO_URL:-}"            # set via env or prompted below
BLOCK_DEVICE="${BLOCK_DEVICE:-/dev/sda}"   # DigitalOcean Block Storage usually shows as /dev/sda
MOUNT_POINT="/mnt/dart_data"
APP_DIR="/opt/dart_project"

echo "========================================="
echo " Dart Analytics — Server Bootstrap"
echo "========================================="

# ── 1. System update ─────────────────────────────────────────────────────────
echo "[1/5] Updating system packages..."
apt-get update -qq
apt-get upgrade -y -qq
apt-get install -y -qq git curl ufw

# ── 2. Docker ─────────────────────────────────────────────────────────────────
echo "[2/5] Installing Docker..."
if ! command -v docker &>/dev/null; then
    curl -fsSL https://get.docker.com | sh
    systemctl enable docker
    systemctl start docker
else
    echo "  Docker already installed, skipping."
fi

# ── 3. Block Storage volume ───────────────────────────────────────────────────
echo "[3/5] Setting up Block Storage volume at ${MOUNT_POINT}..."

if mountpoint -q "${MOUNT_POINT}"; then
    echo "  Volume already mounted at ${MOUNT_POINT}, skipping format."
else
    # Check if device exists
    if [ ! -b "${BLOCK_DEVICE}" ]; then
        echo ""
        echo "  WARNING: Block device ${BLOCK_DEVICE} not found."
        echo "  Available block devices:"
        lsblk
        echo ""
        echo "  Set BLOCK_DEVICE env var and re-run, e.g.:"
        echo "    BLOCK_DEVICE=/dev/sdb bash deploy/bootstrap.sh"
        echo "  Skipping Block Storage setup — data will be stored on Droplet disk."
        mkdir -p "${MOUNT_POINT}"
    else
        # Format only if not already formatted
        if ! blkid "${BLOCK_DEVICE}" &>/dev/null; then
            echo "  Formatting ${BLOCK_DEVICE} as ext4..."
            mkfs.ext4 -F "${BLOCK_DEVICE}"
        else
            echo "  ${BLOCK_DEVICE} already formatted, skipping mkfs."
        fi

        mkdir -p "${MOUNT_POINT}"
        mount "${BLOCK_DEVICE}" "${MOUNT_POINT}"

        # Persist mount across reboots
        DEVICE_UUID=$(blkid -s UUID -o value "${BLOCK_DEVICE}")
        if ! grep -q "${DEVICE_UUID}" /etc/fstab; then
            echo "UUID=${DEVICE_UUID}  ${MOUNT_POINT}  ext4  defaults,nofail,discard  0  2" >> /etc/fstab
        fi
        echo "  Mounted ${BLOCK_DEVICE} at ${MOUNT_POINT} (UUID: ${DEVICE_UUID})"
    fi
fi

# Create data subdirectories
mkdir -p "${MOUNT_POINT}/db" "${MOUNT_POINT}/models"
chmod 777 "${MOUNT_POINT}"

# ── 4. Clone repo ─────────────────────────────────────────────────────────────
echo "[4/5] Cloning repository..."

if [ -z "${REPO_URL}" ]; then
    echo -n "  Enter your GitHub repo URL (e.g. https://github.com/USER/dart_project): "
    read -r REPO_URL
fi

if [ -d "${APP_DIR}/.git" ]; then
    echo "  Repo already cloned at ${APP_DIR}, pulling latest..."
    git -C "${APP_DIR}" pull
else
    git clone "${REPO_URL}" "${APP_DIR}"
fi

# ── 5. Environment file ───────────────────────────────────────────────────────
echo "[5/5] Setting up .env file..."

if [ ! -f "${APP_DIR}/.env" ]; then
    cp "${APP_DIR}/.env.example" "${APP_DIR}/.env"
    # Set production database path (inside Block Storage)
    sed -i "s|DATABASE_URL=.*|DATABASE_URL=sqlite:////mnt/dart_data/db/dart.db|" "${APP_DIR}/.env"
    echo ""
    echo "  ┌─────────────────────────────────────────────────────────┐"
    echo "  │  .env created. EDIT IT NOW before starting the service.  │"
    echo "  │                                                           │"
    echo "  │  nano ${APP_DIR}/.env                         │"
    echo "  │                                                           │"
    echo "  │  Required: SPORTRADAR_API_KEY (if using backfill)         │"
    echo "  └─────────────────────────────────────────────────────────┘"
else
    echo "  .env already exists, skipping."
fi

# ── Firewall ──────────────────────────────────────────────────────────────────
echo "Configuring firewall (SSH only)..."
ufw --force enable
ufw allow OpenSSH
ufw reload

# ── Playwright browsers ───────────────────────────────────────────────────────
echo "Note: Playwright browsers will be installed inside Docker on first build."

echo ""
echo "========================================="
echo " Bootstrap complete!"
echo "========================================="
echo ""
echo "Next steps:"
echo "  1. Edit the .env file:"
echo "       nano ${APP_DIR}/.env"
echo ""
echo "  2. Start the service:"
echo "       cd ${APP_DIR}"
echo "       docker compose up -d --build"
echo ""
echo "  3. Check logs:"
echo "       docker compose logs -f"
echo ""
echo "  4. Run database migration:"
echo "       docker compose exec dart python main.py init-db"
echo ""
echo "  5. Seed players:"
echo "       docker compose exec dart python main.py seed-players"
