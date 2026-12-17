#!/usr/bin/env python3
"""runs.csv(반복 실행 결과)를 조건별로 요약한다. 값이 얼마나 흩어지는지 보는 용도다.

출력
  1. 조건별 성공·실패 횟수
  2. 전체 시간(T1→T8)의 중앙값, 평균, 표준편차, 변동계수(CV = 표준편차 ÷ 평균), 최소, 최대
  3. 구간별 중앙값: 계산 구간 4개와 전달 구간 3개
  4. 개시자가 발행자였는지 구독자였는지에 따른 차이
  5. 평균을 ±5% 이내로 추정하는 데 필요한 반복 횟수의 어림값

성공한 실행만 통계에 넣고, 실패는 횟수와 이유를 따로 보여 준다.
사용법: python3 tools/summarize_runs.py logs/이름/runs.csv
외부 라이브러리를 쓰지 않는다.
"""
import csv
import statistics as st
import sys
from collections import Counter, defaultdict

SEGMENTS = [("T1", "T2", "개시자 계산"), ("T2", "T3", "Request 전달"), ("T3", "T4", "응답자 계산"),
            ("T4", "T5", "Reply 전달"), ("T5", "T6", "개시자 계산"), ("T6", "T7", "Final 전달"),
            ("T7", "T8", "응답자 계산")]


def ms(ns):
    return ns / 1e6


def main(path):
    rows = list(csv.DictReader(open(path)))
    by_cond = defaultdict(list)
    fails = defaultdict(Counter)
    for r in rows:
        if r["status"] == "ok":
            by_cond[r["condition"]].append(r)
        else:
            fails[r["condition"]][r["status"]] += 1
    conds = sorted(set(r["condition"] for r in rows))

    print(f"파일: {path}  (전체 {len(rows)}회)")
    print("\n[1] 성공·실패")
    for c in conds:
        print(f"  {c:<10} 성공 {len(by_cond[c]):>3}  실패 {sum(fails[c].values()):>3}  {dict(fails[c]) or ''}")

    print("\n[2] 전체 시간 T1→T8 (ms)")
    print(f"  {'조건':<10}{'n':>4}{'중앙값':>9}{'평균':>9}{'표준편차':>9}{'CV':>7}{'최소':>8}{'최대':>8}{'±5% 필요 n':>12}")
    for c in conds:
        v = [ms(int(r["T8_ns"])) for r in by_cond[c]]
        if len(v) < 2:
            continue
        mean, sd = st.mean(v), st.stdev(v)
        cv = sd / mean
        need = (1.96 * cv / 0.05) ** 2  # 평균의 95% 신뢰구간 반폭이 평균의 5%가 되는 n
        print(f"  {c:<10}{len(v):>4}{st.median(v):>10.3f}{mean:>10.3f}{sd:>11.3f}{cv:>8.1%}"
              f"{min(v):>9.3f}{max(v):>9.3f}{need:>12.0f}")

    print("\n[3] 구간별 중앙값 (ms). 괄호는 같은 구간의 CPU 시간 중앙값")
    print(f"  {'구간':<8}{'의미':<14}" + "".join(f"{c:>20}" for c in conds))
    for a, b, name in SEGMENTS:
        cells = []
        for c in conds:
            wall = st.median(ms(int(r[b + "_ns"]) - int(r[a + "_ns"])) for r in by_cond[c])
            cpu_key = f"cpu_{a}{b}_ns"
            cpu = [ms(int(r[cpu_key])) for r in by_cond[c] if r.get(cpu_key)]
            cells.append(f"{wall:.3f}" + (f" ({st.median(cpu):.3f})" if cpu else ""))
        print(f"  {a + '-' + b:<8}{name:<14}" + "".join(f"{x:>20}" for x in cells))
    print(f"  {'계산 합':<22}" + "".join(
        f"{st.median(sum(ms(int(r[b + '_ns']) - int(r[a + '_ns'])) for a, b, n in SEGMENTS if '계산' in n) for r in by_cond[c]):>20.3f}"
        for c in conds))
    print(f"  {'전달 합':<22}" + "".join(
        f"{st.median(sum(ms(int(r[b + '_ns']) - int(r[a + '_ns'])) for a, b, n in SEGMENTS if '전달' in n) for r in by_cond[c]):>20.3f}"
        for c in conds))

    print("\n[4] 개시자 역할별 전체 시간 중앙값 (ms)")
    for c in conds:
        parts = []
        for role in ("pub", "sub"):
            v = [ms(int(r["T8_ns"])) for r in by_cond[c] if r["initiator"] == role]
            parts.append(f"개시자={role}: n={len(v)}" + (f", {st.median(v):.3f}" if v else ""))
        print(f"  {c:<10} " + " | ".join(parts))

    print("\n[5] 내장 측정값과의 차이 (T8 − 내장값, ms)")
    for c in conds:
        d = [ms(int(r["T8_ns"])) - float(r["builtin_ms"]) for r in by_cond[c] if r["builtin_ms"]]
        if d:
            print(f"  {c:<10} n={len(d)}  중앙값 {st.median(d):+.4f}  범위 {min(d):+.4f} ~ {max(d):+.4f}")

    costs = [int(r["stamp_cost_ns"]) for r in rows if r["stamp_cost_ns"]]
    loads = [float(r["load1"]) for r in rows if r["load1"]]
    if costs:
        print(f"\n시각 1회 읽기 비용: 중앙값 {st.median(costs):.0f} ns, 최대 {max(costs)} ns")
    if loads:
        print(f"측정 중 부하(load1): {min(loads):.2f} ~ {max(loads):.2f}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
