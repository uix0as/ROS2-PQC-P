설치 스크립트(tools/setup_env.sh) 사전 시험 기록 (2026-12-17)
환경: 새로 만든 Docker 컨테이너 ubuntu:24.04 (aarch64), CPU 4개(cpuset 0-3), 메모리 4GB, 일반 사용자(sudo 사용)
      Raspberry Pi 5 와 같은 종류의 환경이지만 실제 Pi 가 아니다.
setup/            단계별 설치 로그 (8단계 모두 완료)
check.txt         tools/check_env.py 결과 (6가지 시험 모두 일치)
pilot5_runs.csv   짧은 측정 5회차 (15회 모두 성공). 스크립트 동작 확인용이며 연구 결과가 아니다.
pilot5_meta.json  위 측정의 실행 정보
빌드한 플러그인 세 벌의 sha256 은 본 측정(logs/29_main200)에 쓴 것과 같았다.
