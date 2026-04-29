#!/bin/bash
# Pull latest, then commit and push any local changes.
# Usage: ./sync.sh "optional commit message"

set -e

MSG="${1:-sync: $(date '+%Y-%m-%d %H:%M')}"

git pull --rebase origin main

if git diff --quiet && git diff --cached --quiet; then
  echo "Nothing to commit, already up to date."
  exit 0
fi

git add -A
git commit -m "$MSG"
git push origin main
echo "Done."
