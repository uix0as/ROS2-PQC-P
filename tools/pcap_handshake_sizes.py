#!/usr/bin/env python3
"""DDS Security 핸드셰이크 메시지의 크기를 pcap 파일에서 직접 읽어 낸다.

하는 일
  1. pcap에서 UDP 패킷을 꺼내 RTPS 서브메시지(DATA, DATA_FRAG)를 해석한다.
  2. 핸드셰이크를 실어 나르는 writer(ParticipantStatelessMessage, 0x000201c3)의
     것만 골라, 여러 조각(DATA_FRAG)으로 나뉜 메시지를 하나로 다시 붙인다.
  3. 붙인 메시지(ParticipantGenericMessage)를 CDR 규칙대로 풀어서
     토큰 종류(Req/Reply/Final)와 그 안의 항목(binary property)별 바이트 수를 출력한다.
  4. 한 메시지 안에 내용이 완전히 같은 항목이 있으면 '중복'으로 표시한다.

구분해서 보고하는 세 가지 크기
  - sample  : 다시 붙인 DDS 메시지 한 개의 직렬화 크기 (RTPS 페이로드)
  - 항목 합 : 그 안의 binary property 값들의 바이트 수
  - UDP     : 실제로 전송된 UDP 페이로드 바이트 (RTPS 헤더, 재전송 포함)

사용법:  python3 tools/pcap_handshake_sizes.py logs/pcap/이름.pcap [...]
외부 라이브러리를 쓰지 않는다.
"""
import struct
import sys
from collections import OrderedDict

STATELESS_WRITER = bytes.fromhex("000201c3")  # ParticipantStatelessMessage writer
SM_DATA, SM_DATA_FRAG = 0x15, 0x16


# ---------- pcap → UDP 페이로드 ----------
def read_udp_payloads(path):
    """(시각, 출발포트, 도착포트, UDP 페이로드, IP 분할 여부)를 차례로 돌려준다."""
    with open(path, "rb") as f:
        data = f.read()
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        end = "<"
    elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        end = ">"
    else:
        raise ValueError(f"{path}: pcap 형식이 아님")
    nanosec = magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
    linktype = struct.unpack(end + "I", data[20:24])[0]
    off = 24
    while off + 16 <= len(data):
        ts_s, ts_f, caplen, _origlen = struct.unpack(end + "IIII", data[off:off + 16])
        pkt = data[off + 16:off + 16 + caplen]
        off += 16 + caplen
        t = ts_s + ts_f / (1e9 if nanosec else 1e6)
        if linktype == 276:      # Linux cooked v2 (tcpdump -i any)
            proto, ip = struct.unpack(">H", pkt[0:2])[0], pkt[20:]
        elif linktype == 113:    # Linux cooked v1
            proto, ip = struct.unpack(">H", pkt[14:16])[0], pkt[16:]
        elif linktype == 1:      # Ethernet
            proto, ip = struct.unpack(">H", pkt[12:14])[0], pkt[14:]
        else:
            raise ValueError(f"{path}: 지원하지 않는 링크 형식 {linktype}")
        if proto != 0x0800 or len(ip) < 20 or ip[9] != 17:
            continue             # IPv4 + UDP만 본다
        ihl = (ip[0] & 0x0F) * 4
        flags_frag = struct.unpack(">H", ip[6:8])[0]
        ip_fragmented = bool(flags_frag & 0x2000) or bool(flags_frag & 0x1FFF)
        udp = ip[ihl:]
        sport, dport, ulen = struct.unpack(">HHH", udp[0:6])
        yield t, sport, dport, udp[8:ulen], ip_fragmented


# ---------- RTPS 서브메시지 ----------
def rtps_submessages(payload):
    """(보낸 쪽 guidPrefix, 종류, 플래그, 본문)을 차례로 돌려준다."""
    if payload[:4] != b"RTPS":
        return
    prefix = payload[8:20]
    off = 20
    while off + 4 <= len(payload):
        sm_id, flags = payload[off], payload[off + 1]
        end = "<" if flags & 1 else ">"
        length = struct.unpack(end + "H", payload[off + 2:off + 4])[0]
        body_start = off + 4
        body_end = len(payload) if length == 0 and sm_id in (SM_DATA, SM_DATA_FRAG) \
            else body_start + length
        yield prefix, sm_id, flags, payload[body_start:body_end]
        off = body_end


def skip_inline_qos(body, off, end):
    """인라인 QoS 매개변수 목록을 건너뛴 위치를 돌려준다."""
    while off + 4 <= len(body):
        pid, plen = struct.unpack(end + "HH", body[off:off + 4])
        off += 4 + plen
        if pid == 1:             # PID_SENTINEL
            break
    return off


# ---------- CDR 읽기 ----------
class Cdr:
    def __init__(self, buf, little):
        self.b, self.o, self.e = buf, 0, "<" if little else ">"

    def align(self, n):
        self.o += (-self.o) % n

    def u32(self):
        self.align(4)
        v = struct.unpack(self.e + "I", self.b[self.o:self.o + 4])[0]
        self.o += 4
        return v

    def raw(self, n):
        v = self.b[self.o:self.o + n]
        self.o += n
        return v

    def string(self):
        n = self.u32()
        return self.raw(n).rstrip(b"\x00").decode("ascii", "replace")

    def octets(self):
        return self.raw(self.u32())


def parse_generic_message(sample):
    """ParticipantGenericMessage → (message_class_id, [(토큰 class_id, [(항목 이름, 값)])])"""
    little = sample[1] == 0x01          # 캡슐화 헤더: 00 01 = CDR little endian
    c = Cdr(sample[4:], little)         # 정렬은 캡슐화 헤더 다음부터 센다
    c.raw(24)                           # message_identity (GUID 16 + int64)
    c.raw(24)                           # related_message_identity
    c.raw(16 * 3)                       # destination participant / endpoint, source endpoint
    message_class = c.string()
    holders = []
    for _ in range(c.u32()):
        class_id = c.string()
        for _ in range(c.u32()):        # 문자열 속성(properties)
            c.string()
            c.string()
        props = []
        for _ in range(c.u32()):        # 이진 속성(binary_properties)
            name = c.string()
            props.append((name, c.octets()))
        holders.append((class_id, props))
    return message_class, holders


# ---------- 한 캡처 파일 분석 ----------
def analyse(path):
    samples = OrderedDict()   # (보낸 쪽, 일련번호) → 정보
    udp_bytes = udp_datagrams = 0
    ip_frag_seen = False
    for t, sport, dport, payload, ip_frag in read_udp_payloads(path):
        carried = False
        for prefix, sm_id, flags, body in rtps_submessages(payload):
            if sm_id not in (SM_DATA, SM_DATA_FRAG) or body[8:12] != STATELESS_WRITER:
                continue
            carried = True
            end = "<" if flags & 1 else ">"
            to_qos = struct.unpack(end + "H", body[2:4])[0]
            sn_hi, sn_lo = struct.unpack(end + "iI", body[12:20])
            key = (prefix, (sn_hi << 32) | sn_lo)
            off = 4 + to_qos
            if flags & 0x02:
                off = skip_inline_qos(body, off, end)
            s = samples.setdefault(key, {"t": t, "buf": None, "frags": set(),
                                         "nfrag": 1, "sends": 0})
            if sm_id == SM_DATA:
                s["buf"] = bytes(body[off:])
                s["sends"] += 1
            else:
                start, count, fsize, total = struct.unpack(end + "IHHI", body[20:32])
                if s["buf"] is None:
                    s["buf"] = bytearray(total)
                s["nfrag"] = -(-total // fsize)
                if start == 1:
                    s["sends"] += 1
                chunk = body[off:]
                pos = (start - 1) * fsize
                s["buf"][pos:pos + len(chunk)] = chunk
                s["frags"].update(range(start, start + count))
        if carried:
            udp_bytes += len(payload)
            udp_datagrams += 1
            ip_frag_seen |= ip_frag

    print(f"\n===== {path}")
    names = {}
    for (prefix, _sn), s in samples.items():
        who = names.setdefault(prefix, "AB"[len(names)] if len(names) < 2 else "?")
        buf = bytes(s["buf"])
        complete = s["nfrag"] == 1 or len(s["frags"]) == s["nfrag"]
        try:
            mclass, holders = parse_generic_message(buf)
        except Exception as exc:  # 해석 실패도 숨기지 않고 보여 준다
            print(f"  [{who}] sample={len(buf)}B 해석 실패: {exc}")
            continue
        for class_id, props in holders:
            total = sum(len(v) for _n, v in props)
            print(f"  [{who}] {class_id or mclass}")
            print(f"        sample={len(buf)} B, RTPS 조각={s['nfrag']}개"
                  f"{'' if complete else ' (일부 조각 누락!)'}, 전송 횟수={s['sends']},"
                  f" 항목 합={total} B")
            seen = {}
            for name, value in props:
                dup = seen.get(value) if len(value) > 32 else None
                mark = f"   <-- '{dup}'와 내용이 완전히 같음 (중복)" if dup else ""
                print(f"          {name:<22}{len(value):>6} B{mark}")
                seen.setdefault(value, name)
    print(f"  UDP 전송 합계(재전송·RTPS 헤더 포함): {udp_bytes} B, 데이터그램 {udp_datagrams}개,"
          f" IP 분할 {'있음' if ip_frag_seen else '없음'}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for p in sys.argv[1:]:
        analyse(p)
