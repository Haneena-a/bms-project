"""
points.py  --  خريطة نقاط BACnet (مصدر الحقيقة الوحيد للمطوّر والقارئ).

اتفاقية الترقيم:  instance = رقم_المنطقة * 100 + offset
  Z1 -> 101..108 ، Z2 -> 201..208 ، Z3 -> 301..308
اتفاقية الأسماء: B1_<Zone>_<SYS>_<POINT>  (نفس قاموس Tags بالتوصيف، بدل النقاط شرطة سفلية)
"""
from dataclasses import dataclass

BUILDING = "B1"
ZONES = ["Z1", "Z2", "Z3"]
DEVICE_ID = 2001                      # معرّف الجهاز الافتراضي (Device Instance)
SIM_TIME_NAME = f"{BUILDING}_SIM_TIME"  # characterstringValue instance 1 : ISO-8601 UTC
SIM_TIME_INSTANCE = 1


@dataclass(frozen=True)
class Point:
    zone: str
    key: str        # مفتاح داخلي
    obj: str        # نوع الكائن كما يكتبه BAC0 بالقراءة
    instance: int
    name: str
    units: str      # وحدة BACnet (Engineering Units)


# key: (offset, نوع الكائن, اسم النقطة, الوحدة)
_DEFS = {
    "lgt_p":     (1, "analogInput", "LGT_P_kw",   "kilowatts"),
    "hvac_p":    (2, "analogInput", "HVAC_P_kw",  "kilowatts"),
    "lgt_e":     (3, "analogInput", "LGT_E_kwh",  "kilowattHours"),
    "hvac_e":    (4, "analogInput", "HVAC_E_kwh", "kilowattHours"),
    "t_in":      (5, "analogInput", "ENV_T_in",   "degreesCelsius"),
    "t_out":     (6, "analogInput", "ENV_T_out",  "degreesCelsius"),
    "occ":       (7, "analogInput", "OCC_count",  "noUnits"),
    "lgt_state": (8, "binaryInput", "LGT_state",  ""),
}


def zone_points(zone: str) -> dict:
    n = int(zone[1:])
    return {
        k: Point(zone, k, obj, n * 100 + off, f"{BUILDING}_{zone}_{tag}", units)
        for k, (off, obj, tag, units) in _DEFS.items()
    }


ALL_POINTS = {z: zone_points(z) for z in ZONES}

# ربط النقاط برسائل MQTT حسب عقد المشروع (القسم 7 بالتوصيف)
# (topic_suffix, {حقل_الرسالة: (مفتاح_النقطة, تحويل)})
def _r(v):
    """BACnet Real = float32 → نقرّب لـ 3 خانات حتى لا تظهر شوائب مثل 24.870529174804688"""
    return round(float(v), 3)


MESSAGES = [
    ("power/light",  {"kw":    ("lgt_p", _r)}),
    ("power/hvac",   {"kw":    ("hvac_p", _r)}),
    ("energy/light", {"kwh":   ("lgt_e", _r)}),
    ("energy/hvac",  {"kwh":   ("hvac_e", _r)}),
    ("env",          {"t_in":  ("t_in", _r), "t_out": ("t_out", _r),
                      "occ":   ("occ", lambda v: int(round(float(v))))}),
    ("light_state",  {"on":    ("lgt_state", lambda v: str(v).lower() in ("active", "1", "true"))}),
]
