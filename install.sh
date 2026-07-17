#!/usr/bin/env bash

set -Eeuo pipefail

resolve_script_directory() {
  local source_path="${BASH_SOURCE[0]:-}"
  local candidate=""

  [[ -n "${source_path}" && -f "${source_path}" ]] || return 0
  candidate="$(cd -- "$(dirname -- "${source_path}")" && pwd -P)"
  [[ -f "${candidate}/SKILL.md" ]] || return 0
  grep -Eq '^name:[[:space:]]+docker-project[[:space:]]*$' "${candidate}/SKILL.md" || return 0
  printf '%s\n' "${candidate}"
}

readonly REPOSITORY_URL="${DOCKER_PROJECT_REPOSITORY_URL:-https://github.com/srknzcn/docker-project.git}"
readonly SCRIPT_DIR="$(resolve_script_directory)"
readonly CODEX_ROOT="${CODEX_HOME:-${HOME}/.codex}"
readonly CLAUDE_ROOT="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}"
readonly CODEX_SKILL="${CODEX_ROOT}/skills/docker-project"
readonly CLAUDE_SKILL="${CLAUDE_ROOT}/skills/docker-project"
readonly DEFAULT_INSTALL_DIR="${HOME}/.local/share/docker-project"
readonly REQUESTED_INSTALL_DIR="${DOCKER_PROJECT_INSTALL_DIR:-${DEFAULT_INSTALL_DIR}}"

INSTALL_CODEX=0
INSTALL_CLAUDE=0
CODEX_DETECTED=0
CLAUDE_DETECTED=0

fail() {
  printf 'docker-project installer: %s\n' "$1" >&2
  exit 1
}

detect_agents() {
  if command -v codex >/dev/null 2>&1 || \
    [[ -d "${CODEX_ROOT}" || -d "/Applications/Codex.app" || -d "${HOME}/Applications/Codex.app" ]]; then
    CODEX_DETECTED=1
  fi

  if command -v claude >/dev/null 2>&1 || [[ -d "${CLAUDE_ROOT}" ]]; then
    CLAUDE_DETECTED=1
  fi
}

detection_label() {
  if [[ "$1" -eq 1 ]]; then
    printf 'kurulu bulundu'
  else
    printf 'bulunamadı'
  fi
}

select_agents() {
  local choice="${DOCKER_PROJECT_AGENTS:-}"
  local normalized=""
  local interactive=0

  printf 'Agent tespiti:\n' >&2
  printf '  [x] 1) Codex (%s)\n' "$(detection_label "${CODEX_DETECTED}")" >&2
  printf '  [x] 2) Claude Code (%s)\n' "$(detection_label "${CLAUDE_DETECTED}")" >&2

  if [[ -z "${choice}" && ( -t 1 || -t 2 ) && -r /dev/tty && -w /dev/tty ]]; then
    interactive=1
  elif [[ -z "${choice}" ]]; then
    choice="both"
    printf 'İnteraktif terminal bulunamadı; varsayılan olarak ikisi seçildi.\n' >&2
  fi

  while true; do
    if [[ "${interactive}" -eq 1 ]]; then
      printf 'Kurulum seçimi [Enter=ikisi, 1=Codex, 2=Claude Code, q=iptal]: ' >/dev/tty
      IFS= read -r choice </dev/tty || choice=""
    fi

    normalized="$(printf '%s' "${choice}" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')"
    case "${normalized}" in
      ""|both|all|1,2|2,1|12|21)
        INSTALL_CODEX=1
        INSTALL_CLAUDE=1
        return 0
        ;;
      1|codex)
        INSTALL_CODEX=1
        INSTALL_CLAUDE=0
        return 0
        ;;
      2|claude|claude-code|claudecode)
        INSTALL_CODEX=0
        INSTALL_CLAUDE=1
        return 0
        ;;
      q|quit|cancel|iptal|0)
        printf 'Kurulum iptal edildi.\n' >&2
        return 2
        ;;
      *)
        if [[ "${interactive}" -eq 0 ]]; then
          fail "DOCKER_PROJECT_AGENTS değeri both, codex veya claude olmalı."
        fi
        printf 'Geçersiz seçim. 1, 2, Enter veya q kullan.\n' >/dev/tty
        ;;
    esac
  done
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

  if [[ -n "${SCRIPT_DIR}" && -n "${requested_physical}" && "${requested_physical}" == "${SCRIPT_DIR}" ]]; then
    printf '%s\n' "${SCRIPT_DIR}"
  elif [[ "${INSTALL_CODEX}" -eq 1 ]] && is_docker_project_checkout "${CODEX_SKILL}"; then
    physical_directory "${CODEX_SKILL}"
  elif [[ "${INSTALL_CLAUDE}" -eq 1 ]] && is_docker_project_checkout "${CLAUDE_SKILL}"; then
    physical_directory "${CLAUDE_SKILL}"
  else
    printf '%s\n' "${REQUESTED_INSTALL_DIR}"
  fi
}

ensure_checkout() {
  local install_directory="$1"
  local source_remote="${REPOSITORY_URL}"

  if [[ -n "${SCRIPT_DIR}" && "${SCRIPT_DIR}" == "$(physical_directory "${install_directory}" 2>/dev/null || true)" ]]; then
    return
  fi

  if [[ -e "${install_directory}" || -L "${install_directory}" ]]; then
    is_docker_project_checkout "${install_directory}" || \
      fail "${install_directory} mevcut fakat geçerli bir docker-project checkout'u değil. Dosya silinmedi."
    return
  fi

  if [[ -n "${SCRIPT_DIR}" ]] && git -C "${SCRIPT_DIR}" remote get-url origin >/dev/null 2>&1; then
    source_remote="$(git -C "${SCRIPT_DIR}" remote get-url origin)"
  fi

  mkdir -p -- "$(dirname -- "${install_directory}")"
  git clone --quiet -- "${source_remote}" "${install_directory}" || \
    fail "Repository clone edilemedi. Ağ bağlantısını ve Git kurulumunu kontrol et."
  is_docker_project_checkout "${install_directory}" || \
    fail "Clone edilen repository geçerli bir docker-project checkout'u değil."
}

check_skill_link() {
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
}

ensure_skill_link() {
  local target="$1"
  local install_directory="$2"
  local install_physical=""

  install_physical="$(physical_directory "${install_directory}")"
  if [[ -d "${target}" && "$(physical_directory "${target}")" == "${install_physical}" ]]; then
    return
  fi

  mkdir -p -- "$(dirname -- "${target}")"
  ln -s -- "${install_physical}" "${target}"
}

main() {
  local selection_status=0
  local install_directory=""
  local updater=""
  local selected_names=""
  local hook_args=()

  detect_agents
  if select_agents; then
    :
  else
    selection_status=$?
    if [[ "${selection_status}" -eq 2 ]]; then
      return 0
    fi
    return "${selection_status}"
  fi

  command -v git >/dev/null 2>&1 || fail "git bulunamadı."
  command -v python3 >/dev/null 2>&1 || fail "python3 bulunamadı."

  install_directory="$(choose_install_directory)"
  ensure_checkout "${install_directory}"
  install_directory="$(physical_directory "${install_directory}")"
  updater="${install_directory}/scripts/update_skill.sh"

  [[ -f "${updater}" ]] || fail "Güncelleme scripti bulunamadı: ${updater}"
  chmod +x "${updater}"

  if [[ "${INSTALL_CODEX}" -eq 1 ]]; then
    check_skill_link "${CODEX_SKILL}" "${install_directory}"
  fi
  if [[ "${INSTALL_CLAUDE}" -eq 1 ]]; then
    check_skill_link "${CLAUDE_SKILL}" "${install_directory}"
  fi

  hook_args=(--updater "${updater}")
  if [[ "${INSTALL_CODEX}" -eq 1 ]]; then
    ensure_skill_link "${CODEX_SKILL}" "${install_directory}"
    hook_args+=(--codex-config "${CODEX_ROOT}/hooks.json")
    selected_names="Codex"
  fi
  if [[ "${INSTALL_CLAUDE}" -eq 1 ]]; then
    ensure_skill_link "${CLAUDE_SKILL}" "${install_directory}"
    hook_args+=(--claude-config "${CLAUDE_ROOT}/settings.json")
    if [[ -n "${selected_names}" ]]; then
      selected_names="${selected_names} ve Claude Code"
    else
      selected_names="Claude Code"
    fi
  fi

  python3 "${install_directory}/scripts/install_session_hooks.py" "${hook_args[@]}"

  printf 'docker-project kuruldu: %s\n' "${install_directory}"
  printf 'Kurulan agentlar: %s\n' "${selected_names}"
  printf 'Seçilen agentların SessionStart otomatik güncelleme hook\x27ları etkinleştirildi.\n'
  if [[ "${INSTALL_CODEX}" -eq 1 ]]; then
    printf 'Yeni Codex oturumu açmadan önce /hooks ekranından hook\x27u güvenilir olarak onayla.\n'
  fi
}

main "$@"
