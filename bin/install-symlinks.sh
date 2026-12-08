#!/usr/bin/env bash
# install-symlinks.sh — link the Batcave command wrappers into ~/.local/bin.
#
# Setting up a new machine used to mean hand-creating ~28 symlinks. Now it's:
#   git clone .../batcave && git clone .../batcave-private   (side by side)
#   ./batcave/bin/install-symlinks.sh            # laptop / WSL
#   ./batcave/bin/install-symlinks.sh --vps      # faramir: adds the VPS-only links
#   then put your keys in ~/.env.sh
#
# What gets linked comes from bin/symlinks.manifest in this repo, plus
# bin/symlinks.manifest in batcave-private when that repo is found (by default
# the sibling directory ../batcave-private). Private entries are read last and
# win on a name clash. If batcave-private is there but has no manifest yet, a
# link that already points into it (faramir's telemetry shims) is kept, even
# with --force; once its manifest exists, the manifests decide.
#
# Without --vps, a link that already points at an entry's vps-only version
# (faramir's telemetry shims, say) is reported as VPS-ONLY and left alone, even
# with --force: forgetting --vps on faramir must not quietly swap them out. To
# use the regular version on another machine, delete the link and re-run.
#
# Rebuilding faramir: bootstrap-vps.sh links todoist to the public wrapper, so
# run this afterwards with --vps --force to put the private shims back.
#
# Safe to re-run. A link that already resolves to the right file is left as is,
# however it was written. A dangling link is repointed. A link to somewhere
# else is only repointed with --force, and a real file in the way is only
# replaced with --force (it is moved aside to <name>.bak first). A directory
# in the way is never touched.
#
# Options:
#   --vps            include entries tagged `vps` (faramir-only)
#   --dest DIR       link into DIR instead of ~/.local/bin
#   --private DIR    batcave-private checkout (default: sibling of this repo)
#   --no-private     ignore batcave-private even if it's there
#   --force          repoint links that point elsewhere; move real files aside
#   --dry-run        say what would change, change nothing
#   -h, --help       show this help
#
# Exit status: 0 when every selected link is in place (or would be, with
# --dry-run); 1 when something needs a look (missing target, something in the
# way that --force would fix, a directory in the way); 2 on bad usage.
#
# Needs bash 4+ and GNU readlink (Linux, WSL).

set -euo pipefail

if (( BASH_VERSINFO[0] < 4 )); then
  echo "ERROR: needs bash 4 or newer (this is bash $BASH_VERSION)" >&2
  exit 2
fi

REPO_DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
DEST="$HOME/.local/bin"
PRIVATE_DIR="$(dirname "$REPO_DIR")/batcave-private"
PRIVATE_GIVEN=0
USE_PRIVATE=1
VPS=0
FORCE=0
DRY_RUN=0

usage() { sed -n '2,/^$/s/^# \{0,1\}//p' "$0"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --vps) VPS=1; shift ;;
    --dest) [[ $# -ge 2 ]] || { echo "--dest needs a directory" >&2; exit 2; }; DEST="$2"; shift 2 ;;
    --private) [[ $# -ge 2 ]] || { echo "--private needs a directory" >&2; exit 2; }; PRIVATE_DIR="$2"; PRIVATE_GIVEN=1; shift 2 ;;
    --no-private) USE_PRIVATE=0; shift ;;
    --force) FORCE=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
done

# Ordered list of names, plus name -> absolute target. Later manifests win.
declare -a NAMES=()
declare -A TARGETS=()
declare -A SOURCES=()
declare -A VPS_SKIPPED=()   # name -> target of a vps entry skipped for lack of --vps

read_manifest() {
  local manifest="$1" root="$2" label="$3"
  local lineno=0 line name target tag extra
  local -a fields
  while IFS= read -r line || [[ -n "$line" ]]; do
    lineno=$((lineno + 1))
    line="${line%%#*}"
    line="${line//$'\r'/}"     # tolerate CRLF (a Windows-side checkout)
    read -r -a fields <<< "$line" || true
    [[ ${#fields[@]} -eq 0 ]] && continue
    name="${fields[0]}"; target="${fields[1]:-}"; tag="${fields[2]:-}"; extra="${fields[3]:-}"
    if [[ -z "$target" || -n "$extra" || ( -n "$tag" && "$tag" != "vps" ) || "$name" == */* ]]; then
      echo "ERROR: $manifest:$lineno: expected '<name> <target> [vps]'" >&2
      exit 2
    fi
    if [[ "$tag" == "vps" && $VPS -eq 0 ]]; then
      VPS_SKIPPED[$name]="$root/$target"
      continue
    fi
    if [[ -n "${TARGETS[$name]+x}" ]]; then
      echo "  note: $name comes from $label (overrides ${SOURCES[$name]})"
    else
      NAMES+=("$name")
    fi
    TARGETS[$name]="$root/$target"
    SOURCES[$name]="$label"
  done < "$manifest"
}

PUBLIC_MANIFEST="$REPO_DIR/bin/symlinks.manifest"
if [[ ! -f "$PUBLIC_MANIFEST" ]]; then
  echo "ERROR: manifest not found: $PUBLIC_MANIFEST" >&2
  exit 2
fi

echo "Linking Batcave commands into $DEST$([[ $VPS -eq 1 ]] && echo ' (with VPS-only links)')$([[ $DRY_RUN -eq 1 ]] && echo ' [dry run]')"
read_manifest "$PUBLIC_MANIFEST" "$REPO_DIR" "batcave"

if [[ $PRIVATE_GIVEN -eq 1 && ! -d "$PRIVATE_DIR" ]]; then
  echo "ERROR: --private directory not found: $PRIVATE_DIR" >&2
  exit 2
fi
PRIVATE_REAL="$(readlink -f "$PRIVATE_DIR" 2>/dev/null || echo "$PRIVATE_DIR")"

PRIVATE_READ=0
if [[ $USE_PRIVATE -eq 1 ]]; then
  PRIVATE_DIR="$PRIVATE_REAL"
  if [[ -f "$PRIVATE_DIR/bin/symlinks.manifest" ]]; then
    PRIVATE_READ=1
    read_manifest "$PRIVATE_DIR/bin/symlinks.manifest" "$PRIVATE_DIR" "batcave-private"
  else
    echo "  (no batcave-private manifest at $PRIVATE_DIR/bin/symlinks.manifest; public links only)"
  fi
fi

if [[ $DRY_RUN -eq 0 ]]; then
  mkdir -p "$DEST"
fi

linked=0; ok=0; problems=0

replace_with_link() {  # replace whatever is at $link with a symlink to $target
  [[ $DRY_RUN -eq 1 ]] && return 0
  ln -sfn "$target" "$link"
}

for name in ${NAMES[@]+"${NAMES[@]}"}; do
  target="${TARGETS[$name]}"
  link="$DEST/$name"

  if [[ ! -e "$target" ]]; then
    echo "  MISSING  $name: target not found: $target"
    problems=$((problems + 1))
    continue
  fi
  [[ -x "$target" ]] || echo "  warning: $target is not executable (chmod +x it)"

  if [[ -L "$link" ]]; then
    current="$(readlink "$link")"
    resolved="$(readlink -f "$link" 2>/dev/null || true)"
    if [[ -n "$resolved" && "$resolved" == "$(readlink -f "$target")" ]]; then
      echo "  ok       $name"
      ok=$((ok + 1))
    elif [[ ! -e "$link" ]]; then
      replace_with_link
      echo "  relinked $name -> $target (was dangling: $current)"
      linked=$((linked + 1))
    elif [[ $USE_PRIVATE -eq 1 && $PRIVATE_READ -eq 0 && "$resolved" == "$PRIVATE_REAL"/* ]]; then
      echo "  kept     $name -> $current (batcave-private version)"
      ok=$((ok + 1))
    elif [[ -n "${VPS_SKIPPED[$name]+x}" && "$resolved" == "$(readlink -f "${VPS_SKIPPED[$name]}")" ]]; then
      echo "  VPS-ONLY $name -> $current (the --vps version; left alone even with --force."
      echo "           On the VPS, add --vps. Elsewhere, delete the link and re-run to get $target)"
      problems=$((problems + 1))
    elif [[ $FORCE -eq 1 ]]; then
      replace_with_link
      echo "  relinked $name -> $target (was $current)"
      linked=$((linked + 1))
    else
      echo "  DIFFERS  $name -> $current (manifest says $target; --force to repoint)"
      problems=$((problems + 1))
    fi
  elif [[ -d "$link" ]]; then
    echo "  BLOCKED  $name: $link is a directory; left alone"
    problems=$((problems + 1))
  elif [[ -e "$link" ]]; then
    if [[ $FORCE -eq 1 ]]; then
      backup="$link.bak"; n=1
      while [[ -e "$backup" || -L "$backup" ]]; do backup="$link.bak.$n"; n=$((n + 1)); done
      if [[ $DRY_RUN -eq 0 ]]; then
        mv "$link" "$backup"
        ln -s "$target" "$link"
      fi
      echo "  replaced $name -> $target (old file moved to $(basename "$backup"))"
      linked=$((linked + 1))
    else
      echo "  BLOCKED  $name: $link is a real file, not a symlink (--force moves it to $name.bak)"
      problems=$((problems + 1))
    fi
  else
    replace_with_link
    echo "  linked   $name -> $target"
    linked=$((linked + 1))
  fi
done

echo "Done: $linked linked, $ok already in place, $problems need a look."
if [[ "$REPO_DIR" != "/home/kyle/projects/batcave" ]]; then
  echo "Heads up: some wrappers hard-code /home/kyle/projects/batcave (and ~/vault);"
  echo "          from $REPO_DIR those few won't run until that path exists."
fi
case ":$PATH:" in
  *":$DEST:"*) ;;
  *) echo "Heads up: $DEST is not on your PATH." ;;
esac

[[ $problems -eq 0 ]]
