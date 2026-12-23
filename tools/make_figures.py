#!/usr/bin/env python3
"""측정 기록에서 논문·포스터용 그림(SVG)을 만든다. 외부 라이브러리 없이 동작한다.

그림 1  인증 세 단계와 측정 지점 T1~T8 (설명용 그림, 측정값 없음)
그림 2  1:1 인증의 구간별 시간            ← logs/29_main200/runs.csv
그림 3  늘어난 계산 시간 중 순수 연산의 몫  ← logs/30_crypto_bench/summary.txt 의 [2] 합 행
그림 4  참여자 수에 따른 계산과 대기        ← logs/32_multi_participants/handshakes.csv
그림 5  노트북과 Pi 5의 1:1 인증 비교       ← logs/29_main200/runs.csv, logs/pi5_main200/runs.csv
그림 6  Pi 5에서 참여자 수에 따른 계산과 대기 ← logs/pi5_multi30/handshakes.csv
(그림 5, 6은 Pi 5 기록이 logs/ 에 있을 때만 만든다)

숫자는 모두 기록에서 다시 계산한다(그림 3만 요약 파일의 합 행을 읽는다).
사용법: python3 tools/make_figures.py [출력 폴더, 기본 figures]
"""
import csv
import math
import os
import re
import statistics as st
import sys
from collections import defaultdict

BLUE, ORANGE = "#257de0", "#f47230"          # 계산, 대기
TEXT, SUB, GRID, BG = "#191919", "#666666", "#e6e6e6", "#ffffff"
FONT = "'Apple SD Gothic Neo','Pretendard','Noto Sans KR',sans-serif"
NAMES = {"classical": "고전", "pq": "PQC 원본", "pq_verify": "PQC 검증 포함"}
CONDS = ["classical", "pq", "pq_verify"]
GAP = 2  # 맞닿은 조각 사이의 틈(px)


class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.el = w, h, []
        self.el.append(f'<rect width="{w}" height="{h}" fill="{BG}"/>')

    def text(self, x, y, s, size=13, anchor="start", fill=TEXT, weight=400):
        self.el.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" '
                       f'fill="{fill}" font-weight="{weight}">{s}</text>')

    def line(self, x1, y1, x2, y2, color=GRID, width=1):
        self.el.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                       f'stroke="{color}" stroke-width="{width}"/>')

    def rect(self, x, y, w, h, fill):
        if w > 0 and h > 0:
            self.el.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}"/>')

    def bar_right(self, x, y, w, h, fill, r=4):
        """오른쪽 끝만 둥근 가로 막대"""
        r = min(r, w, h / 2)
        self.el.append(f'<path d="M{x:.1f},{y:.1f} H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} '
                       f'V{y + h - r:.1f} Q{x + w:.1f},{y + h:.1f} {x + w - r:.1f},{y + h:.1f} H{x:.1f} Z" fill="{fill}"/>')

    def bar_top(self, x, y, w, h, fill, r=4):
        """위쪽 끝만 둥근 세로 막대"""
        r = min(r, h, w / 2)
        self.el.append(f'<path d="M{x:.1f},{y + h:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} '
                       f'H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} V{y + h:.1f} Z" fill="{fill}"/>')

    def legend(self, x, y, items):
        for color, label in items:
            self.rect(x, y - 10, 12, 12, color)
            self.text(x + 18, y, label, 13, fill=SUB)
            x += 18 + text_width(label, 13) + 24

    def save(self, path):
        with open(path, "w") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
                    f'width="{self.w}" height="{self.h}" font-family="{FONT}">\n' + "\n".join(self.el) + "\n</svg>\n")
        print("저장:", path)


def text_width(s, size):
    """대략의 글자 폭(px): 한글은 1em, 그 밖은 0.56em"""
    return sum(size if ord(ch) > 0x2E80 else size * 0.56 for ch in s)


# ───────────────────────── 그림 1 ─────────────────────────
def figure1(out):
    w, h, ax, bx, box_w, box_h = 860, 418, 300, 560, 120, 36
    s = Svg(w, h)
    s.el.append(f'<defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">'
                f'<path d="M0,0 L9,4.5 L0,9 Z" fill="{ORANGE}"/></marker></defs>')
    s.text(24, 30, "인증의 세 단계와 측정 지점 T1~T8", 17, weight=600)
    s.legend(24, 58, [(BLUE, "계산 구간 (한 참여자 안에서 처리)"), (ORANGE, "대기 구간 (메시지 전달)")])
    s.text(ax, 96, "개시자 A", 14, "middle", weight=600)
    s.text(bx, 96, "응답자 B", 14, "middle", weight=600)
    s.line(ax, 106, ax, 372)
    s.line(bx, 106, bx, 372)
    steps = [  # (누구, 구간, 설명 첫 줄, 설명 둘째 줄)
        ("A", "T1–T2", "Request 작성", "키 쌍 생성, 인증서와 공개키를 담음"),
        ("B", "T3–T4", "Request 처리, Reply 작성", "인증서 확인, 공유 비밀 생성, 서명"),
        ("A", "T5–T6", "Reply 처리, Final 작성", "인증서·서명 검증, 공유 비밀 복원, 서명"),
        ("B", "T7–T8", "Final 처리", "서명 검증 → 상호 인증 완료"),
    ]
    arrows = [("Request", "T2–T3"), ("Reply", "T4–T5"), ("Final", "T6–T7")]
    y, pitch = 118, 66
    for i, (who, seg, line1, line2) in enumerate(steps):
        cx = ax if who == "A" else bx
        top = y + i * pitch
        s.rect(cx - box_w / 2, top, box_w, box_h, BLUE)
        s.text(cx, top + 23, seg, 13.5, "middle", "#ffffff", 600)
        if who == "A":
            s.text(cx - box_w / 2 - 12, top + 15, line1, 13, "end", weight=600)
            s.text(cx - box_w / 2 - 12, top + 32, line2, 12, "end", SUB)
        else:
            s.text(cx + box_w / 2 + 12, top + 15, line1, 13, weight=600)
            s.text(cx + box_w / 2 + 12, top + 32, line2, 12, fill=SUB)
        if i < 3:  # 이 단계가 끝난 뒤 상대에게 가는 메시지
            name, wait = arrows[i]
            x1, x2 = (ax + box_w / 2, bx - box_w / 2) if who == "A" else (bx - box_w / 2, ax + box_w / 2)
            y1, y2 = top + box_h, top + pitch
            s.el.append(f'<line x1="{x1 + (4 if who == "A" else -4):.1f}" y1="{y1:.1f}" x2="{x2 + (-4 if who == "A" else 4):.1f}" '
                        f'y2="{y2:.1f}" stroke="{ORANGE}" stroke-width="2" marker-end="url(#arrow)"/>')
            s.text((ax + bx) / 2, y1 - 7, f"{name} 전달 ({wait})", 12.5, "middle", weight=600)
    s.text(24, h - 14, "T1~T8은 본 연구가 플러그인에 추가한 시각 기록 지점이다. 계산 = 파란 구간 네 개의 합, 대기 = 전체(T1→T8) − 계산.", 11.5, fill=SUB)
    s.save(f"{out}/fig1_handshake.svg")


# ───────────────────────── 그림 2 ─────────────────────────
def figure2(out):
    rows = [r for r in csv.DictReader(open("logs/29_main200/runs.csv")) if r["status"] == "ok"]
    seg, total, count = {}, {}, {}
    for c in CONDS:
        rs = [[int(r[f"T{i}_ns"]) / 1e6 for i in range(1, 9)] for r in rows if r["condition"] == c]
        seg[c] = [st.median(t[i + 1] - t[i] for t in rs) for i in range(7)]
        total[c] = st.median(t[7] for t in rs)
        count[c] = len(rs)

    w, left, right, top, pitch, bar = 860, 130, 96, 92, 58, 24
    plot = w - left - right
    scale = plot / 8.0  # 0–8 ms
    h = top + pitch * 3 + 78
    s = Svg(w, h)
    s.text(24, 30, f"1:1 인증의 구간별 시간 (중앙값, 조합별 {count['pq']}회)", 17, weight=600)
    s.legend(24, 58, [(BLUE, "계산 (암호 연산이 일어나는 구간)"), (ORANGE, "대기 (메시지가 전달되는 구간)")])
    base = top + pitch * 3 - 8
    for ms in range(9):
        x = left + ms * scale
        s.line(x, top - 6, x, base)
        s.text(x, base + 18, str(ms), 12, "middle", SUB)
    s.text(left + plot / 2, base + 40, "시간 (ms)", 12, "middle", SUB)
    for i, c in enumerate(CONDS):
        y = top + i * pitch + 6
        s.text(left - 12, y + 17, NAMES[c], 14, "end")
        x = left
        for j, v in enumerate(seg[c]):
            px = v * scale
            color = BLUE if j % 2 == 0 else ORANGE
            if j == 6:
                s.bar_right(x, y, px, bar, color)
            else:
                s.rect(x, y, px - GAP, bar, color)
            if j % 2 == 0 and px - GAP >= 40:
                s.text(x + (px - GAP) / 2, y + 16.5, f"{v:.2f}", 12, "middle", "#ffffff", 600)
            x += px
        s.text(x + 8, y + 17, f"{total[c]:.2f} ms", 13, weight=600)
    s.text(24, h - 14, "막대는 일곱 구간(T1–T2 … T7–T8)의 중앙값을 차례로 이은 것이고, 오른쪽 숫자는 전체 시간(T1→T8)의 중앙값이다. 노트북(Docker) 측정.",
           11.5, fill=SUB)
    s.save(f"{out}/fig2_one_to_one.svg")
    return seg, total


# ───────────────────────── 그림 3 ─────────────────────────
def figure3(out):
    warm, measured = {}, {}
    for line in open("logs/30_crypto_bench/summary.txt"):
        m = re.match(r"\s+(classical|pq|pq_verify)\s+합\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", line)
        if m:
            warm[m.group(1)], measured[m.group(1)] = float(m.group(2)), float(m.group(5))
    assert set(warm) == set(CONDS), "요약 파일에서 합 행을 찾지 못함"

    w, left, right, top, pitch, bar = 860, 130, 96, 92, 58, 24
    plot = w - left - right
    scale = plot / 5.0  # 0–5 ms
    h = top + pitch * 2 + 78
    s = Svg(w, h)
    s.text(24, 30, "고전 대비 늘어난 계산 시간 가운데 순수 암호 연산의 몫", 17, weight=600)
    s.legend(24, 58, [(BLUE, "반복 호출 기준 순수 암호 연산의 증가"), (ORANGE, "순수 연산으로 설명되지 않는 증가")])
    base = top + pitch * 2 - 8
    for ms in range(6):
        x = left + ms * scale
        s.line(x, top - 6, x, base)
        s.text(x, base + 18, str(ms), 12, "middle", SUB)
    s.text(left + plot / 2, base + 40, "고전 대비 계산 시간 증가 (ms)", 12, "middle", SUB)
    result = {}
    for i, c in enumerate(["pq", "pq_verify"]):
        inc = measured[c] - measured["classical"]
        pure = warm[c] - warm["classical"]
        result[c] = (inc, pure, pure / inc)
        y = top + i * pitch + 6
        s.text(left - 12, y + 17, NAMES[c], 14, "end")
        px = pure * scale
        s.rect(left, y, px - GAP, bar, BLUE)
        s.text(left + (px - GAP) / 2, y + 16.5, f"{pure:.2f} ({pure / inc:.0%})", 12, "middle", "#ffffff", 600)
        rest = (inc - pure) * scale
        s.bar_right(left + px, y, rest, bar, ORANGE)
        s.text(left + px + rest / 2, y + 16.5, f"{inc - pure:.2f}", 12, "middle", "#191919", 600)
        s.text(left + px + rest + 8, y + 17, f"+{inc:.2f} ms", 13, weight=600)
    s.text(24, h - 14, "전체 증가분은 1:1 본 측정의 계산 구간 합(고전과의 차이), 순수 연산은 같은 연산을 따로 반복 호출해 잰 값(40회)이다. 노트북(Docker) 측정.",
           11.5, fill=SUB)
    s.save(f"{out}/fig3_crypto_share.svg")
    return result


# ───────────────────────── 그림 4 ─────────────────────────
def nice_axis(top):
    """세로축 끝값과 눈금 간격: 눈금이 여섯 칸을 넘지 않게 고른다"""
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500):
        if top / step <= 6:
            break
    return math.ceil(top / step - 1e-9) * step, step


def figure4(out, path="logs/32_multi_participants/handshakes.csv", name="fig4_participants",
            device="노트북(Docker)", cpus=8, max_n=None):
    per_run = defaultdict(lambda: defaultdict(list))
    for r in csv.DictReader(open(path)):
        if any(r[f"T{i}_ns"] == "" for i in range(1, 9)):
            continue
        t = [int(r[f"T{i}_ns"]) for i in range(1, 9)]
        compute = (t[1] - t[0]) + (t[3] - t[2]) + (t[5] - t[4]) + (t[7] - t[6])
        per_run[(r["condition"], int(r["n"]))][r["run"]].append((t[7] / 1e6, compute / 1e6, (t[7] - compute) / 1e6))
    ns = sorted({n for _, n in per_run if max_n is None or n <= max_n})
    table = {}
    for key, groups in per_run.items():
        tot = [st.median(v[0] for v in g) for g in groups.values()]
        comp = [st.median(v[1] for v in g) for g in groups.values()]
        wait = [st.median(v[2] for v in g) for g in groups.values()]
        table[key] = (st.median(comp), st.median(wait), st.median(x / y for x, y in zip(wait, tot)), len(groups))

    w, h, left, top, plot_h = 860, 452, 64, 118, 236
    panel_w, panel_gap, bar = 232, 26, 24
    ymax, step = nice_axis(max(table[(c, n)][0] + table[(c, n)][1] for c in CONDS for n in ns))
    scale = plot_h / ymax
    base = top + plot_h
    s = Svg(w, h)
    runs = table[("pq", ns[0])][3]
    s.text(24, 30, f"참여자 수에 따른 인증 1건의 계산과 대기 (중앙값, 조건별 {runs}회)", 17, weight=600)
    s.legend(24, 58, [(BLUE, "계산"), (ORANGE, "대기")])
    s.text(200, 58, "막대 위 숫자는 인증 시간에서 대기가 차지하는 비율", 13, fill=SUB)
    for p, c in enumerate(CONDS):
        x0 = left + p * (panel_w + panel_gap)
        s.text(x0 + panel_w / 2, top - 22, NAMES[c], 14, "middle", weight=600)
        for ms in range(0, ymax + 1, step):
            y = base - ms * scale
            s.line(x0, y, x0 + panel_w, y)
            if p == 0:
                s.text(x0 - 8, y + 4, str(ms), 12, "end", SUB)
        slot = panel_w / len(ns)
        for i, n in enumerate(ns):
            comp, wait, share, _ = table[(c, n)]
            x = x0 + i * slot + (slot - bar) / 2
            ch, wh = comp * scale, wait * scale
            s.rect(x, base - ch, bar, ch, BLUE)
            s.bar_top(x, base - ch - wh, bar, wh - GAP, ORANGE)
            s.text(x + bar / 2, base - ch - wh - 7, f"{share:.0%}", 12.5, "middle", weight=600)
            s.text(x + bar / 2, base + 18, f"{n}" + ("*" if n > cpus else ""), 12, "middle", SUB)
        s.text(x0 + panel_w / 2, base + 40, "참여자 수", 12, "middle", SUB)
    s.text(18, top + plot_h / 2, "인증 1건당 시간 (ms)", 12, "middle", SUB)
    s.el[-1] = s.el[-1].replace("<text ", f'<text transform="rotate(-90 18 {top + plot_h / 2:.1f})" ')
    s.text(24, h - 32, "막대 높이는 계산 중앙값과 대기 중앙값을 쌓은 것이다(실행별 중앙값들의 중앙값). 참여자 N개는 N(N−1)/2건의 인증을 동시에 수행한다.", 11.5, fill=SUB)
    starred = [str(n) for n in ns if n > cpus]
    star = f"* {', '.join(starred)}개는 프로세스 수가 CPU 수({cpus})를 넘는 조건이다. " if starred else ""
    s.text(24, h - 14, f"{star}{device} 측정.", 11.5, fill=SUB)
    s.save(f"{out}/{name}.svg")
    return table


# ───────────────────────── 그림 5 ─────────────────────────
def one_to_one_parts(path):
    """1:1 기록에서 조합별 (계산 중앙값, 대기 중앙값, 전체 중앙값, 정상 실행 수, 전체 실행 수)"""
    rows = list(csv.DictReader(open(path)))
    res = {}
    for c in CONDS:
        every = [r for r in rows if r["condition"] == c]
        ts = [[int(r[f"T{i}_ns"]) / 1e6 for i in range(1, 9)] for r in every if r["status"] == "ok"]
        comp = [(t[1] - t[0]) + (t[3] - t[2]) + (t[5] - t[4]) + (t[7] - t[6]) for t in ts]
        res[c] = (st.median(comp), st.median(t[7] - k for t, k in zip(ts, comp)), st.median(t[7] for t in ts),
                  len(ts), len(every))
    return res


def figure5(out, laptop="logs/29_main200/runs.csv", pi="logs/pi5_main200/runs.csv"):
    data = [("노트북", one_to_one_parts(laptop)), ("Pi 5", one_to_one_parts(pi))]
    w, left, right, top, row, group, bar = 860, 190, 96, 92, 31, 80, 22
    plot = w - left - right
    xmax, step = nice_axis(max(v[c][2] for _, v in data for c in CONDS))
    scale = plot / xmax
    h = top + group * 3 + 62
    s = Svg(w, h)
    runs = data[1][1]["pq"][3]
    s.text(24, 30, f"노트북과 Raspberry Pi 5의 1:1 인증 시간 (중앙값, 조합별 {runs}회)", 17, weight=600)
    s.legend(24, 58, [(BLUE, "계산"), (ORANGE, "대기 (메시지 전달)")])
    base = top + group * 3 - 12
    for ms in range(0, xmax + 1, step):
        x = left + ms * scale
        s.line(x, top - 6, x, base)
        s.text(x, base + 18, str(ms), 12, "middle", SUB)
    s.text(left + plot / 2, base + 40, "시간 (ms)", 12, "middle", SUB)
    for i, c in enumerate(CONDS):
        y0 = top + i * group
        s.text(24, y0 + row + 2, NAMES[c], 14, weight=600)
        for j, (dev, v) in enumerate(data):
            comp, wait, total = v[c][:3]
            y = y0 + j * row
            s.text(left - 12, y + 16, dev, 12.5, "end", SUB)
            px = comp * scale
            s.rect(left, y, px - GAP, bar, BLUE)
            if px - GAP >= 44:
                s.text(left + (px - GAP) / 2, y + 15.5, f"{comp:.2f}", 12, "middle", "#ffffff", 600)
            s.bar_right(left + px, y, wait * scale, bar, ORANGE)
            s.text(left + px + wait * scale + 8, y + 16, f"{total:.2f} ms", 13, weight=600)
    s.text(24, h - 14, "막대는 계산 중앙값과 대기 중앙값을 이은 것이고, 오른쪽 숫자는 전체 시간(T1→T8)의 중앙값이다. 두 장비의 플러그인 파일은 같다.",
           11.5, fill=SUB)
    s.save(f"{out}/fig5_laptop_vs_pi5.svg")
    return dict(data)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "figures"
    os.makedirs(out, exist_ok=True)
    figure1(out)
    seg, total = figure2(out)
    share = figure3(out)
    table = figure4(out)
    print("\n그림에 쓴 숫자 (기록과 대조용)")
    for c in CONDS:
        print(f"  그림 2 {c:<10} 전체 {total[c]:.3f} | 구간 " + " ".join(f"{v:.3f}" for v in seg[c]))
    for c, (inc, pure, ratio) in share.items():
        print(f"  그림 3 {c:<10} 증가 {inc:.3f} | 순수 연산 {pure:.3f} | 몫 {ratio:.1%}")
    def show(label, tb):
        for (c, n), (comp, wait, sh, runs) in sorted(tb.items(), key=lambda kv: (CONDS.index(kv[0][0]), kv[0][1])):
            print(f"  {label} {c:<10} N={n:<3} 계산 {comp:.2f} | 대기 {wait:.2f} | 대기 비율 {sh:.0%} | 실행 {runs}")
    show("그림 4", table)
    if os.path.exists("logs/pi5_main200/runs.csv"):
        for dev, v in figure5(out).items():
            for c in CONDS:
                comp, wait, tot, ok, n = v[c]
                print(f"  그림 5 {dev:<4} {c:<10} 계산 {comp:.3f} | 대기 {wait:.3f} | 전체 {tot:.3f} | 정상 {ok}/{n}")
    else:
        print("  그림 5: logs/pi5_main200/runs.csv 가 없어 건너뜀")
    if os.path.exists("logs/pi5_multi30/handshakes.csv"):
        show("그림 6", figure4(out, "logs/pi5_multi30/handshakes.csv", "fig6_pi5_participants", "Raspberry Pi 5", cpus=4))
    else:
        print("  그림 6: logs/pi5_multi30/handshakes.csv 가 없어 건너뜀")
