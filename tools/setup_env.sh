#!/usr/bin/env bash
# setup_env.sh — 측정 환경을 처음부터 만든다 (Ubuntu 24.04, aarch64: Raspberry Pi 5 또는 Docker).
#
# 무엇을 하나 (노트북에서 손으로 한 절차를 순서대로 묶은 것. 연구 노트 6, 7, 20, 21, 25절)
#   1. 필요한 패키지 설치
#   2. pqsec-dds v0.1.0 받기 (커밋 값 확인)
#   3. OpenSSL 3.5.0 + liboqs 0.13.0 + oqs-provider 0.9.0 빌드 (원본 스크립트 그대로)
#   4. 시험용 인증서 만들기 (원본 스크립트 그대로)
#   5. CycloneDDS 0.10.5 배포용(Release) 빌드 (원본 스크립트 그대로)
#   6. 플러그인 세 벌을 배포용 + 단계 시각 계측으로 빌드
#   7. 암호 연산 벤치마크 프로그램과 참여자 수 실험용 프로그램 빌드
#   8. 플러그인 내장 측정이 쓰는 파일 준비
#
# 원본에서 벗어나는 지점 (전부 연구 노트에 근거가 있다)
#   - lib64 연결 하나 추가: 원본 스크립트가 x86_64 기준이라 aarch64에서 필요 (7절)
#   - 플러그인 빌드 때 환경 변수 CMAKE_BUILD_TYPE=Release: 원본 스크립트의 -t 옵션이 동작하지 않음 (20절)
#   - 계측 코드(instrumentation/, patches/0002)와 인증서 확인 복원(patches/0001, 검증 포함 빌드만)
#   pqsec-dds 소스는 빌드할 때만 잠시 고치고, 끝나면 원래대로 되돌린다.
#
# 사용법:  bash tools/setup_env.sh [--log-dir 폴더] [--from 단계번호]
#   끝난 단계는 기억해 두고 건너뛴다. 중간에 멈췄으면 같은 명령을 다시 실행하면 된다.
#   --from N 은 N번 단계부터 다시 한다.
#   관리자 권한이 필요한 명령(sudo)이 있어 처음에 암호를 물을 수 있다.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # 이 저장소의 위치
LOG_DIR="$REPO/logs/setup_$(hostname -s 2>/dev/null || echo host)"
FROM=0
while [ $# -gt 0 ]; do
    case "$1" in
        --log-dir) LOG_DIR="$2"; shift 2;;
        --from) FROM="$2"; shift 2;;
        *) echo "모르는 옵션: $1"; exit 2;;
    esac
done

PQSEC=/opt/pqsec-dds
PQSEC_TAG=v0.1.0
PQSEC_COMMIT=7a326187ac1aa33f73c8829f79b4db3d44bdb003
OQS=/opt/oqs_openssl3
CYCLONE=/opt/release/cyclonedds_install
BUILDS=/opt/builds_release_pqm
STATE=/opt/pqm_setup_state        # 끝난 단계를 적어 두는 곳
export USER="${USER:-$(id -un)}"  # 원본 스크립트가 chown $USER 를 쓴다

mkdir -p "$LOG_DIR"
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
die() { echo "중단: $*" >&2; exit 1; }
load_openssl_env() { set +u; source "$OQS/setup_env.sh" >/dev/null; set -u; }

# run_step 번호 이름 함수 : 이미 끝난 단계면 건너뛰고, 아니면 실행해서 로그를 남긴다
run_step() {
    local n="$1" name="$2" fn="$3" log="$LOG_DIR/$(printf '%02d' "$1")_$2.log"
    if [ "$n" -ge "$FROM" ] && [ "$FROM" -gt 0 ]; then rm -f "$STATE/$n.done"; fi
    if [ -f "$STATE/$n.done" ]; then echo "[$n] $name: 이미 끝남 (건너뜀)"; return; fi
    say "[$n] $name 시작 (로그: $log)"
    local t0=$SECONDS
    if ( set -euo pipefail; "$fn" ) > >(tee "$log") 2>&1; then
        touch "$STATE/$n.done"
        echo "[$n] $name: 완료 ($((SECONDS - t0))초)"
    else
        die "[$n] $name 실패. 로그의 마지막 부분을 확인: $log"
    fi
}

# ---------- 0. 사전 확인 ----------
say "[0] 사전 확인"
[ "$(uname -m)" = "aarch64" ] || die "aarch64 가 아님: $(uname -m)"
grep -q 'VERSION_ID="24.04"' /etc/os-release || die "Ubuntu 24.04 가 아님"
command -v sudo >/dev/null || die "sudo 가 없음"
sudo -v || die "관리자 권한을 얻지 못함"
sudo mkdir -p "$STATE" /opt/out /opt/tools /opt/release "$BUILDS"
sudo chown "$USER" "$STATE" /opt/out /opt/tools /opt/release "$BUILDS"
free_gb=$(df -BG --output=avail /opt | tail -1 | tr -dc '0-9')
[ "$free_gb" -ge 8 ] || die "/opt 의 남은 용량이 부족함: ${free_gb}GB (8GB 이상 필요)"
echo "기계: $(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo '(모델 정보 없음)'), CPU $(nproc)개, 메모리 $(awk '/MemTotal/{printf "%.1f GB", $2/1048576}' /proc/meminfo), 남은 용량 ${free_gb}GB"

# ---------- 1. 패키지 ----------
step_packages() {
    sudo apt-get update
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
        build-essential cmake ninja-build git perl pkg-config libssl-dev libcunit1-dev \
        ca-certificates python3 file
    gcc --version | head -1; cmake --version | head -1
}

# ---------- 2. pqsec-dds 소스 ----------
step_source() {
    if [ ! -d "$PQSEC/.git" ]; then
        sudo mkdir -p "$PQSEC"; sudo chown "$USER" "$PQSEC"
        git clone --branch "$PQSEC_TAG" https://github.com/qursa-uc3m/pqsec-dds.git "$PQSEC"
    fi
    local head; head=$(git -C "$PQSEC" rev-parse HEAD)
    echo "받은 커밋: $head"
    [ "$head" = "$PQSEC_COMMIT" ] || die "커밋이 기대값($PQSEC_COMMIT)과 다름"
    [ -z "$(git -C "$PQSEC" status --short)" ] || die "소스가 원본과 다름"
}

# ---------- 3. OpenSSL + liboqs + oqs-provider ----------
step_oqs() {
    cd "$PQSEC"
    # 원본 스크립트는 aarch64 에서 마지막 확인 단계가 실패한다(lib64 가 없어서). 실패해도 계속 가서
    # 아래에서 연결을 만들고 직접 확인한다. 확인이 실패하면 거기서 멈춘다.
    ./scripts/build_oqs.sh -f || echo "(build_oqs.sh 종료 코드 $? : 아래에서 원인을 확인한다)"
    if [ -d "$OQS/.local/lib" ] && [ ! -e "$OQS/.local/lib64" ]; then
        ln -s lib "$OQS/.local/lib64"
        echo "조치: $OQS/.local/lib64 -> lib 연결을 만들었다"
    fi
    [ -e /usr/local/bin/oqs_openssl3 ] || sudo ln -sf "$OQS/.local/bin/openssl" /usr/local/bin/oqs_openssl3
    load_openssl_env
    echo "--- 확인"
    openssl version
    openssl version | grep -q "OpenSSL 3.5.0" || die "OpenSSL 3.5.0 이 아님"
    openssl list -providers
    openssl list -providers | grep -q oqsprovider || die "oqsprovider 가 올라오지 않음"
    openssl list -kem-algorithms | grep -i "ml-kem-512\|mlkem512" || die "ML-KEM-512 가 없음"
    openssl list -signature-algorithms | grep -i "ml-dsa-44\|mldsa44" || die "ML-DSA-44 가 없음"
    openssl version -f
    grep -h "CMAKE_BUILD_TYPE" "$OQS"/liboqs/build/CMakeCache.txt "$OQS"/oqs-provider/_build/CMakeCache.txt 2>/dev/null || true
}

# ---------- 4. 인증서 ----------
step_certs() {
    load_openssl_env
    cd "$PQSEC/certs"
    bash ./generate_certs.sh
    for f in traditional/ecdsa_p256_entity_cert.pem mldsa/mldsa44_entity_cert.pem \
             mldsa/mldsa65_root_cert.pem rsa/rsa2048_root_cert.pem; do
        [ -s "$f" ] || die "인증서가 만들어지지 않음: $f"
    done
    echo "인증서 파일 $(find . -name '*.pem' | wc -l)개"
}

# ---------- 5. CycloneDDS (배포용) ----------
step_cyclone() {
    load_openssl_env
    cd "$PQSEC"
    ./scripts/build_cyclonedds.sh -p "$CYCLONE" -t Release -f
    [ -x "$CYCLONE/bin/HelloworldPublisher" ] && [ -x "$CYCLONE/bin/HelloworldSubscriber" ] \
        || die "예제 프로그램이 없음"
}

# ---------- 6. 플러그인 세 벌 (배포용 + 계측) ----------
restore_source() {  # pqsec-dds 소스를 원래대로
    git -C "$PQSEC" checkout -- src
    rm -f "$PQSEC/src/pqm_trace.h" "$PQSEC/src/pqm_trace.c"
}
build_one_plugin() {  # 이름, 인증서 확인 패치 적용 여부(0/1), build_plugin.sh 에 줄 옵션...
    local name="$1" verify="$2"; shift 2
    echo "----- 플러그인: $name"
    cd "$PQSEC"
    [ -z "$(git status --short)" ] || die "빌드 전에 소스가 원본과 다름"
    trap restore_source EXIT
    cp "$REPO/instrumentation/pqm_trace.h" "$REPO/instrumentation/pqm_trace.c" src/
    git apply "$REPO/patches/0002-stage-timestamps.patch"
    if [ "$verify" = 1 ]; then git apply "$REPO/patches/0001-pq-build-verify-certificate.patch"; fi
    git diff --stat
    # -t 옵션은 원본 스크립트에서 동작하지 않으므로 환경 변수로 배포용을 지정한다
    CMAKE_BUILD_TYPE=Release ./scripts/build_plugin.sh -c "$CYCLONE" -f "$@"
    grep -rhq -- "-O3" src/build/CMakeFiles/dds_pqsec.dir/flags.make || die "최적화 옵션(-O3)이 적용되지 않음"
    grep -h "C_FLAGS" src/build/CMakeFiles/dds_pqsec.dir/flags.make
    rm -rf "${BUILDS:?}/$name"; mkdir -p "$BUILDS/$name"
    cp -a src/build/lib "$BUILDS/$name/"
    cp src/build/CMakeCache.txt "$BUILDS/$name/"
    git diff > "$BUILDS/$name/source_diff.txt"
    restore_source; trap - EXIT
    [ -z "$(git status --short)" ] || die "빌드 후 소스가 원본으로 돌아오지 않음"
    echo "sha256 $name: $(sha256sum "$BUILDS/$name/lib/libdds_pqsec.so.1.0" | cut -c1-16)"
}
step_plugins() {
    load_openssl_env
    build_one_plugin classical_ecdh_p256 0 --no-pq --kem ecdh_p256
    build_one_plugin pq_mlkem512         0 --kem mlkem512
    build_one_plugin pq_mlkem512_verify  1 --kem mlkem512
}

# ---------- 7. 암호 연산 벤치마크 ----------
step_bench() {
    load_openssl_env
    local p="$OQS/.local"
    cp "$REPO/tools/crypto_bench.c" /opt/tools/
    gcc -O2 -Wall -Wextra -Wno-deprecated-declarations -o /opt/tools/crypto_bench /opt/tools/crypto_bench.c \
        -I"$p/include" -L"$p/lib" -lcrypto -Wl,-rpath,"$p/lib"
    ldd /opt/tools/crypto_bench | grep libcrypto
    # 참여자 수 실험용 프로그램 (연구 노트 30절)
    cp "$REPO/tools/pqm_participant.c" /opt/tools/
    gcc -O2 -Wall -Wextra -o /opt/tools/pqm_participant /opt/tools/pqm_participant.c \
        -I"$CYCLONE/include" -L"$CYCLONE/lib" -lddsc -Wl,-rpath,"$CYCLONE/lib"
    rm -rf /opt/out/bench_fx; mkdir -p /opt/out/bench_fx
    /opt/tools/crypto_bench --gen pq "$PQSEC/certs" /opt/out/bench_fx
    /opt/tools/crypto_bench --gen classical "$PQSEC/certs" /opt/out/bench_fx
}

# ---------- 8. 플러그인 내장 측정 파일 ----------
step_builtin_csv() {
    # 플러그인은 실행 위치 기준 ../../handshake_times.csv, 즉 /handshake_times.csv 에 내장 측정값을 쓴다.
    # 파일을 열지 못해도 확인 없이 쓰기 때문에(src/authentication.c), 일반 사용자로 실행하면 죽을 수 있다.
    # 소스를 고치지 않고, 쓸 수 있는 파일을 미리 만들어 둔다.
    sudo touch /handshake_times.csv
    sudo chown "$USER" /handshake_times.csv
    ls -l /handshake_times.csv
}

run_step 1 packages    step_packages
run_step 2 source      step_source
run_step 3 oqs         step_oqs
run_step 4 certs       step_certs
run_step 5 cyclonedds  step_cyclone
run_step 6 plugins     step_plugins
run_step 7 bench       step_bench
run_step 8 builtin_csv step_builtin_csv

say "설치 완료"
echo "다음: 동작 확인을 실행한다"
echo "  source $OQS/setup_env.sh && python3 $REPO/tools/check_env.py"
