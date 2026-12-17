#!/usr/bin/env python3
"""crypto_bench 를 구성별로 여러 번(매번 새 프로세스) 실행해 한 표로 모은다.

구성 = 조합(classical, pq, pq_verify) × 역할(initiator, replier) × 첫 호출 전 CPU 상태(idle, spin)
한 회차마다 12개 구성을 무작위 순서로 한 번씩 실행한다.

출력: <out>/bench.csv  (rep, mode, role, pre, op, segment, first_ns, warm_median_ns, warm_min_ns)

사용 예 (OpenSSL 환경을 먼저 불러온 셸에서):
  python3 run_crypto_bench.py --reps 40 --out /opt/out/bench40
"""
import argparse
import csv
import os
import random
import subprocess

ap = argparse.ArgumentParser()
ap.add_argument("--reps", type=int, required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--bench", default="/opt/tools/crypto_bench")
ap.add_argument("--certs", default="/opt/pqsec-dds/certs")
ap.add_argument("--fixtures", default="/opt/out/bench_fx")
ap.add_argument("--pre-ms", type=int, default=300, help="첫 호출 전에 쉬거나 계산하는 시간")
ap.add_argument("--iters", type=int, default=100, help="한 프로세스 안에서 반복하는 횟수")
ap.add_argument("--seed", type=int, default=20261217)
args = ap.parse_args()

configs = [(m, r, p) for m in ("classical", "pq", "pq_verify")
           for r in ("initiator", "replier") for p in ("idle", "spin")]
os.makedirs(args.out)  # 이미 있으면 오류: 이전 결과를 덮어쓰지 않는다
rng = random.Random(args.seed)
failures = 0
with open(os.path.join(args.out, "bench.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["rep", "mode", "role", "pre", "op", "segment", "first_ns", "warm_median_ns",
                "warm_min_ns"])
    for rep in range(1, args.reps + 1):
        order = configs[:]
        rng.shuffle(order)
        for mode, role, pre in order:
            res = subprocess.run([args.bench, "--run", mode, role, args.certs, args.fixtures, pre,
                                  str(args.pre_ms), str(args.iters)], capture_output=True, text=True)
            if res.returncode != 0:  # 실패도 남긴다
                failures += 1
                w.writerow([rep, mode, role, pre, "FAILED", "", "", "", ""])
                continue
            for line in res.stdout.splitlines():
                if line and not line.startswith("#") and not line.startswith("op,"):
                    w.writerow([rep, mode, role, pre] + line.split(","))
        f.flush()
print(f"done: {args.reps} reps x {len(configs)} configs, failures={failures}")
