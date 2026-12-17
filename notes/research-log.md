# 연구 노트

누적 기록이다. 각 항목은 "확인한 사실 / 근거 / 아직 확인하지 않은 것"을 구분한다.
명세서: [docs/research-spec.md](../docs/research-spec.md)

---

## 2026-12-17 — 구현 가능성 게이트(검토 2) 사전 조사

이날은 **읽기만** 했다. 아무것도 빌드하거나 실행하지 않았다. 아래 내용은 전부 문서와 소스 코드를 읽어 확인한 것이며, "동작한다"는 의미가 아니다.

### 1. 노트북 환경 (직접 조회)

| 항목 | 값 |
|---|---|
| CPU / 구조 | Apple M3, 8코어, arm64 |
| RAM | 16 GB |
| OS | macOS 26.3.1 |
| 디스크 여유 | 약 73 GB |
| 설치됨 | Docker Desktop(CLI 29.2.1, 조회 시점에 데몬 꺼짐), UTM, VMware Fusion, Homebrew, git |
| 없음 | ROS 2, cmake, Wireshark/tshark (macOS 본체 기준) |

- macOS 본체에는 ROS 2가 없으므로 리눅스 환경(컨테이너 또는 VM)이 필요하다.
- 노트북과 Pi 5가 둘 다 arm64라서 같은 Ubuntu arm64 빌드 절차를 쓸 수 있을 가능성이 높다(미검증).

### 2. PQSec-DDS 공개 저장소 (GitHub API와 원문 파일로 확인)

저장소: https://github.com/qursa-uc3m/pqsec-dds

커밋 이력에서 확인한 시점별 상태:

| 시점 | 커밋 | 상태 |
|---|---|---|
| 2024-06-04 | `7f230de8` (태그 `v0.0.1`) | liboqs 직접 호출 초기판 |
| 2025-06-01 | `7a326187` (태그 `v0.1.0`) | OpenSSL + oqs-provider 방식 |
| 2025-06-01 ~ 2026-07-14 | (커밋 없음) | — |
| 2026-07 ~ 2026-12-03 | `befbb645` (`main`) | 다중 DDS 구조, liboqs 제거, 프로토콜 변경 |

**선행 논문은 이 저장소를 2025년 11월에 접근했다고 적었다. 그 시점에 공개되어 있던 최신 상태는 `v0.1.0`뿐이다.** 논문이 어떤 커밋을 썼는지는 논문에 적혀 있지 않다.

#### `v0.1.0` (README와 소스에서 확인)

- 기본 의존성 버전(빌드 스크립트 기본값): CycloneDDS **0.10.5**, OpenSSL **3.5.0**, liboqs **0.13.0**, oqs-provider **0.9.0**
- 키 교환(빌드 시 `--kem`으로 선택): `ecdh_p256`, `dh_2048`, `mlkem512`, `mlkem768`, `mlkem1024`, 하이브리드 2종
  - `--no-pq`로 빌드하면 같은 플러그인이 고전 ECDH로 동작한다고 README에 적혀 있다.
- 서명: 인증서로 결정. 예제 인증서 생성 스크립트는 ML-DSA-44/65/87, Falcon-512/1024, RSA-2048, ECDSA P-256을 만든다.
- **주의 1:** `src/auth_algs.c`의 `get_authentication_algo_kind()`는 PQ 빌드일 때 인증서를 보지 않고 서명 종류를 **ML-DSA-44로 고정**한다(주석: "For the moment we use a predifined algorithm"). 서명 알고리즘 표에 Falcon과 SPHINCS+ 항목은 없다. 따라서 Falcon 인증서로 핸드셰이크가 실제로 되는지는 **미검증**이고, SPHINCS+는 이 버전에 흔적이 없다.
- **주의 2:** 같은 표에서 `mldsa44`의 내부 이름 문자열이 `dilithium3`로 적혀 있다. 실제 서명에 어떤 알고리즘이 쓰이는지는 실행해서 인증서와 서명 크기로 확인해야 한다.
- 제공 설정 파일: PQ 플러그인+ML-DSA-44 인증서, PQ 플러그인+ECDSA 인증서, CycloneDDS 내장 플러그인+ECDSA 인증서(기준선용)
- 플러그인 라이브러리 이름은 `dds_pqsec`이다. 논문 본문에 나오는 `libddssec_pqc_auth.so` 등의 이름과 다르다(이유 미확인).

#### `v0.1.0`에 이미 들어 있는 시간 측정 (소스 `src/authentication.c`, `src/bench_hook.c`)

- 항상 켜져 있음(`MEASURE_HANDSHAKE_TIME=1`이 CMake에 고정).
- **시작:** 개시자(initiator)의 `begin_handshake_request` 안, 핸드셰이크 객체 생성 직후(KEM 키 생성 직전). `CLOCK_MONOTONIC`.
- **종료:** 응답자(replier) 쪽 `process_handshake` 끝(Final 메시지 처리 후).
- 시작 시각을 POSIX 공유 메모리 한 칸(`/measure_handshake_time_shm`)에 써서 다른 프로세스가 읽는다.
- 결과를 상대 경로 `../../handshake_times.csv`에 한 줄씩 덧붙인다. 10,000 ms 이상은 버린다.
- 여기서 나오는 제약:
  - 두 참여자가 **같은 호스트(같은 공유 메모리와 같은 단조 시계)** 에 있어야 한다. 장치 간 측정에는 쓸 수 없다.
  - 공유 메모리가 한 칸이라 **동시에 여러 핸드셰이크**가 진행되면 시작 시각이 덮어써진다. 1:N, N:N 측정에 그대로 쓰면 값이 틀릴 수 있다.
  - 측정 구간에 인증서 검증·발견(discovery) 이전 단계는 포함되지 않는다.
  - 10초 초과 값을 조용히 버리므로 실패/지연 실행이 데이터에서 사라진다. 명세서 6.3과 충돌하므로 우리 기록 체계에서는 별도로 잡아야 한다.

#### `main` (README에서 확인)

- 키 교환: ML-KEM-768, ML-KEM-1024, X25519MLKEM768. **ML-KEM-512 없음. 고전 키 교환은 거부.**
- 서명: ML-DSA-65, ML-DSA-87, ECDSA P-256. **ML-DSA-44, Falcon, SPHINCS+ 없음.**
- OpenSSL 3.5 이상(시험 환경 3.6), liboqs/oqs-provider 미사용.
- 커밋 메시지상 CycloneDDS 11.1.0을 기본으로 빌드, 고전 빌드 제거, `v0.1.0` 계열과 통신 규약 호환 안 됨.
- 커밋 메시지에 "Fix the CycloneDDS handshake"가 있다. `v0.1.0` 핸드셰이크에 결함이 있었을 수 있다(내용 미확인).

### 3. 선행 논문 (KoreaScience HTML 본문에서 추출, 표·그림은 이미지라 본문 문장만 확인)

- 환경: ROS 2 Jazzy, Ubuntu 24.04, FastDDS 2.14.x, CycloneDDS 0.10.5
- 데스크톱: Apple M4 Pro 위 Ubuntu 24.04 VM, 2 vCPU, RAM 4 GB. 임베디드: Raspberry Pi 4B
- 측정 구간: 개시자 측 핸드셰이크 요청 시작 ~ 양측 상호 인증 완료. 조합당 500회 반복, 평균 보고
- 메시지 크기: Wireshark pcap, RTPS 헤더 포함. 메모리: 핸드셰이크 완료 직후 RSS. CPU: 프로세서 사이클 수
- 1:N은 N = 2, 4, 8, 16, 32. N:N은 1p1s ~ 16p16s. 단일 토픽
- **논문에 적혀 있지 않은 것:** liboqs·OpenSSL·oqs-provider 버전, PQSec-DDS 커밋, ML-KEM 보안 수준(512는 예시로만 등장), SPHINCS+ 변형(SHA2/SHAKE), ECDH·ECDSA 곡선, 시간 측정 도구와 시계, 워밍업 처리, 네트워크 매체, VM 소프트웨어, Pi 4B의 RAM, 노드와 DomainParticipant의 구분
- 논문의 측정 구간 정의는 `v0.1.0` 내장 측정의 시작·종료 위치와 표현상 일치한다(같은 도구를 썼는지는 논문에 없음).

### 4. 이 조사로 생긴 판단 거리

1. **기준 버전 선택.** `v0.1.0`은 논문 접근 시점의 공개 상태이고 CycloneDDS 0.10.5, ML-KEM-512, ML-DSA-44, 같은 플러그인 안의 고전 ECDH 빌드를 갖는다. `main`은 유지보수되는 최신판이지만 논문의 알고리즘 조합이 없다.
2. **Falcon, SPHINCS+.** 공개 `v0.1.0` 소스만으로는 지원 근거가 약하다. 명세서의 선택 C는 실제 실행으로 확인되기 전까지 범위에 넣지 않는다.
3. **측정 경계.** 내장 측정은 같은 호스트 1:1에만 맞는다. "노트북 대 Pi 5" 비교는 각 장치 안에서 두 참여자를 모두 띄우는 방식이 자연스럽다.
4. **고전 기준선의 정의.** (a) 같은 플러그인의 `--no-pq` 빌드 (b) CycloneDDS 내장 플러그인. 둘은 통제되는 변수가 다르다.

### 4-1. 같은 날 정해진 것

- 기준 버전: **`v0.1.0`** (커밋 `7a326187ac1aa33f73c8829f79b4db3d44bdb003`). 연구자가 승인.
- Falcon, SPHINCS+: 공개 코드에서 지원 근거를 찾지 못한 한계로 기록하고 후속 과제로 둔다. 지도교수 의견: 한계를 명확히 적는 것이 중요하며 후속으로 이어가도 좋다.
- Raspberry Pi 5: 미보유. 4GB 본체 + PWM 듀얼 팬 케이스 + 호환 충전기(5.1V 5A) 중고 구매 예정. 도착 후 전압 부족 경고 여부를 확인한다.
- 리눅스 서버가 따로 있음(사양 미확인). 본 측정 환경을 Mac의 Docker로 할지 서버로 할지는 12/19 실험 설계 때 정한다.

### 5. 아직 확인하지 않은 것

- ~~`v0.1.0`이 Ubuntu 24.04 arm64에서 빌드되는가~~ → 아래 6절에서 확인
- ~~HelloWorld 발행자/구독자가 PQ 플러그인으로 실제 인증을 마치는가~~ → 아래 6절에서 확인 (단, 인증서 검증 누락 발견)
- 실제로 쓰이는 서명 알고리즘이 ML-DSA-44가 맞는가 (로그에는 "Using mldsa44 for signatures"로 나오나, 서명 크기로는 아직 확인하지 않음)
- ROS 2 Jazzy가 배포하는 CycloneDDS 버전과, ROS 2 노드에서 외부 인증 플러그인을 불러올 수 있는지
- Pi 5에서 같은 절차가 되는가

---

## 2026-12-17 (오후) — 빌드와 최소 실행 검증

실제로 실행했다. 원본 로그는 `logs/` 폴더에 번호순으로 있다. 아래 시간 값은 **예비 실행 1~3회**이고 연구 결과가 아니다.

### 6. 실행 환경

| 항목 | 값 |
|---|---|
| 호스트 | Apple M3 노트북, macOS 26.3.1, Docker Desktop 29.2.1 (리눅스 VM에 CPU 8개, 메모리 약 7.7 GB 할당) |
| 컨테이너 | `ubuntu:24.04` (digest `sha256:b70dd3c4c010…`), Ubuntu 24.04.5 LTS, aarch64, 커널 6.12.76-linuxkit |
| 컴파일 도구 | gcc 13.3.0, cmake 3.28.3, ninja 1.11.1 |
| 추가 설치 패키지 | build-essential cmake ninja-build git perl pkg-config libssl-dev libcunit1-dev sudo ca-certificates python3 file |
| pqsec-dds | 태그 `v0.1.0`, 커밋 `7a326187ac1aa33f73c8829f79b4db3d44bdb003`, 위치 `/opt/pqsec-dds` |
| 컨테이너 이름 | `pqc-v010` (환경변수 `USER=root`를 줘야 스크립트의 `chown $USER`가 동작) |

### 7. 빌드 결과 (원본 스크립트를 수정 없이 실행)

| 단계 | 명령 | 결과 | 로그 |
|---|---|---|---|
| OpenSSL 3.5.0 + liboqs 0.13.0 + oqs-provider 0.9.0 | `./scripts/build_oqs.sh` | 컴파일·설치는 완료, **마지막 확인 단계에서 종료 코드 1** (189초) | `02` |
| CycloneDDS 0.10.5 | `./scripts/build_cyclonedds.sh` | 성공 (Debug 빌드, 보안 플러그인 3종과 HelloWorld 포함) | `03` |
| PQ 플러그인 | `./scripts/build_plugin.sh --kem mlkem512` | 성공 (Debug 빌드) | `05` |
| 고전 플러그인 | `./scripts/build_plugin.sh -f --no-pq --kem ecdh_p256` | 성공 (Debug 빌드) | `11` |
| 인증서 | `certs/generate_certs.sh` | 성공, 전 종류 검증 OK | `06` |

**`build_oqs.sh` 실패 원인과 조치.** 스크립트는 OpenSSL 라이브러리가 `lib64`에 설치된다고 가정한다(x86_64 기준). aarch64에서는 `lib`에 설치되어, 새로 만든 `openssl` 실행 파일이 Ubuntu 기본 OpenSSL 3.0.13 라이브러리를 집어 들고 버전 불일치로 실패했다. 조치는 연결 하나 추가다.

```
ln -s lib /opt/oqs_openssl3/.local/lib64
```

스크립트와 소스는 수정하지 않았다. 이 조치는 원본에서 벗어난 유일한 지점이며, Pi 5(aarch64)에서도 같은 조치가 필요할 것으로 예상한다(미검증).

두 플러그인 빌드는 스크립트가 `src/build` 한 곳만 쓰므로 `/opt/builds/pq_mlkem512`, `/opt/builds/classical_ecdh_p256`에 따로 보관했다.

### 8. 알고리즘 제공자 확인 (`logs/04_openssl_verify.log`)

- ML-KEM-512/768/1024, ML-DSA-44/65/87, SLH-DSA 전 종류: OpenSSL 3.5.0의 **default 제공자**(OpenSSL 내장 구현)
- Falcon-512/1024, SPHINCS+ 계열: **oqsprovider**(liboqs)
- 따라서 이 환경에서 ML-KEM-512와 ML-DSA-44의 성능은 liboqs가 아니라 OpenSSL 내장 구현의 성능이다. 플러그인이 실행 중 어느 제공자를 실제로 호출하는지는 아직 확인하지 않았다.
- 인증서 크기(DER): ECDSA P-256 834 B, ML-DSA-44 4,430 B, Falcon-512 2,239 B

### 9. 최소 실행 결과 (같은 컨테이너 안에서 구독자 1 + 발행자 1)

| 시험 | 플러그인 빌드 | 구독자 인증서 | 발행자 인증서 | 기대 | 결과 |
|---|---|---|---|---|---|
| A | PQ (ML-KEM-512) | ML-DSA-44 CA | ML-DSA-44 CA | 통신 성공 | 성공. 메시지 수신. 2회 실행 |
| B (대조) | PQ (ML-KEM-512) | ML-DSA-44 CA | **ML-DSA-65 CA** | 거부 | **거부되지 않고 통신 성공** |
| C | 고전 (ECDH P-256) | ECDSA P-256 CA | ECDSA P-256 CA | 통신 성공 | 성공. 메시지 수신 |
| D (대조) | 고전 (ECDH P-256) | ECDSA P-256 CA | **RSA-2048 CA** | 거부 | 거부. "unable to get local issuer certificate", 메시지 없음 |

- 시험 A에서 구독자 프로세스가 불러온 라이브러리: OpenSSL 3.5.0의 `libcrypto.so.3`·`libssl.so.3`, `liboqs.so.0.13.0`, `oqsprovider.so`, `libdds_pqsec.so`, CycloneDDS 내장 `crypto`·`ac` 플러그인 (`logs/09_pq_sub_loaded_libs.txt`). 내장 플러그인도 실행 시에는 3.5.0을 쓴다.
- 플러그인 내장 측정이 `/handshake_times.csv`에 남긴 값: PQ 6.37 / 20.52 / 12.95 ms (세 번째는 시험 B), 고전 4.32 ms. 실행마다 차이가 크다. Debug 빌드, 반복 없음, 통제 없음이므로 비교에 쓰지 않는다.

### 10. 발견: PQ 빌드는 인증서 체인 검증을 하지 않는다

`src/auth_utils.c`의 `verify_certificate()`에서 실제 검증 호출 `X509_verify_cert()`가 `#ifndef PQ_CRYPTO` 안에 있다. PQ 빌드에서는 이 부분이 컴파일되지 않아 함수가 항상 성공을 돌려준다. 시험 B와 D가 이 차이를 실행으로 보여 준다.

연구에 미치는 영향:

- **측정 타당성.** 고전 빌드는 상대 인증서의 CA 서명을 검증하고 PQ 빌드는 하지 않는다. 두 조건의 차이에 "알고리즘"뿐 아니라 "검증 수행 여부"가 섞인다. PQ 쪽 핸드셰이크 시간은 온전한 핸드셰이크보다 작게 나올 수 있다.
- **선행 논문과의 관계.** 논문이 `v0.1.0`을 수정 없이 썼는지는 논문에 없으므로, 논문 수치에 같은 문제가 있다고 말할 수 없다.
- `main` 브랜치의 이후 커밋 메시지("Compare a configured Identity CA with the trusted ones directly", "Fix the CycloneDDS handshake")는 이 부분이 나중에 고쳐졌을 가능성을 시사한다(내용 미확인).
- `PQ_CRYPTO` 조건부 블록은 `authentication.c`에 40곳, `auth_utils.c`에 7곳, `auth_algs.c`에 5곳 있다. 인증서 검증 외에 두 빌드가 또 어디서 다른지는 **아직 검토하지 않았다.**

### 11. 그 밖의 관찰

- 제공된 설정 파일에는 접근 제어용 거버넌스·권한 문서가 지정되어 있지 않다. 핸드셰이크 이후의 암호화·접근 제어가 어떤 수준으로 동작하는지는 확인하지 않았다.
- 플러그인 CMake 출력에 OpenSSL 설정 경로가 `/opt/oqs_openssl3/.local/.local/ssl/openssl.cnf`로 `.local`이 두 번 들어간다. 실행 시에는 환경변수 `OPENSSL_CONF`가 쓰여 문제없이 동작했다.
- CycloneDDS와 플러그인의 기본 빌드 형식이 Debug다. 성능 측정에서는 Debug와 Release 중 무엇으로 할지 정하고 고정해야 한다. 논문에는 빌드 형식이 적혀 있지 않다.
- Mac 쪽 문제(연구와 무관): Docker가 이미지를 받을 때 자격 증명 도우미에서 멈춘다. `DOCKER_CONFIG`를 빈 설정 폴더로 지정해 익명으로 받으면 된다.

### 12. 게이트 판정 (검토 2 — 구현 가능성)

- 공개 소스 `v0.1.0`은 Ubuntu 24.04 aarch64에서 연결 하나만 추가하면 빌드되고, 고전·PQ 두 설정 모두 1:1 통신이 성립한다. **통과.**
- 단, 두 설정은 인증서 검증 수행 여부가 다르다. 이것을 어떻게 다룰지 정하기 전에는 본 측정을 시작하지 않는다.

### 13. 결정: 두 변형을 모두 측정한다 (연구자 결정, 2026-12-17)

인증서 검증 비대칭은 "공개 코드 그대로"와 "PQ 빌드에서 검증을 켠 변형"을 **모두 측정**해서 다룬다.

### 14. 검증을 켜는 변경과 동작 확인

변경 내용: `src/auth_utils.c`의 `verify_certificate()`에서 검증 호출을 감싼 `#ifndef PQ_CRYPTO`와 `#endif` 두 줄을 삭제. 그 외 수정 없음. 암호 연산 코드는 건드리지 않았다. 파일: [patches/0001-pq-build-verify-certificate.patch](../patches/0001-pq-build-verify-certificate.patch)

| 시험 | 빌드 | 구독자 / 발행자 인증서 | 기대 | 결과 | 로그 |
|---|---|---|---|---|---|
| E | PQ + 검증 켬 | ML-DSA-44 CA / ML-DSA-44 CA | 통신 성공 | 성공, 메시지 수신 | `15_pqv_*` |
| F (대조) | PQ + 검증 켬 | ML-DSA-44 CA / ML-DSA-65 CA | 거부 | 거부, "unable to get local issuer certificate" | `16_pqv_*` |

빌드 세 종류를 컨테이너의 `/opt/builds/`에 보관했다(같은 CycloneDDS 0.10.5, 같은 OpenSSL 3.5.0, 모두 Debug).

| 이름 | 소스 | 키 교환 | 서명(인증서) | 인증서 체인 검증 |
|---|---|---|---|---|
| `classical_ecdh_p256` | 원본 `v0.1.0` | ECDH P-256 | ECDSA P-256 | 함 |
| `pq_mlkem512` | 원본 `v0.1.0` | ML-KEM-512 | ML-DSA-44 | **안 함** |
| `pq_mlkem512_verify` | 원본 + 위 변경 | ML-KEM-512 | ML-DSA-44 | 함 |

이 표가 주는 비교:
- `classical` 대 `pq_mlkem512_verify`: 검증 수행 여부를 맞춘 고전 대 PQC 비교
- `pq_mlkem512` 대 `pq_mlkem512_verify`: PQC에서 인증서 체인 검증이 차지하는 몫
- `classical` 대 `pq_mlkem512`: 공개 코드를 그대로 썼을 때 보이는 차이(선행 연구가 수정 없이 썼다면 이 비교에 해당)

확인하지 않은 것:
- 시험 F는 발급자 불일치로 거부된 것이다. 검증 과정에서 ML-DSA 서명 검증 연산이 실제로 수행되는지(시간이 드는지)는 측정으로 확인해야 한다.
- 인증서 검증 외에 고전 빌드와 PQ 빌드가 다르게 동작하는 다른 지점이 있는지는 여전히 검토하지 않았다.
- 컨테이너 안의 소스는 원본 상태(`7a32618`, 수정 0건)로 되돌려 두었다.

### 15. 고전 빌드와 PQ 빌드의 차이 전수 검토 (소스 읽기)

`PQ_CRYPTO` 조건부 블록 52곳(`authentication.c` 40, `auth_utils.c` 7, `auth_algs.c` 5)을 모두 읽었다. 대부분은 "ECDH 값 대신 KEM 값을 쓴다"는 알고리즘상 당연한 차이다. 그 밖의 차이는 다음과 같다.

**(1) 측정값에 영향을 주는 것**

| 차이 | 위치 | 영향 | 처리 |
|---|---|---|---|
| 인증서 체인 검증 생략 | `auth_utils.c` `verify_certificate()` | PQ의 시간이 작게 나옴 | 두 변형 측정(13·14절) |
| **같은 서명을 메시지에 두 번 실음** | `authentication.c` 3030–3034(Reply), 3468–3474(Final) | Reply와 Final에 `SIGNATURE`와 `KEM_SIGNATURE` 두 속성으로 동일한 ML-DSA 서명이 들어간다. PQ 메시지 크기에 알고리즘 고유분이 아닌 **구현상 중복분**이 포함됨 | 코드는 고치지 않는다. 패킷 측정 시 실제 크기를 확인하고, 분석에서 중복분을 분리해 보고 |
| KEM 공개키·암호문을 뒤 메시지에 다시 실음 | Reply에 `KEM_PUBLIC`, Final에 `KEM_PUBLIC`+`KEM_CIPHERTEXT` | 고전에서는 선택 사항인 되울림이 PQ에서는 항상 포함됨. 메시지 크기 증가 | 위와 같이 분석에서 구분 |
| 핸드셰이크 중 로그 출력량 | INFO 수준에서 응답자 쪽 PQ 16줄, 고전은 더 적음 | 측정 구간 안의 출력 비용이 조건마다 다름 | 실행 옵션 `PQ_DEBUG_LEVEL=0`으로 해결. 고전·PQ 모두 핸드셰이크 중 로그가 0줄이 됨을 실행으로 확인. 코드 수정 불필요. **주의:** `src/debug.c`가 값을 먼저 숫자로 해석(`atoi`)하므로 `NONE`, `ERROR`, `TRACE` 같은 글자 값은 전부 0(출력 없음)이 된다. 자세한 로그가 필요하면 숫자(INFO=3, TRACE=4, DATA=5)로 준다 |

- 측정 구간 안에 남는 출력은 `verify_certificate()`의 `printf` 한 줄(상대 인증서 1건당 1회)이며 세 빌드에 똑같이 있다.

**(2) 보안상 차이지만 시간에는 거의 영향이 없는 것 (고치지 않고 기록만)**

- PQ는 Reply/Final에 되돌아온 값이 자기가 보낸 값과 같은지 비교하는 검사를 하지 않는다(고전은 `dh1`, `dh2`를 비교). 바이트 비교라 비용은 미미하다.
- PQ는 인증서 키 종류·크기 검사를 건너뛴다(`check_key_type_and_size`).
- PQ는 서명 종류를 인증서에서 읽지 않고 ML-DSA-44로 고정하며, 상대에게 알리는 이름 문자열이 `dilithium3`이다.

**(3) 확인되어 걱정을 덜은 것**

- KEM 캡슐화·역캡슐화는 OpenSSL EVP 함수(`EVP_PKEY_encapsulate`/`decapsulate`)를 쓴다. liboqs를 직접 부르는 함수(`encapsulate_kem_key` 등, ML-KEM-768 전용)가 소스에 남아 있지만 핸드셰이크 경로에서 호출되지 않는다.
- 서명 생성·검증도 OpenSSL EVP(`EVP_DigestSign`/`EVP_DigestVerify`)를 쓴다.
- 핸드셰이크당 서명 연산 횟수는 고전과 같다(양쪽이 각각 생성 1회, 검증 1회).

**결론.** 측정을 위해 코드를 고칠 곳은 인증서 검증 한 군데뿐이다. 나머지는 실행 옵션으로 해결하거나, 고치지 않고 "공개 구현의 특성"으로 측정·보고한다. 이 검토는 읽기로 한 것이며, 메시지 크기 관련 항목은 패킷 캡처로 확인해야 한다.

### 16. 패킷 캡처로 확인한 핸드셰이크 메시지 크기

방법: 컨테이너 안에서 `tcpdump -i any ... udp`로 캡처하면서 구독자 1 + 발행자 1을 실행(`PQ_DEBUG_LEVEL=0`). 빌드마다 1회. 캡처 파일은 `logs/pcap/`, 해석은 [tools/pcap_handshake_sizes.py](../tools/pcap_handshake_sizes.py)(직접 작성, 외부 라이브러리 없음), 출력 원본은 `logs/19_handshake_message_sizes.txt`. 스크립트는 핸드셰이크 writer(`0x000201c3`)의 RTPS 조각을 다시 붙이고 메시지 안의 항목을 CDR 규칙으로 풀어 바이트 수를 센다. tshark 요약(`logs/18_…`)의 sample 크기(2104, 7700, 6860)와 일치한다.

도구: tcpdump 4.99.4, tshark(Ubuntu 24.04 패키지). 인터페이스 MTU: `lo` 65536, `eth0` 65535.

**메시지별 크기 (직렬화된 DDS 메시지 1개, 바이트)**

| 메시지 | 고전 (ECDH P-256 + ECDSA P-256) | PQC (ML-KEM-512 + ML-DSA-44) | RTPS 조각 수 (고전 / PQC) |
|---|---|---|---|
| Request | 2,104 | 7,700 | 2 / 6 |
| Reply | 2,200 | 13,476 | 2 / 11 |
| Final | 616 | 6,860 | 1 / 6 |
| 합계 | 4,920 | 28,036 | |

- `pq_mlkem512`와 `pq_mlkem512_verify`는 모든 크기가 같다(인증서 검증은 전송 내용을 바꾸지 않음).
- Final은 고전·PQC 모두 같은 내용이 서로 다른 일련번호로 2회 전송되었다. 위 합계는 1회분이다.
- UDP 전송 합계(재전송, RTPS 헤더, 핸드셰이크 전 AuthReq 포함): 고전 6,548 B, PQC 37,440 B / 37,100 B.
- IP 분할은 없었다. 이 컨테이너는 MTU가 65535라서 최대 14,208 B짜리 UDP 데이터그램이 그대로 나간다. **MTU 1500인 실제 이더넷에서는 IP 분할이 추가로 생길 것이므로 이 결과를 장치 간 통신에 그대로 옮길 수 없다.**

**PQC 메시지의 항목별 크기 (바이트)**

| 항목 | Request | Reply | Final |
|---|---|---|---|
| `c.id` (신원 인증서, PEM) | 6,055 | 6,055 | – |
| `c.pdata` | 440 | 436 | – |
| `kem_public` (ML-KEM-512 공개키) | 800 | 800 (되울림) | 800 (되울림) |
| `kem_ciphertext` | – | 768 | 768 (되울림) |
| `signature` (ML-DSA-44) | – | 2,420 | 2,420 |
| `kem_signature` | – | 2,420 (**`signature`와 바이트 단위로 동일**) | 2,420 (**동일**) |
| 그 외 (challenge, hash, 알고리즘 이름 등) | 85 | 149 | 128 |

고전 쪽 대응 값: `c.id` 1,184, `dh1`/`dh2` 65, `signature` 71.

**확인된 것**

- 15절에서 소스로 본 서명 중복이 실제 전송에서도 확인됐다. Reply와 Final에 동일한 2,420 B 서명이 두 번 들어 있다.
- 항목 크기가 알고리즘 규격과 일치한다: ML-KEM-512 공개키 800 B, 암호문 768 B, ML-DSA-44 서명 2,420 B. 실제로 이 알고리즘들이 쓰이고 있다는 직접 증거다(5절의 미확인 항목 해소).
- 인증서는 PEM 글자 형식 그대로 실린다(파일 크기 6,055 B와 일치. 같은 인증서의 DER 크기는 4,430 B).

**PQC에서 늘어난 23,116 B의 구성 (항목 값 기준 산술, 근사)**

| 원인 | 증가량 | 비율 |
|---|---|---|
| 인증서 2건 (6,055 − 1,184) × 2 | 9,742 B | 42% |
| 서명 2건, 한 벌만 (2,420 − 71) × 2 | 4,698 B | 20% |
| 서명 중복분 2,420 × 2 | 4,840 B | 21% |
| KEM 공개키·암호문 (되울림 포함, DH 값 대비) | 3,676 B | 16% |
| 그 외 | 160 B | 1% |

- 서명 중복과 되울림(`kem_public` 2회, `kem_ciphertext` 1회 = 2,368 B)을 빼면 PQC 합계는 약 20.8 KB가 된다. 즉 이 공개 구현의 PQC 메시지 크기 중 약 7.2 KB(26%)는 알고리즘이 아니라 구현 방식에서 온다.
- 선행 논문은 본문에서 ML-DSA-44 합계를 "약 21.0 KB", ECDSA 합계를 "2.4–2.5 KB"로 적었다. 논문의 표는 이미지라 어느 구현의 어떤 단위인지 확인하지 못했고 인증서도 다르므로 **직접 비교하지 않는다.**

**한계**

- 빌드당 캡처 1회다. 크기는 알고리즘과 인증서로 정해지는 값이라 실행마다 거의 같을 것으로 예상하지만(ECDSA 서명은 인코딩에 따라 1–2 B 변동 가능), 반복 캡처로 확인하지는 않았다.
- 크기는 같은 컨테이너 안(같은 호스트)에서 잰 것이다.

### 17. 다음에 정할 것

1. 빌드 형식(Debug/Release)
2. 본 측정 환경(Mac의 Docker / 리눅스 서버)과 두 참여자의 배치
3. 측정 시작·종료 지점(내장 측정을 그대로 쓸지, 단계별 시각을 추가할지)
4. 반복 횟수와 실행 간 초기화 방법
