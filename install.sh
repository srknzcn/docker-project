#!/usr/bin/env bash

set -Eeuo pipefail

readonly REPOSITORY_URL="https://github.com/srknzcn/docker-project.git"
readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
readonly CODEX_ROOT="${CODEX_HOME:-${HOME}/.codex}"
readonly CLAUDE_ROOT="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}"
readonly CODEX_SKILL="${CODEX_ROOT}/skills/docker-project"
readonly CLAUDE_SKILL="${CLAUDE_ROOT}/skills/docker-project"
readonly DEFAULT_INSTALL_DIR="${HOME}/.local/share/docker-project"
readonly REQUESTED_INSTALL_DIR="${DOCKER_PROJECT_INSTALL_DIR:-${DEFAULT_INSTALL_DIR}}"

fail() {
  printf 'docker-project installer: %s\n' "$1" >&2
  exit 1
}

physical_directory() {
  (cd -- "$1" 2>/dev/null && pwd -P)
}

is_docker_project_checkout() {
  local directory="$1"

  [[ -d "${directory}" ]] || return 1
  git -C "${directory}" rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 1
  [[ -f "${directory}/SKILL.md" ]] || return 1
  grep -Eq '^name:[[:space:]]+docker-project[[:space:]]*$' "${directory}/SKILL.md"
}

choose_install_directory() {
  local requested_physical=""

  if [[ -d "${REQUESTED_INSTALL_DIR}" ]]; then
    requested_physical="$(physical_directory "${REQUESTED_INSTALL_DIR}")"
  fi

  if [[ -n "${DOCKER_PROJECT_INSTALL_DIR:-}" && "${requested_physical}" == "${SCRIPT_DIR}" ]]; then
    printf '%s\n' "${SCRIPT_DIR}"
  elif is_docker_project_checkout "${CODEX_SKILL}"; then
    physical_directory "${CODEX_SKILL}"
  elif is_docker_project_checkout "${CLAUDE_SKILL}"; then
    physical_directory "${CLAUDE_SKILL}"
  elif [[ "${SCRIPT_DIR}" == "$(physical_directory "$(dirname -- "${CODEX_SKILL}")" 2>/dev/null || true)/docker-project" ]]; then
    printf '%s\n' "${SCRIPT_DIR}"
  elif [[ "${SCRIPT_DIR}" == "$(physical_directory "$(dirname -- "${CLAUDE_SKILL}")" 2>/dev/null || true)/docker-project" ]]; then
    printf '%s\n' "${SCRIPT_DIR}"
  else
    printf '%s\n' "${REQUESTED_INSTALL_DIR}"
  fi
}

ensure_checkout() {
  local install_directory="$1"
  local source_remote="${REPOSITORY_URL}"

  if [[ "$(physical_directory "${SCRIPT_DIR}")" == "$(physical_directory "${install_directory}" 2>/dev/null || true)" ]]; then
    return
  fi

  if [[ -e "${install_directory}" || -L "${install_directory}" ]]; then
    is_docker_project_checkout "${install_directory}" || \
      fail "${install_directory} mevcut fakat geçerli bir docker-project checkout'u değil. Dosya silinmedi."
    return
  fi

  if git -C "${SCRIPT_DIR}" remote get-url origin >/dev/null 2>&1; then
    source_remote="$(git -C "${SCRIPT_DIR}" remote get-url origin)"
  fi

  mkdir -p -- "$(dirname -- "${install_directory}")"
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    gh repo clone srknzcn/docker-project "${install_directory}" || \
      fail "Repository GitHub CLI ile clone edilemedi. 'gh auth status' çıktısını kontrol et."
  else
    git clone --quiet -- "${source_remote}" "${install_directory}" || \
      fail "Repository clone edilemedi. Private repository erişimini 'gh auth status' ile kontrol et."
  fi
}

ensure_skill_link() {
  local target="$1"
  local install_directory="$2"
  local target_physical=""
  local install_physical=""

  install_physical="$(physical_directory "${install_directory}")"

  if [[ -d "${target}" ]]; then
    target_physical="$(physical_directory "${target}")"
    if [[ "${target_physical}" == "${install_physical}" ]]; then
      return
    fi
  fi

  if [[ -e "${target}" || -L "${target}" ]]; then
    fail "${target} zaten mevcut ve farklı bir konuma işaret ediyor. Dosya silinmedi."
  fi

  mkdir -p -- "$(dirname -- "${target}")"
  ln -s -- "${install_physical}" "${target}"
}

main() {
  local install_directory=""
  local updater=""

  command -v git >/dev/null 2>&1 || fail "git bulunamadı."
  command -v python3 >/dev/null 2>&1 || fail "python3 bulunamadı."

  install_directory="$(choose_install_directory)"
  ensure_checkout "${install_directory}"
  install_directory="$(physical_directory "${install_directory}")"
  updater="${install_directory}/scripts/update_skill.sh"

  [[ -f "${updater}" ]] || fail "Güncelleme scripti bulunamadı: ${updater}"
  chmod +x "${updater}"

  ensure_skill_link "${CODEX_SKILL}" "${install_directory}"
  ensure_skill_link "${CLAUDE_SKILL}" "${install_directory}"

  python3 "${install_directory}/scripts/install_session_hooks.py" \
    --updater "${updater}" \
    --codex-config "${CODEX_ROOT}/hooks.json" \
    --claude-config "${CLAUDE_ROOT}/settings.json"

  printf 'docker-project kuruldu: %s\n' "${install_directory}"
  printf 'Codex ve Claude Code SessionStart otomatik güncelleme hook\x27ları etkinleştirildi.\n'
  printf 'Yeni oturum açmadan önce Codex /hooks ekranından hook\x27u güvenilir olarak onayla.\n'
}

main "$@"
