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
# win on a name clash.
#
# Safe to re-run. It never overwrites a real file, and it never repoints a
# symlink that already points somewhere else unless you pass --force.
#
# Options:
#   --vps            include entries tagged `vps` (faramir-only)
#   --dest DIR       link into DIR instead of ~/.local/bin
#   --private DIR    batcave-private checkout (default: sibling of this repo)
#   --no-private     ignore batcave-private even if it's there
#   --force          repoint existing symlinks that point elsewhere
#   --dry-run        say what would change, change nothing
#   -h, --help       show this help
#
# Exit status: 0 when every selected link is in place (or would be, with
# --dry-run); 1 when something needs a look (missing target, a real file in
# the way, a symlink pointing elsewhere without --force); 2 on bad usage.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
DEST="$HOME/.local/bin"
PRIVATE_DIR="$(dirname "$REPO_DIR")/batcave-private"
USE_PRIVATE=1
VPS=0
FORCE=0
DRY_RUN=0

usage() { sed -n '2,/^$/s/^# \{0,1\}//p' "$0"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --vps) VPS=1; shift ;;
    --dest) [[ $# -ge 2 ]] || { echo "--dest needs a directory" >&2; exit 2; }; DEST="$2"; shift 2 ;;
    --private) [[ $# -ge 2 ]] || { echo "--private needs a directory" >&2; exit 2; }; PRIVATE_DIR="$2"; shift 2 ;;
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

read_manifest() {
  local manifest="$1" root="$2" label="$3"
  local lineno=0 line name target tag extra
  local -a fields
  while IFS= read -r line || [[ -n "$line" ]]; do
    lineno=$((lineno + 1))
    line="${line%%#*}"
    read -r -a fields <<< "$line" || true
    [[ ${#fields[@]} -eq 0 ]] && continue
    name="${fields[0]}"; target="${fields[1]:-}"; tag="${fields[2]:-}"; extra="${fields[3]:-}"
    if [[ -z "$target" || -n "$extra" || ( -n "$tag" && "$tag" != "vps" ) || "$name" == */* ]]; then
      echo "ERROR: $manifest:$lineno: expected '<name> <target> [vps]'" >&2
      exit 2
    fi
    if [[ "$tag" == "vps" && $VPS -eq 0 ]]; then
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

if [[ $USE_PRIVATE -eq 1 ]]; then
  PRIVATE_DIR="$(cd "$PRIVATE_DIR" 2>/dev/null && pwd || echo "$PRIVATE_DIR")"
  if [[ -f "$PRIVATE_DIR/bin/symlinks.manifest" ]]; then
    read_manifest "$PRIVATE_DIR/bin/symlinks.manifest" "$PRIVATE_DIR" "batcave-private"
  else
    echo "  (no batcave-private manifest at $PRIVATE_DIR/bin/symlinks.manifest; public links only)"
  fi
fi

if [[ $DRY_RUN -eq 0 ]]; then
  mkdir -p "$DEST"
fi

linked=0; ok=0; problems=0

for name in "${NAMES[@]}"; do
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
    if [[ "$current" == "$target" ]]; then
      echo "  ok       $name"
      ok=$((ok + 1))
      continue
    fi
    if [[ $FORCE -eq 0 ]]; then
      echo "  DIFFERS  $name -> $current (manifest says $target; --force to repoint)"
      problems=$((problems + 1))
      continue
    fi
    [[ $DRY_RUN -eq 0 ]] && ln -sfn "$target" "$link"
    echo "  relinked $name -> $target (was $current)"
    linked=$((linked + 1))
  elif [[ -e "$link" ]]; then
    echo "  BLOCKED  $name: $link is a real file, not a symlink; left alone"
    problems=$((problems + 1))
  else
    [[ $DRY_RUN -eq 0 ]] && ln -s "$target" "$link"
    echo "  linked   $name -> $target"
    linked=$((linked + 1))
  fi
done

echo "Done: $linked linked, $ok already in place, $problems need a look."
case ":$PATH:" in
  *":$DEST:"*) ;;
  *) echo "Heads up: $DEST is not on your PATH." ;;
esac

[[ $problems -eq 0 ]]
