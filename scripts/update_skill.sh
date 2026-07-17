#!/usr/bin/env bash

set -u

readonly SKILL_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
readonly LOCK_DIRECTORY="${TMPDIR:-/tmp}/docker-project-update-${UID:-user}.lock"

VERBOSE=0

log() {
  if [[ "${VERBOSE}" -eq 1 ]]; then
    printf '%s\n' "$1"
  fi
}

fail_open() {
  if [[ "${VERBOSE}" -eq 1 ]]; then
    printf 'docker-project update: %s\n' "$1" >&2
    exit 1
  fi
  exit 0
}

parse_arguments() {
  case "${1:---quiet}" in
    --quiet)
      VERBOSE=0
      ;;
    --verbose)
      VERBOSE=1
      ;;
    *)
      fail_open "bilinmeyen seçenek: $1"
      ;;
  esac

  if [[ "$#" -gt 1 ]]; then
    fail_open "yalnızca --quiet veya --verbose kullanılabilir"
  fi
}

acquire_lock() {
  local stale_lock=""

  if mkdir "${LOCK_DIRECTORY}" 2>/dev/null; then
    return 0
  fi

  stale_lock="$(find "${LOCK_DIRECTORY}" -prune -type d -mmin +5 -print 2>/dev/null)"
  if [[ -n "${stale_lock}" ]]; then
    rmdir "${LOCK_DIRECTORY}" 2>/dev/null || return 1
    mkdir "${LOCK_DIRECTORY}" 2>/dev/null
    return $?
  fi

  return 1
}

main() {
  local status_output=""

  parse_arguments "$@"
  command -v git >/dev/null 2>&1 || fail_open "git bulunamadı"
  git -C "${SKILL_ROOT}" rev-parse --is-inside-work-tree >/dev/null 2>&1 || \
    fail_open "kurulum bir Git checkout'u değil"

  if ! acquire_lock; then
    log "Başka bir docker-project güncellemesi çalışıyor; bu çalıştırma atlandı."
    exit 0
  fi
  trap 'rmdir "${LOCK_DIRECTORY}" 2>/dev/null || true' EXIT

  status_output="$(git -C "${SKILL_ROOT}" status --porcelain --untracked-files=normal 2>/dev/null)" || \
    fail_open "çalışma ağacı durumu okunamadı"
  if [[ -n "${status_output}" ]]; then
    fail_open "yerel değişiklikler bulundu; otomatik güncelleme atlandı"
  fi

  if ! GIT_TERMINAL_PROMPT=0 git -C "${SKILL_ROOT}" pull --ff-only --quiet; then
    fail_open "git pull başarısız; ağ ve repository yetkisini kontrol et"
  fi

  log "docker-project güncel: ${SKILL_ROOT}"
}

main "$@"
