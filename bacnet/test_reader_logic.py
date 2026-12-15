"""اختبار وحدة لمنطق بناء الرسائل (بدون شبكة). تشغيل: python test_reader_logic.py"""
from bacnet_reader import build_messages

full = {"lgt_p": 3.2, "hvac_p": 11.5, "lgt_e": 10.0, "hvac_e": 20.0,
        "t_in": 24.1, "t_out": 33.0, "occ": 11.6, "lgt_state": "active"}
m = dict(build_messages("Z1", 1772326500, full, "bms_bacnet"))
assert len(m) == 6
assert m["bms_bacnet/Z1/env"] == {"t": 1772326500, "t_in": 24.1, "t_out": 33.0, "occ": 12}
assert m["bms_bacnet/Z1/light_state"]["on"] is True

# نقطة ناقصة => نحذف الرسالة المعتمدة عليها فقط، ولا نختلق قيمة (الفجوة إشارة لـ R5)
partial = {k: v for k, v in full.items() if k != "hvac_e"}
m2 = dict(build_messages("Z1", 1, partial, "bms_bacnet"))
assert "bms_bacnet/Z1/energy/hvac" not in m2 and len(m2) == 5

# قيمة float32 مشوّهة => تُقرَّب
m3 = dict(build_messages("Z1", 1, {**full, "t_out": 24.870529174804688}, "p"))
assert m3["p/Z1/env"]["t_out"] == 24.871
print("OK: all reader-logic tests passed")
