#!/usr/bin/env python3
"""설치한 환경이 측정에 쓸 수 있는 상태인지 확인한다 (연구 노트 20절의 R1~R6과 같은 시험).

시험 6가지
  맞는 인증서: 고전 / PQC 원본 / PQC 검증 포함 → 모두 통신 성공해야 한다 (각 2회)
  틀린 인증서(발행자만 다른 CA):
    고전          → 거부되어야 한다
    PQC 원본      → 통과한다 (원본은 인증서 확인을 하지 않는다. 연구 노트 10절)
    PQC 검증 포함 → 거부되어야 한다
기대와 다르면 "불일치"로 표시하고 종료 코드 1로 끝난다.

그 밖에: 고정 계산 확인(시작 직후와 CPU를 깨운 뒤의 속도 차이)과 기계 상태를 함께 적는다.

사용법 (OpenSSL 환경을 먼저 불러온 셸에서):
  source /opt/oqs_openssl3/setup_env.sh
  python3 tools/check_env.py [--out 폴더]
"""
import argparse
import csv
import datetime
import json
import os
import statistics as st
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PQSEC = "/opt/pqsec-dds"
CFG = os.path.join(PQSEC, "config/cyclonedds")


def run_handshakes(out, conditions, rounds, pub_config=""):
    cmd = [sys.executable, os.path.join(HERE, "run_handshakes.py"), "--rounds", str(rounds),
           "--out", out, "--conditions", conditions, "--note", "check_env"]
    if pub_config:
        cmd += ["--pub-config", pub_config]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    return list(csv.DictReader(open(os.path.join(out, "runs.csv"))))


def make_wrong_ca_config(src_name, dst, replacements):
    text = open(os.path.join(CFG, src_name)).read()
    for a, b in replacements:
        assert a in text, f"설정 파일에 {a} 가 없음"
        text = text.replace(a, b)
    with open(dst, "w") as f:
        f.write(text)
    return dst


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    ap.add_argument("--out", default=f"/opt/out/check_{stamp}")
    args = ap.parse_args()
    os.makedirs(args.out)
    results = []  # (시험, 기대, 실제, 일치 여부)

    # 맞는 인증서
    rows = run_handshakes(os.path.join(args.out, "match"), "classical,pq,pq_verify", 2)
    for cond in ("classical", "pq", "pq_verify"):
        got = [r["status"] for r in rows if r["condition"] == cond]
        results.append((f"맞는 인증서 / {cond}", "성공 2회", ", ".join(got), all(s == "ok" for s in got)))

    # 틀린 인증서: 발행자만 다른 CA의 인증서를 쓴다
    wrong_pq = make_wrong_ca_config("custom_auth_plugin_mldsa44.xml",
                                    os.path.join(args.out, "wrong_ca_pq.xml"), [("mldsa44", "mldsa65")])
    wrong_cl = make_wrong_ca_config("custom_auth_plugin.xml", os.path.join(args.out, "wrong_ca_classical.xml"),
                                    [("traditional/ecdsa_p256", "rsa/rsa2048")])
    for cond, cfg, expect_ok in (("classical", wrong_cl, False), ("pq", wrong_pq, True),
                                 ("pq_verify", wrong_pq, False)):
        r = run_handshakes(os.path.join(args.out, f"wrong_{cond}"), cond, 1, cfg)[0]
        got_ok = r["received"] == "1"
        results.append((f"틀린 인증서 / {cond}", "통과(확인 안 함)" if expect_ok else "거부",
                        f"수신 {r['received']}, {r['status'][:40]}", got_ok == expect_ok))

    # 고정 계산 확인: 암호와 무관한 같은 계산을 새 프로세스에서 20번
    cold, warm = [], []
    for _ in range(20):
        time.sleep(0.5)  # 핸드셰이크 측정처럼 실행 사이에 쉰다 (쉬지 않으면 CPU가 계속 깨어 있다)
        o = subprocess.run([sys.executable, os.path.join(HERE, "fixed_work_check.py")],
                           capture_output=True, text=True, check=True).stdout.split()
        cold.append(float(o[0]))
        warm.append(float(o[2]))

    meta = json.load(open(os.path.join(args.out, "match", "meta.json")))
    m = meta["machine"]
    lines = ["환경 확인 결과", f"시각: {meta['started']}",
             f"기계: {m.get('model') or '(모델 정보 없음)'} / {m['arch']} / 커널 {m['kernel']} / CPU {m['cpus']}개",
             f"CPU 주파수 설정: {m.get('cpu_governor') or '(읽을 수 없음)'} "
             f"({m.get('cpu_freq_min_khz') or '?'}~{m.get('cpu_freq_max_khz') or '?'} kHz)",
             f"온도: {m.get('temp_c_start') or '(읽을 수 없음)'} °C, "
             f"전압 부족·속도 제한 기록: {m.get('throttled_start') or '(읽을 수 없음)'}",
             "플러그인 sha256 앞 16자리: " + ", ".join(f"{k}={v[:16]}" for k, v in meta["plugin_sha256"].items()),
             "", f"{'시험':<28}{'기대':<18}{'실제':<50}판정"]
    for name, expect, got, ok in results:
        lines.append(f"{name:<28}{expect:<18}{got:<50}{'일치' if ok else '불일치'}")
    lines += ["", "고정 계산 확인 (ms, 20회 중앙값 / 최댓값)",
              f"  시작 직후: {st.median(cold):.2f} / {max(cold):.2f}",
              f"  CPU를 깨운 뒤: {st.median(warm):.2f} / {max(warm):.2f}",
              f"  비율(시작 직후 ÷ 깨운 뒤): {st.median(cold) / st.median(warm):.2f}"]
    text = "\n".join(lines)
    print(text)
    with open(os.path.join(args.out, "check.txt"), "w") as f:
        f.write(text + "\n")
    print(f"\n저장: {args.out}/check.txt")
    sys.exit(0 if all(ok for *_x, ok in results) else 1)


if __name__ == "__main__":
    main()
