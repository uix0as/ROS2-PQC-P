#!/bin/bash
# 포스터 PDF 만들기: bash poster/build.sh [파일 이름, 기본 poster_canva]
# poster/poster.html 을 A0 세로(841 × 1189 mm) PDF로 바꾼다. Google Chrome이 필요하다.
set -e
cd "$(dirname "$0")"
NAME="${1:-poster_canva}"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
TMP="${TMPDIR:-/tmp}/poster_build_$$.pdf"
"$CHROME" --headless=new --disable-gpu --no-pdf-header-footer --print-to-pdf="$TMP" "file://$PWD/$NAME.html" 2>/dev/null
cp "$TMP" "$NAME.pdf" && rm -f "$TMP"
echo "만든 파일: $PWD/$NAME.pdf"
