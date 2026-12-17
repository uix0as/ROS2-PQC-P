#!/usr/bin/env python3
"""암호 연산 벤치마크(bench.csv)를 요약하고, 핸드셰이크 계측(runs.csv)의 계산 구간과 대조한다.

[1] 연산별: 반복 호출 비용(warm), 첫 호출 비용(CPU를 깨운 뒤 / 쉬게 한 뒤)
[2] 구간별: 같은 구간에 속한 연산을 더한 값과, 핸드셰이크에서 실제로 잰 그 구간의 값

읽는 법
  warm                = 순수한 연산 비용
  first(spin) − warm  = 암호 라이브러리의 1회성 준비 비용
  first(idle) − first(spin) = 쉬던 CPU가 깨어나는 효과
  실제 핸드셰이크 직전의 CPU 상태는 벤치마크로 정확히 재현하지 못한다. 실측값이 spin 과 idle
  사이에 들어오는지를 보고, 덧셈으로 나누지는 않는다.
  벤치마크는 메시지 조립·해석 같은 플러그인 내부 처리를 재현하지 않는다.

사용법: python3 tools/summarize_bench.py logs/30_crypto_bench/bench.csv [logs/29_main200/runs.csv]
"""
import csv
import statistics as st
import sys
from collections import defaultdict

MODES = ["classical", "pq", "pq_verify"]
SEGMENTS = [("T1-T2", "initiator"), ("T3-T4", "replier"), ("T5-T6", "initiator"), ("T7-T8", "replier")]


def ms(ns):
    return ns / 1e6


def main(bench_path, runs_path=None):
    rows = [r for r in csv.DictReader(open(bench_path)) if r["op"] != "FAILED"]
    ops = defaultdict(lambda: defaultdict(list))   # (mode, role, op, segment) → pre → [(first, warm)]
    segsum = defaultdict(lambda: defaultdict(lambda: [0, 0]))  # (mode, segment, pre) → rep → [first, warm]
    order = []
    for r in rows:
        key = (r["mode"], r["role"], r["op"], r["segment"])
        if key not in order:
            order.append(key)
        ops[key][r["pre"]].append((int(r["first_ns"]), int(r["warm_median_ns"])))
        s = segsum[(r["mode"], r["segment"], r["pre"])][r["rep"]]
        s[0] += int(r["first_ns"])
        s[1] += int(r["warm_median_ns"])

    print(f"파일: {bench_path}")
    print("\n[1] 연산별 중앙값 (ms)")
    print(f"  {'조합':<10}{'역할':<10}{'연산':<16}{'구간':<7}{'반복 호출':>10}{'첫 호출(spin)':>14}{'첫 호출(idle)':>14}")
    for mode in MODES:
        for key in order:
            if key[0] != mode:
                continue
            warm = st.median(w for pre in ops[key] for _f, w in ops[key][pre])
            spin = st.median(f for f, _w in ops[key]["spin"])
            idle = st.median(f for f, _w in ops[key]["idle"])
            print(f"  {key[0]:<10}{key[1]:<10}{key[2]:<16}{key[3]:<7}{ms(warm):>10.3f}{ms(spin):>14.3f}{ms(idle):>14.3f}")
        print()

    hs = {}
    if runs_path:
        for r in csv.DictReader(open(runs_path)):
            if r["status"] == "ok":
                for seg, _role in SEGMENTS:
                    a, b = seg.split("-")
                    hs.setdefault((r["condition"], seg), []).append(int(r[b + "_ns"]) - int(r[a + "_ns"]))

    print("[2] 구간별 합의 중앙값 (ms)")
    print(f"  {'조합':<10}{'구간':<7}{'반복 호출':>10}{'첫 호출(spin)':>14}{'첫 호출(idle)':>14}"
          + (f"{'핸드셰이크 실측':>16}" if hs else ""))
    totals = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    for mode in MODES:
        for seg, _role in SEGMENTS:
            warm = st.median(v[1] for pre in ("idle", "spin") for v in segsum[(mode, seg, pre)].values())
            spin = st.median(v[0] for v in segsum[(mode, seg, "spin")].values())
            idle = st.median(v[0] for v in segsum[(mode, seg, "idle")].values())
            line = f"  {mode:<10}{seg:<7}{ms(warm):>10.3f}{ms(spin):>14.3f}{ms(idle):>14.3f}"
            t = totals[mode]
            t[0] += ms(warm); t[1] += ms(spin); t[2] += ms(idle)
            if hs:
                h = st.median(hs[(mode, seg)])
                t[3] += ms(h)
                line += f"{ms(h):>16.3f}"
            print(line)
        t = totals[mode]
        print(f"  {mode:<10}{'합':<7}{t[0]:>10.3f}{t[1]:>14.3f}{t[2]:>14.3f}"
              + (f"{t[3]:>16.3f}" if hs else ""))
        print()

    if hs:
        print("[3] 계산 구간 합: 고전 대비 증가량 (ms)")
        inside = [m for m in MODES if totals[m][1] <= totals[m][3] <= totals[m][2]]
        print("    구간 합의 실측값이 첫 호출(spin: CPU를 깨운 뒤)과 첫 호출(idle: 0.3초 쉰 뒤) 사이에 있는 조합: "
              + (", ".join(inside) if inside else "없음") + f" ({len(inside)}/{len(MODES)})")
        print("    실제 핸드셰이크 직전의 CPU 상태를 벤치마크가 정확히 재현하지 못하므로 덧셈으로 나누지 않는다.")
        c = totals["classical"]
        print(f"  {'조합':<10}{'반복 호출':>10}{'첫 호출(spin)':>14}{'첫 호출(idle)':>14}{'핸드셰이크 실측':>16}"
              f"{'반복÷실측':>10}{'실측÷첫(spin)':>14}")
        for mode in MODES:
            t = totals[mode]
            d = [t[i] - c[i] for i in range(4)]
            share = f"{d[0] / d[3]:>10.0%}" if mode != "classical" else f"{'':>10}"
            if mode == "classical":
                print(f"  {mode:<10}{'(기준)':>10}{'':>14}{'':>14}{'':>16}{share}{t[3] / t[1]:>14.2f}")
            else:
                print(f"  {mode:<10}{d[0]:>+10.3f}{d[1]:>+14.3f}{d[2]:>+14.3f}{d[3]:>+16.3f}{share}{t[3] / t[1]:>14.2f}")

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    main(*sys.argv[1:])
