#!/usr/bin/env bash
# ينشر محتوى مجلد dist كفرع يتيم gh-pages فقط. لا يلمس main ولا أي فرع آخر ولا ملفاته.
# الاستخدام:  site/publish.sh <dist_dir> <remote_url>
set -euo pipefail

DIST="${1:?dist directory required}"
REMOTE="${2:?remote url required}"
TARGET_BRANCH="gh-pages"   # ثابت عمداً: لا يُقبل اسم فرع من الخارج

[ -f "$DIST/index.html" ] || { echo "dist/index.html missing" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cp -R "$DIST"/. "$WORK"/
cd "$WORK"

git init -q -b "$TARGET_BRANCH"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -A
git commit -q -m "Deploy standalone risk page"
# دفع قسري إلى gh-pages حصراً (فرع منشور لا يحمل شيفرة المشروع)
git push --force "$REMOTE" "HEAD:refs/heads/$TARGET_BRANCH"
echo "Published to $TARGET_BRANCH"
