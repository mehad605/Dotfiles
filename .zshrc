# =============================================================================
# POWERLEVEL10K INSTANT PROMPT
# Must stay at/near the top of the file. Zero console output permitted.
# =============================================================================
typeset -g POWERLEVEL9K_INSTANT_PROMPT=quiet
if [[ -r "${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-${(%):-%n}.zsh" ]]; then
  source "${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-${(%):-%n}.zsh"
fi


# =============================================================================
# PATH MANAGEMENT
# Deduplicate PATH automatically. Use Zsh array syntax for clean manipulation.
# =============================================================================
typeset -U path PATH

path=(
  "$HOME/.local/bin"
  "$HOME/.cargo/bin"
  "$HOME/go/bin"
  "$HOME/.lmstudio/bin"
  "$HOME/.mimocode/bin"
  $path
)

# Optional system paths (added conditionally if directories exist)
[[ -d /opt/flutter/bin ]] && path+=(/opt/flutter/bin)
[[ -d /usr/lib/jvm/java-21-openjdk/bin ]] && path+=(/usr/lib/jvm/java-21-openjdk/bin)

# Java & Android SDK Environment Variables
export JAVA_HOME=/usr/lib/jvm/java-21-openjdk
export ANDROID_HOME="$HOME/Android/Sdk"
if [[ -d "$ANDROID_HOME" ]]; then
  [[ -d "$ANDROID_HOME/emulator" ]] && path+=("$ANDROID_HOME/emulator")
  [[ -d "$ANDROID_HOME/platform-tools" ]] && path+=("$ANDROID_HOME/platform-tools")
  [[ -d "$ANDROID_HOME/cmdline-tools/latest/bin" ]] && path+=("$ANDROID_HOME/cmdline-tools/latest/bin")
fi


# =============================================================================
# ZINIT PLUGIN MANAGER
# =============================================================================
ZINIT_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}/zinit/zinit.git"
if [[ -f "${ZINIT_HOME}/zinit.zsh" ]]; then
  source "${ZINIT_HOME}/zinit.zsh"
fi

# Prompt theme
zinit ice depth=1; zinit light romkatv/powerlevel10k

# UI & Live Autocomplete Plugins
# NOTE: zsh-autocomplete manages compinit itself; configure styles before loading.
zstyle '*:compinit' arguments -i -u -C
zstyle ':autocomplete:*' default-context history-incremental-search-backward
zstyle ':autocomplete:*' min-input 1
zstyle ':autocomplete:*' delay 0.05
zstyle ':autocomplete:*' add-semicolon no
zstyle ':autocomplete:*:*' list-lines 8
zstyle ':autocomplete:history-incremental-search-backward:*' list-lines 8
zstyle ':autocomplete:history-search-backward:*' list-lines 10

zinit light zsh-users/zsh-completions
zinit ice depth=1; zinit light marlonrichert/zsh-autocomplete

# Override zsh-autocomplete's history renderer with our sleek fzf-tab-styled version
if [[ -d "$HOME/.config/zsh/functions" ]]; then
  fpath=("$HOME/.config/zsh/functions" $fpath)
  unfunction _autocomplete__history_lines 2>/dev/null
  autoload -Uz _autocomplete__history_lines
fi

# Syntax Highlighting MUST be loaded last among UI plugins
zinit light zsh-users/zsh-syntax-highlighting

# Core Oh-My-Zsh Snippets
zinit snippet OMZL::git.zsh
zinit snippet OMZP::git
zinit snippet OMZP::sudo
zinit snippet OMZP::archlinux
zinit snippet OMZP::uv

# Powerlevel10k config
[[ ! -f ~/.p10k.zsh ]] || source ~/.p10k.zsh


# =============================================================================
# SHELL OPTIONS & HISTORY
# =============================================================================
setopt interactive_comments
setopt extended_glob         # Advanced pattern matching in zsh

# History configuration
HISTFILE=~/.zsh_history
HISTSIZE=50000
SAVEHIST=50000

setopt INC_APPEND_HISTORY
unsetopt SHARE_HISTORY
unsetopt EXTENDED_HISTORY

setopt hist_ignore_space     # Ignore commands starting with space
setopt hist_ignore_all_dups  # Delete old duplicate command when new one is logged
setopt hist_save_no_dups     # Do not write duplicate commands to disk
setopt hist_find_no_dups     # Skip duplicates when searching
setopt hist_expire_dups_first # Expire duplicates first when history limit is reached
setopt hist_reduce_blanks    # Remove superfluous blanks from history items
setopt hist_verify           # Don't execute immediately upon history expansion (!$)


# =============================================================================
# COMPLETION STYLING (Sleek fzf-tab aesthetic: no blocky highlights, subtle bar)
# =============================================================================
zstyle ':completion:*' matcher-list 'm:{a-z}={A-Za-z}'
zstyle ':completion:*' list-colors "ma=1;38;5;255;48;5;237" "${(s.:.)LS_COLORS}"
zstyle ':completion:*:history-lines' format $'%{\e[2;37m%}  ──────────────────────────────%{\e[0m%}'
zstyle ':completion:*:default' select-prompt ''


# =============================================================================
# KEYBINDINGS
# =============================================================================
autoload -Uz history-search-end
zle -N history-beginning-search-backward-end history-search-end
zle -N history-beginning-search-forward-end history-search-end

bindkey '^p' history-beginning-search-backward-end
bindkey '^n' history-beginning-search-forward-end
bindkey '^[w' kill-region
bindkey ' ' magic-space

# Live autocomplete menu navigation (consistent Up/Down, Esc/Ctrl+C keep history mode)
_zsh_live_reset_ctx() {
  typeset -g curcontext='history-incremental-search-backward:::'
}
_zsh_live_down() {
  _zsh_live_reset_ctx
  zle menu-select
}
_zsh_live_up() {
  if [[ -z $BUFFER ]]; then
    zle up-history
  else
    _zsh_live_reset_ctx
    zle menu-select
  fi
}
_zsh_live_esc() {
  _zsh_live_reset_ctx
  zle send-break 2>/dev/null || true
}
zle -N _zsh_live_down
zle -N _zsh_live_up
zle -N _zsh_live_esc

TRAPINT() {
  _zsh_live_reset_ctx
  return $(( 128 + $1 ))
}

bindkey '^[[B' _zsh_live_down                     # Down: enter live dropdown
bindkey '^[OB' _zsh_live_down
bindkey '^[[A' _zsh_live_up                       # Up: prev cmd if blank, else enter live dropdown
bindkey '^[OA' _zsh_live_up
bindkey '^I' menu-complete                        # Tab: insert/cycle top live match
bindkey '^[[Z' reverse-menu-complete              # Shift+Tab: cycle backward
bindkey -M menuselect '^I' menu-complete
bindkey -M menuselect '^[[Z' reverse-menu-complete
bindkey -M menuselect '^[[D' .backward-char '^[OD' .backward-char
bindkey -M menuselect '^[[C' .forward-char  '^[OC' .forward-char
bindkey -M menuselect '^[' send-break

# Ctrl + Up / Down: step cleanly back/forward one command in full history
# (works even while typing with the live autocomplete menu open)
bindkey '^[[1;5A' up-history
bindkey '^[[1;5B' down-history
bindkey -M menuselect '^[[1;5A' up-history
bindkey -M menuselect '^[[1;5B' down-history

# Navigation keybindings
bindkey "^[[1;5C" forward-word      # Ctrl + Right
bindkey "^[[1;5D" backward-word     # Ctrl + Left
bindkey "^[[H" beginning-of-line    # Home
bindkey "^[[F" end-of-line          # End
bindkey "^[[3~" delete-char         # Delete


# =============================================================================
# ENVIRONMENT VARIABLES
# =============================================================================
export EDITOR=micro
export VISUAL=micro
export TERMINAL=kitty
export CHROME_EXECUTABLE=brave
export PAGER=less
export LESS="-RFX"


# =============================================================================
# NVM — FAST LAZY RESOLUTION (Fast Startup)
# Pre-adds default Node bin path quietly without subshells or loading full NVM.
# =============================================================================
export NVM_DIR="$HOME/.nvm"

_nvm_resolve_default() {
  local version_file="$NVM_DIR/alias/default"
  [[ -f "$version_file" ]] || return 1

  local version
  version=$(<"$version_file")

  # Follow alias chain (e.g., default -> node -> v26.5.0)
  local max_depth=5
  while [[ $max_depth -gt 0 && -n "$version" && -f "$NVM_DIR/alias/$version" ]]; do
    version=$(<"$NVM_DIR/alias/$version")
    (( max_depth-- ))
  done

  version="${version#v}"
  local matches=()

  if [[ "$version" == "node" || "$version" == "stable" || "$version" == "default" || -z "$version" ]]; then
    matches=("$NVM_DIR"/versions/node/v*(NnOn))
  else
    matches=("$NVM_DIR"/versions/node/v"${version}"*(NnOn))
    if [[ ${#matches} -eq 0 ]]; then
      matches=("$NVM_DIR"/versions/node/v*(NnOn))
    fi
  fi

  if [[ ${#matches} -gt 0 && -d "${matches[1]}/bin" ]]; then
    echo "${matches[1]}/bin"
  fi
}

_NVM_BIN=$(_nvm_resolve_default 2>/dev/null)
if [[ -n "$_NVM_BIN" ]]; then
  path=("$_NVM_BIN" $path)
fi
unfunction _nvm_resolve_default 2>/dev/null
unset _NVM_BIN

# Lazy-load full NVM environment on demand
nvm() {
  unfunction nvm 2>/dev/null
  [ -s "$NVM_DIR/nvm.sh" ] && source "$NVM_DIR/nvm.sh"
  [ -s "$NVM_DIR/bash_completion" ] && source "$NVM_DIR/bash_completion"
  nvm "$@"
}


# =============================================================================
# FZF & ZOXIDE INTEGRATION
# =============================================================================
if command -v fzf >/dev/null 2>&1; then
  [[ -f /usr/share/fzf/completion.zsh ]] && source /usr/share/fzf/completion.zsh
  [[ -f /usr/share/fzf/key-bindings.zsh ]] && source /usr/share/fzf/key-bindings.zsh
fi

if command -v zoxide >/dev/null 2>&1; then
  eval "$(zoxide init zsh --cmd cd)"
fi


# =============================================================================
# UTILITY FUNCTIONS & DEVELOPER TOOLS
# =============================================================================

# Package Uninstaller: Removes package via pacman/paru/yay cleanly
# Optional config purging only via --purge flag
remove() {
  local purge=0 auto_yes=0
  local pkgs=()

  while [[ $# -gt 0 ]]; do
    case "$1" in
      -p|--purge) purge=1; shift ;;
      -y|--yes) auto_yes=1; shift ;;
      -h|--help)
        echo "Usage: remove [-y|--yes] [-p|--purge] <package_name...>"
        echo "Options:"
        echo "  -y, --yes    Skip pacman/AUR confirmation prompts"
        echo "  -p, --purge  Find and purge user configuration & cache directories"
        return 0
        ;;
      -*)
        echo "Unknown option: $1"
        return 1
        ;;
      *)
        pkgs+=("$1")
        shift
        ;;
    esac
  done

  if [[ ${#pkgs} -eq 0 ]]; then
    echo "❌ Error: Missing package target."
    echo "💡 Usage: remove [-y|--yes] [-p|--purge] <package_name...>"
    return 1
  fi

  local pac_cmd=(sudo pacman -Rns)
  if command -v paru >/dev/null 2>&1; then
    pac_cmd=(paru -Rns)
  elif command -v yay >/dev/null 2>&1; then
    pac_cmd=(yay -Rns)
  fi

  [[ $auto_yes -eq 1 ]] && pac_cmd+=(--noconfirm)

  for pkg in "${pkgs[@]}"; do
    echo "--------------------------------------------------------"
    echo "📦 Package removal target: \033[1;36m${pkg}\033[0m"

    # Step 1: Package removal via pacman/AUR helper
    echo "📦 Running package uninstallation..."
    "${pac_cmd[@]}" "$pkg" || { echo "🛑 Package uninstallation aborted for $pkg"; continue; }

    # Step 2: Purge user configs if --purge requested
    if [[ $purge -eq 1 ]]; then
      local targets=()
      local search_paths=(
        "$HOME/.config/$pkg"
        "$HOME/.cache/$pkg"
        "$HOME/.local/share/$pkg"
        "$HOME/.local/state/$pkg"
      )

      for target in "${search_paths[@]}"; do
        [[ -d "$target" ]] && targets+=("$target")
      done

      if [[ ${#targets} -gt 0 ]]; then
        echo "🧹 Found matching configuration & data directories:"
        for t in "${targets[@]}"; do
          echo "   • $t"
        done

        local confirm="y"
        if [[ $auto_yes -eq 0 ]]; then
          read -q "confirm?❓ Delete these user configuration directories? [y/N] "
          echo ""
        fi
        if [[ "$confirm" =~ ^[Yy]$ ]]; then
          for t in "${targets[@]}"; do
            rm -rf "$t"
          done
          echo "  ✅ User configuration & data paths removed."
        else
          echo "  ℹ️ Skipped user config removal."
        fi
      else
        echo "  ℹ️ No direct matching config directories found ($HOME/.config/$pkg, etc.)."
      fi
    fi

    echo "✅ Removal process completed for: ${pkg}"
  done
}

# Package Obliterator: Removes package, purges user config, and scrubs AUR build caches
nuke() {
  local auto_yes=0
  local pkgs=()

  while [[ $# -gt 0 ]]; do
    case "$1" in
      -y|--yes) auto_yes=1; shift ;;
      -h|--help)
        echo "Usage: nuke [-y|--yes] <package_name...>"
        echo "Options:"
        echo "  -y, --yes  Obliterate without confirmation prompts"
        return 0
        ;;
      -*)
        echo "Unknown option: $1"
        return 1
        ;;
      *)
        pkgs+=("$1")
        shift
        ;;
    esac
  done

  if [[ ${#pkgs} -eq 0 ]]; then
    echo "❌ Error: Missing package target(s)."
    echo "💡 Usage: nuke [-y|--yes] <package_name...>"
    return 1
  fi

  for pkg in "${pkgs[@]}"; do
    echo "========================================================"
    echo "🔥 PREPARING DESTRUCTIVE OBLITERATION OF: \033[1;31m${pkg}\033[0m"
    echo "========================================================"

    if [[ $auto_yes -eq 0 ]]; then
      local proceed="n"
      read -q "proceed?⚠️ Are you sure you want to NUKE ${pkg} and its configs/AUR cache? [y/N] "
      echo ""
      if [[ ! "$proceed" =~ ^[Yy]$ ]]; then
        echo "🛑 Nuke operation cancelled."
        return 1
      fi
    fi

    # Step 1: Package removal + config purge
    remove -y -p "$pkg"

    # Step 2: Clear Paru & Yay AUR build clone caches
    local aur_caches=(
      "$HOME/.cache/paru/clone/$pkg"
      "$HOME/.cache/yay/$pkg"
    )
    for ac in "${aur_caches[@]}"; do
      if [[ -d "$ac" ]]; then
        rm -rf "$ac"
        echo "  ✅ Cleared AUR build cache: $ac"
      fi
    done

    echo "💥 Nuke complete! ${pkg} and associated configs/caches wiped clean."
  done

  # Helpful reminder for orphan packages without automatic destructive removal
  local orphans=($(pacman -Qtdq 2>/dev/null))
  if [[ ${#orphans} -gt 0 ]]; then
    echo "ℹ️ Note: ${#orphans[@]} orphan package(s) detected (${orphans[*]}). Run 'pacman -Qtdq' to review."
  fi
}

# Create directory and jump into it immediately
mkcd() {
  if [[ -z "$1" ]]; then
    echo "Usage: mkcd <directory_path>"
    return 1
  fi
  mkdir -p "$1" && cd "$1"
}

# Smart Archive Extractor
extract() {
  if [[ -z "$1" ]]; then
    echo "Usage: extract <filename>"
    return 1
  fi
  if [[ -f "$1" ]]; then
    case "$1" in
      *.tar.bz2|*.tbz2) tar xjf "$1" ;;
      *.tar.gz|*.tgz)   tar xzf "$1" ;;
      *.bz2)            bunzip2 "$1" ;;
      *.rar)            unrar x "$1" ;;
      *.gz)             gunzip "$1" ;;
      *.tar)            tar xvf "$1" ;;
      *.zip)            unzip "$1" ;;
      *.Z)              uncompress "$1" ;;
      *.7z)             7z x "$1" ;;
      *.tar.xz|*.txz)   tar xJf "$1" ;;
      *)                echo "'$1' cannot be extracted via extract()" ;;
    esac
  else
    echo "'$1' is not a valid file"
  fi
}

# Move up N directories (default 1)
up() {
  local levels="${1:-1}"
  if [[ ! "$levels" =~ ^[0-9]+$ ]] || [[ "$levels" -lt 1 ]]; then
    echo "Usage: up [positive_integer]"
    return 1
  fi
  local d=""
  while [[ "$levels" -gt 0 ]]; do
    d="../$d"
    (( levels-- ))
  done
  cd "$d"
}

# Pretty-print PATH variable line-by-line
pathinfo() {
  echo "$PATH" | tr ':' '\n' | while read -r p; do
    if [[ -d "$p" ]]; then
      echo "  \033[32m✔\033[0m $p"
    else
      echo "  \033[31m✖\033[0m $p (missing)"
    fi
  done
}

# Network IP Inspector
myip() {
  echo "🌐 Local IP:  $(ip route get 1.1.1.1 2>/dev/null | awk '{print $7}')"
  echo "🌍 Public IP: $(curl -s https://ifconfig.me 2>/dev/null || echo 'Offline')"
}


# =============================================================================
# PERSONAL ALIASES
# =============================================================================
[[ -f ~/.aliases ]] && source ~/.aliases


# Added by Antigravity CLI installer
export PATH="$HOME/.local/bin:$PATH"

# WHY: Prefer system Python in `uv` to avoid downloading duplicate Python copies unless required.
# IF THIS BREAKS: Override per-command with `UV_PYTHON_PREFERENCE=managed uv ...` (see ~/my-rig/SYSTEM_NOTES.md)
export UV_PYTHON_PREFERENCE=system
