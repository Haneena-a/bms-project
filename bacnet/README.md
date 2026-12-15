# وحدة BACnet (BAC0) — المشروع 23

**الوظيفة:** تقرأ نقاط BACnet من جهاز (افتراضي الآن، حقيقي لاحقاً) وتنشرها على MQTT **بنفس صيغة عقد المشروع**، فتندمج مع Node-RED بدون تعديل. **قراءة فقط**.

## الملفات
| الملف | الدور |
|---|---|
| `points.py` | خريطة النقاط (أرقام Instances وأسماء ووحدات) + ربطها برسائل MQTT |
| `bacnet_sim_device.py` | جهاز BACnet افتراضي. `--source demo` (قيم اصطناعية، لاختبارك لحالك) أو `--source mqtt` (يسمع **محاكي دعاء الفعلي** على `bms/building/telemetry`) |
| `bacnet_reader.py` | **الوحدة الأساسية**: تقرأ بـ BAC0 وتنشر على MQTT |
| `test_reader_logic.py` | اختبار وحدة بدون شبكة |
| `e2e_with_team_simulator.py` | **اختبار شامل بمحاكي دعاء وبياناتها الحقيقية** (يُشغَّل من جذر المشروع) |
| `e2e_test.py` | اختبار قديم بصيغة العقد الأصلية (`bms/<Z>/...`)، احتياطي |

## التشغيل (اختبار لحالك)
```bash
pip install -r requirements.txt
# طرفية 1: الجهاز الافتراضي
python bacnet_sim_device.py --ip <IP_جهازك>/24 --port 47809 --source demo
# طرفية 2: القارئ (dry-run = يطبع بدون MQTT)
python bacnet_reader.py --ip <IP_جهازك>/24 --port 47808 --target <IP_جهازك>:47809 --dry-run
```
مع MQTT حقيقي: احذفي `--dry-run` وحطي `--mqtt-host`.

## خريطة النقاط (لكل منطقة Zn: instance = n*100 + offset)
| offset | النقطة | النوع | الوحدة |
|---|---|---|---|
| 1 / 2 | LGT_P_kw / HVAC_P_kw | analogInput | kW |
| 3 / 4 | LGT_E_kwh / HVAC_E_kwh | analogInput | kWh (تراكمي) |
| 5 / 6 | ENV_T_in / ENV_T_out | analogInput | °C |
| 7 | OCC_count | analogInput | عدد |
| 8 | LGT_state | binaryInput | active/inactive |
| — | B1_SIM_TIME (instance 1) | characterstringValue | ISO-8601 UTC |

## ملاحظات اكتشفناها بالاختبار (مهمة)
1. **BAC0 الحديثة async بالكامل** (`async with BAC0.start()` و`await bacnet.read(...)`). مثبّتة `BAC0==2026.7.25`. أي مثال قديم sync ما بيشتغل.
2. **`127.0.0.1` ما اشتغل عندي**: القارئ ما استلم I-Am (فشل الاكتشاف). اشتغل لما استخدمت عنوان الجهاز الفعلي على الشبكة. استخدمي IP الشبكة، مو loopback.
3. نسختان من BAC0 على نفس الجهاز لازم **منفذان مختلفان** (الجهاز 47809، القارئ 47808).
4. **BACnet Real = float32**، فالطابع الزمني بـ epoch ما بينحفظ بدقة بكائن رقمي. لهيك `SIM_TIME` نص ISO، والقارئ بيحوّله لـ epoch. وكمان نقرّب القيم لـ 3 خانات.
5. **Polling:** BACnet ما بيعطي أحداث هون. إذا فترة القراءة أطول من خطوة المحاكاة بتضيع عينات. القارئ بينشر فقط لما `sim_time` يتقدم (بلا تكرار)، فخلّي `--interval` أقل من زمن خطوة المحاكاة الحقيقي (بالمحاكي الحقيقي: خطوة = 3 سجلات × `interval_seconds`).
6. نقطة فشلت قراءتها ← **ما بنختلق قيمة**: الرسالة المعتمدة عليها بتنحذف، والفجوة بتلتقطها قاعدة R5.

## الدمج مع main (بعد ما يخلصوا)
1. اشتغلي أولاً على `--topic-prefix bms_bacnet` (الافتراضي) حتى ما تتصادم مع المسار المباشر.
2. بالدمج النهائي: لا تنشري على `bms` وبنفس الوقت المحاكي ينشر عليه (بتتكرر القراءات). إما تعطّلوا مسار MQTT المباشر لمنطقة/إشارة، أو بتخلّوا الـ prefix منفصل وتضيفوا Subscribe بـ Node-RED.
3. شغّلي الجهاز بـ `--source mqtt`: بيحوّل سجلات `bms/building/telemetry` (واط → كيلوواط، `person_count` → OCC، `light_feedback` → حالة الإنارة) لكائنات BACnet.
4. **السرعة:** `interval_seconds` بـ `simulator/config/mqtt_config.yaml` افتراضياً 0.01 ثانية، يعني ~33 خطوة زمنية بالثانية، والقارئ ما بيلحق. للعرض خلّيها 0.3–0.5، والقارئ `--interval 0.2`.
5. جهاز BACnet بينتظر وصول سجلات المناطق الثلاث لنفس `sim_time` قبل ما يقدّم `B1_SIM_TIME`، حتى ما تقرأ لقطة نصفها قديم.

## شو انختبر وشو لا
- ✅ مُختبَر (Linux، Python 3.12): الجهاز الافتراضي، القراءة عبر BAC0، النشر على MQTT (broker بايثون amqtt)، والدورة الكاملة **بمحاكي دعاء الحقيقي**: بيانات `data_v1_f1.csv` حول بداية العطل F1، وبان انتقال الإنارة لـ 4 kW مع occ=0.
- ⚠️ غير مُختبَر: Mosquitto الفعلي، Windows/macOS، جهاز BACnet حقيقي، وربطها مع Node-RED وGrafana وGazebo (قرأت ملفاتهم ولم أشغّلها).
