"""درجة الخطر الحالية للذهب مع جدول معايرة تاريخي صادق، لعرضها في الصفحة المستقلة.

نستخدم نموذج السعر وحده (L2=100): هو الأطول اختباراً (2004–2026) والأقل حساسية لإعدادات التنظيم.
المستوى (عادي/مرتفع) بقطع عند الثلث الأعلى من توزيع تنبؤات الاختبار الرجعي، ويُعرض بجانبه معدل الهبوط الفعلي.
جُمع المستويان الأدنى لأن معدل الهبوط فيهما متطابق تقريباً (النموذج لا يميّز بينهما).
"""
import argparse
import json

import numpy as np

from . import risk
from .history import load_gold_csv

L2_FINAL = 100.0
LEVELS = ("عادي", "مرتفع")


def current_risk(gold, horizon=20, drop=0.05, l2=L2_FINAL):
    X, y, dates = risk.build_inputs(gold, None, horizon, drop, use_macro=False)
    evaluation = risk.evaluate(X, y, horizon, l2=l2)
    out = {
        "as_of": str(gold["dates"][-1]),
        "horizon": horizon,
        "drop": drop,
        "model": "انحدار لوجستي منتظم على ميزات السعر (L2=%g)" % l2,
        "evaluation": {k: v for k, v in evaluation.items() if k != "calibration_by_quintile"},
        "gate_passed": bool(evaluation.get("gate_passed")),
    }
    if not evaluation.get("ok"):
        return out
    out["evaluation"]["test_range"] = [str(dates[evaluation["first_test_index"]]), str(dates[-1])]

    index, pm, _ = risk.walk_forward(X, y, horizon, l2=l2)
    actual = y[index]
    cut = float(np.quantile(pm, 2 / 3))
    bucket = (pm > cut).astype(int)
    out["levels"] = [
        {"level": LEVELS[b], "event_rate": float(actual[bucket == b].mean()),
         "mean_prob": float(pm[bucket == b].mean()), "n": int((bucket == b).sum())}
        for b in range(2)
    ]
    out["base_rate"] = float(actual.mean())

    params = risk.fit_logistic(X, y, l2)
    latest = risk.price_feature_matrix(gold["close"])[-1]
    probability = float(risk.predict_logistic(params, latest)[0])
    level = int(probability > cut)
    out.update({"probability": probability, "level": LEVELS[level], "level_index": level, "cut": cut})
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", default="data/xauusd_d1_bid_2000_2026.csv")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    result = current_risk(load_gold_csv(args.gold))
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as file:
            file.write(text)
    print(text)
    return result


if __name__ == "__main__":
    main()
