#!/usr/bin/env bash
set -euo pipefail

if [ -d .git ]; then
  echo "✓ Git 仓库已存在，跳过初始化"
  exit 0
fi

git init -b main >/dev/null 2>&1 || git init >/dev/null 2>&1
git config user.name "${GIT_USER_NAME:-DevBox Builder}"
git config user.email "${GIT_USER_EMAIL:-builder@example.invalid}"
git add .
git commit -m "chore: initial shizuku-easytier-adb spec"
echo "✓ Git 初始化完成"
