"""tt_protocol 离线单测：全部向量来自真机抓包 (dot devices/tt-thermometer/research/)。

不依赖 BLE/HA，纯协议编解码验证。
"""
import sys
from pathlib import Path

import importlib.util
_proto = Path(__file__).resolve().parents[1] / "custom_components/tt_thermometer/tt_protocol.py"
_spec = importlib.util.spec_from_file_location("tt_protocol", _proto)
p = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p)


def test_crc8_known():
    # 真机 cmd0 实测帧，末字节 0xb6 即 crc8
    pkt = bytes.fromhex("01800004e9186b000000000000000000000000b6")
    assert p.verify_packet(pkt)


def test_build_cmd0_matches_capture():
    # 同一时间戳 0x6b18e9 应复现出真机帧；时间戳每次不同，故固定时间点比对
    pkt = p.build_cmd0(0x6B18E9)
    assert pkt.hex() == "01800004e9186b000000000000000000000000b6"
    assert pkt[0] == 0x01 and pkt[1] == 0x80 and pkt[2:4] == bytes.fromhex("0004")


def test_cmd1_verify_packets():
    pkts = p.build_cmd1_verify()
    assert len(pkts) == 10
    # 抓包首片: 0100019901010101010101010101010101010192
    assert pkts[0].hex() == "0100019901010101010101010101010101010192"
    # 抓包含 deviceKey 的片: 010237383331393231323037000000000000006e
    assert any(x.hex() == "010237383331393231323037000000000000006e" for x in pkts)
    # 全部 crc 校验通过
    assert all(p.verify_packet(x) for x in pkts)


def test_build_cmd2():
    pkt = p.build_cmd2(4)
    assert pkt.hex() == "0180020104000000000000000000000000000079"
    assert p.verify_packet(pkt)


def test_parse_dp_humidity():
    # 抓包 dpid4 响应 data=0a020440... -> {4: 0x40=64}
    payload = "0a020440" + "00" * 24
    assert p.parse_dp(payload) == {4: 64}


def test_decode_temperature_kelvin():
    # 抓包 dpid30: 0a031e940b -> 0x0b94=2964 -> (2964-2730)/10 = 23.4
    dps = p.parse_dp("0a031e940b" + "00" * 24)
    assert dps[30] == 2964
    st = p.decode_dps(dps)
    assert st.temperature == 23.4


def test_decode_temp_fallback_dpid8():
    st = p.decode_dps({8: 263})
    assert st.temperature == 26.3


def test_decode_full_real_sample():
    # 真机一次完整采样: {4:64, 9:1028, 30:2964} -> 23.4C / 64% / battery 1028
    st = p.decode_dps({4: 64, 9: 1028, 30: 2964})
    assert st.temperature == 23.4
    assert st.humidity == 64
    assert st.battery_raw == 1028


def test_lit_str_hex_to_int():
    # dpid30 value "940b" -> 0x0b94 = 2964
    assert p.lit_str_hex_to_int("940b") == 2964
    assert p.lit_str_hex_to_int("4000"[:2]) == 0x40


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
