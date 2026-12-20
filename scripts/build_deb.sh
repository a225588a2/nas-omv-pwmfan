#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PUBLISH_DOCS=0

if [[ "${1:-}" == "--publish-docs" ]]; then
    PUBLISH_DOCS=1
elif [[ -n "${1:-}" ]]; then
    echo "Usage: $0 [--publish-docs]" >&2
    exit 1
fi

# Parse package metadata from debian/changelog and debian/control
PKG_NAME="$(awk '/^Package:/ {print $2; exit}' "${REPO_ROOT}/debian/control")"
VERSION="$(head -n 1 "${REPO_ROOT}/debian/changelog" | sed -nE 's/^[^(]+\(([^)]+)\).*/\1/p')"
if [[ -z "${PKG_NAME}" || -z "${VERSION}" ]]; then
    echo "ERROR: Failed to parse package name or version." >&2
    exit 1
fi

ARCH="$(awk '/^Architecture:/ {print $2; exit}' "${REPO_ROOT}/debian/control")"
SECTION="$(awk '/^Section:/ {print $2; exit}' "${REPO_ROOT}/debian/control")"
PLUGIN_SECTION="$(awk '/^XB-Plugin-Section:/ {print $2; exit}' "${REPO_ROOT}/debian/control")"
PRIORITY="$(awk '/^Priority:/ {print $2; exit}' "${REPO_ROOT}/debian/control")"
MAINTAINER="$(sed -nE 's/^Maintainer:[[:space:]]*//p' "${REPO_ROOT}/debian/control" | head -n 1)"
HOMEPAGE="$(awk '/^Homepage:/ {print $2; exit}' "${REPO_ROOT}/debian/control")"

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

PKG_ROOT="${STAGE_DIR}/pkg"
mkdir -p "${PKG_ROOT}/DEBIAN"
mkdir -p "${PKG_ROOT}/usr/share/doc/${PKG_NAME}"

# Copy payload trees and strip Python bytecode caches
cp -a "${REPO_ROOT}/usr" "${PKG_ROOT}/"
cp -a "${REPO_ROOT}/lib" "${PKG_ROOT}/"
find "${PKG_ROOT}/usr" "${PKG_ROOT}/lib" -type d -name '__pycache__' -exec rm -rf {} +
find "${PKG_ROOT}/usr" "${PKG_ROOT}/lib" -type f -name '*.pyc' -delete

# Normalize directory and file permissions
find "${PKG_ROOT}/usr" "${PKG_ROOT}/lib" -type d -exec chmod 00755 {} +
find "${PKG_ROOT}/usr" "${PKG_ROOT}/lib" -type f -exec chmod 0644 {} +

chmod 0755 "${PKG_ROOT}/usr/sbin/omv-pwmfan"
for d in \
    "${PKG_ROOT}/usr/share/openmediavault/confdb/create.d" \
    "${PKG_ROOT}/usr/share/openmediavault/confdb/delete.d" \
    "${PKG_ROOT}/usr/share/openmediavault/confdb/migrations.d"; do
    if [[ -d "${d}" ]]; then
        find "${d}" -maxdepth 1 -type f -name '*.sh' -exec chmod 0755 {} +
    fi
done

# Documentation files required by Debian policy
gzip -9nc "${REPO_ROOT}/debian/changelog" > "${PKG_ROOT}/usr/share/doc/${PKG_NAME}/changelog.Debian.gz"
cp "${REPO_ROOT}/debian/copyright" "${PKG_ROOT}/usr/share/doc/${PKG_NAME}/copyright"
chmod 0644 "${PKG_ROOT}/usr/share/doc/${PKG_NAME}/changelog.Debian.gz" "${PKG_ROOT}/usr/share/doc/${PKG_NAME}/copyright"

INSTALLED_SIZE="$(du -sk --exclude="${PKG_ROOT}/DEBIAN" "${PKG_ROOT}" | awk '{print $1}')"

# Generate DEBIAN/control
cat > "${PKG_ROOT}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Architecture: ${ARCH}
Maintainer: ${MAINTAINER}
Installed-Size: ${INSTALLED_SIZE}
Depends: openmediavault (>= 8.0), python3, smartmontools
Section: ${SECTION}
Priority: ${PRIORITY}
Homepage: ${HOMEPAGE}
Plugin-Section: ${PLUGIN_SECTION}
Description: OpenMediaVault PWM fan controller plugin
 PWM fan controller using sysfs PWM with optional HDD/NVMe/CPU temperature sources
 and software Active-Low PWM output inversion (pwm_invert).
EOF
chmod 0644 "${PKG_ROOT}/DEBIAN/control"

# Maintainer scripts and triggers
cp "${REPO_ROOT}/debian/postinst" "${PKG_ROOT}/DEBIAN/postinst"
cp "${REPO_ROOT}/debian/postrm" "${PKG_ROOT}/DEBIAN/postrm"
cp "${REPO_ROOT}/debian/triggers" "${PKG_ROOT}/DEBIAN/triggers"
chmod 0755 "${PKG_ROOT}/DEBIAN/postinst" "${PKG_ROOT}/DEBIAN/postrm"
chmod 0644 "${PKG_ROOT}/DEBIAN/triggers"

cat > "${PKG_ROOT}/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
# Stop service on package removal (matches upstream debhelper behavior)
if [ -z "$DPKG_ROOT" ] && [ "$1" = remove ] && [ -d /run/systemd/system ] ; then
	deb-systemd-invoke stop 'openmediavault-pwmfan.service' >/dev/null || true
fi
EOF
chmod 0755 "${PKG_ROOT}/DEBIAN/prerm"

# Generate DEBIAN/md5sums
(
    cd "${PKG_ROOT}"
    find . -type f ! -path './DEBIAN/*' -print0 | LC_ALL=C sort -z | xargs -0 md5sum | sed 's|  \./|  |'
) > "${PKG_ROOT}/DEBIAN/md5sums"
chmod 0644 "${PKG_ROOT}/DEBIAN/md5sums"

# Build .deb
OUT_DIR="${REPO_ROOT}/build"
mkdir -p "${OUT_DIR}"
DEB_FILE="${OUT_DIR}/${PKG_NAME}_${VERSION}_${ARCH}.deb"
dpkg-deb --build --root-owner-group "${PKG_ROOT}" "${DEB_FILE}"
echo "[BUILD OK] ${DEB_FILE}"

if [[ "${PUBLISH_DOCS}" -eq 1 ]]; then
    DOCS_DIR="${REPO_ROOT}/docs"
    mkdir -p "${DOCS_DIR}"
    cp -f "${DEB_FILE}" "${DOCS_DIR}/"
    touch "${DOCS_DIR}/.nojekyll"

    (
        cd "${DOCS_DIR}"
        dpkg-scanpackages --multiversion . > Packages
        gzip -9nc Packages > Packages.gz

        PKG_SIZE="$(stat -c%s Packages)"
        GZ_SIZE="$(stat -c%s Packages.gz)"

        {
            echo "Date: $(date -Ru)"
            echo "MD5Sum:"
            printf " %s %16d Packages\n" "$(md5sum Packages | awk '{print $1}')" "${PKG_SIZE}"
            printf " %s %16d Packages.gz\n" "$(md5sum Packages.gz | awk '{print $1}')" "${GZ_SIZE}"
            echo "SHA1:"
            printf " %s %16d Packages\n" "$(sha1sum Packages | awk '{print $1}')" "${PKG_SIZE}"
            printf " %s %16d Packages.gz\n" "$(sha1sum Packages.gz | awk '{print $1}')" "${GZ_SIZE}"
            echo "SHA256:"
            printf " %s %16d Packages\n" "$(sha256sum Packages | awk '{print $1}')" "${PKG_SIZE}"
            printf " %s %16d Packages.gz\n" "$(sha256sum Packages.gz | awk '{print $1}')" "${GZ_SIZE}"
            echo "SHA512:"
            printf " %s %16d Packages\n" "$(sha512sum Packages | awk '{print $1}')" "${PKG_SIZE}"
            printf " %s %16d Packages.gz\n" "$(sha512sum Packages.gz | awk '{print $1}')" "${GZ_SIZE}"
        } > Release
    )
    echo "[PUBLISH DOCS OK] Updated ${DOCS_DIR}/Packages, Packages.gz, and Release"
fi
