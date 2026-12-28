#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ ! -f .env ]; then
  cp .env.example .env
  echo "열린 .env 파일에 토스 키를 넣고 저장한 뒤 다시 실행하세요."
  open -e .env
  exit
fi
caffeinate -i python3 -m bot run --loop
