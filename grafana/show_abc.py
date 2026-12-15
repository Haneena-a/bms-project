import json
b = json.load(open("artifacts/baseline.json", encoding="utf-8"))
print("منطقة      a         b (T_out)    c (occ)     R2")
for z in ["Z1", "Z2", "Z3"]:
    r = b[z]["hvac_regression"]
    print(f"{z}   {r['a']:9.2f}   {r['b_T_out']:9.2f}   {r['c_occ']:9.2f}   {r['r2']:.3f}")