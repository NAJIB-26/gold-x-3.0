"""يبني صفحة ثابتة مستقلة (dist/index.html) لرادار مخاطر الذهب.

التشغيل:  python site/build.py --gold data/xauusd_d1_bid_2000_2026.csv --out dist
السعر الحي يقرأه المتصفح من data.json على فرع main (قراءة فقط) ولا يُكتب أي شيء هناك.
"""
import argparse
import html
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from goldx.history import load_gold_csv  # noqa: E402
from goldx.score import current_risk  # noqa: E402

LIVE_URL = "https://raw.githubusercontent.com/NAJIB-26/gold-x-3.0/main/data.json"
REPO_URL = "https://github.com/NAJIB-26/gold-x-3.0"

TEMPLATE = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>رادار مخاطر الذهب</title>
<meta name="description" content="مؤشر مخاطر هبوط الذهب خلال شهر، مقيس تاريخياً وبصدق عن حدوده.">
<style>
:root{--bg:#f6f4ef;--card:#fff;--ink:#1c1b18;--muted:#6b675d;--line:#e4e0d6;--gold:#b8860b;--ok:#2f7d4f;--warn:#b3402a;--warn-bg:#fbeae6;--ok-bg:#e7f3ec}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#14130f;--card:#1f1d18;--ink:#f1eee6;--muted:#a39e90;--line:#34312a;--gold:#e0b341;--ok:#6cc08b;--warn:#f08a74;--warn-bg:#3a201a;--ok-bg:#17301f}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif}
main{max-width:760px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:1.6rem;margin:0 0 4px}
.sub{color:var(--muted);margin:0 0 24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin-bottom:16px}
.card h2{font-size:1.05rem;margin:0 0 12px;color:var(--muted);font-weight:600}
.big{font-size:2.4rem;font-weight:700;line-height:1.2;font-variant-numeric:tabular-nums}
.row{display:flex;flex-wrap:wrap;gap:16px;align-items:baseline;justify-content:space-between}
.badge{display:inline-block;padding:6px 16px;border-radius:999px;font-weight:700;font-size:1.2rem}
.badge.high{background:var(--warn-bg);color:var(--warn)}
.badge.norm{background:var(--ok-bg);color:var(--ok)}
.badge.off{background:var(--line);color:var(--muted)}
.muted{color:var(--muted);font-size:.92rem}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:8px 6px;border-bottom:1px solid var(--line)}
th{color:var(--muted);font-weight:600;font-size:.9rem}
.bar{height:10px;border-radius:5px;background:var(--line);overflow:hidden;min-width:80px}
.bar i{display:block;height:100%;background:var(--gold)}
ul{margin:8px 0 0;padding-inline-start:20px}
li{margin:4px 0}
a{color:var(--gold)}
.note{border-inline-start:4px solid var(--gold);padding:8px 12px;background:var(--bg);border-radius:6px}
footer{color:var(--muted);font-size:.85rem;margin-top:24px}
</style>
</head>
<body>
<main>
<h1>رادار مخاطر الذهب</h1>
<p class="sub">يقدّر احتمال هبوط الذهب __DROP__% أو أكثر خلال __HORIZON__ جلسة (نحو شهر). لا يتنبأ بالسعر.</p>

<section class="card" aria-labelledby="live-h">
<h2 id="live-h">سعر الذهب الآن (XAU/USD)</h2>
<div class="row">
<div class="big" id="live-price">…</div>
<div class="muted" id="live-meta">جارٍ التحميل</div>
</div>
</section>

<section class="card" aria-labelledby="radar-h">
<h2 id="radar-h">مستوى الخطر</h2>
__RADAR__
</section>

<section class="card" aria-labelledby="hist-h">
<h2 id="hist-h">كم مرة هبط الذهب فعلاً بعد كل مستوى؟</h2>
__TABLE__
<p class="muted">الأرقام من اختبار رجعي متدرج (كل يوم يُقيَّم بنموذج دُرِّب على ما قبله فقط). المتوسط العام: __BASE__% من الأيام تبعها هبوط بهذا الحجم.</p>
</section>

<section class="card" aria-labelledby="limits-h">
<h2 id="limits-h">حدود هذا المؤشر</h2>
<ul>
<li>الإشارة <strong>متواضعة</strong>: القدرة على الترتيب AUC = __AUC__ (0.5 = صدفة).</li>
<li>يميّز الأيام الأخطر فقط؛ بين «عادي» وما دونه لا فرق قابلاً للقياس، لذلك له مستويان.</li>
<li>مبني على السعر وحده. الهبوط الأكبر (8% فأكثر) والأفق الأطول لم يجتازا الاختبار، فلا يُعرضان.</li>
<li>الأيام المتجاورة متداخلة، فعدد الأحداث المستقلة أقل بكثير من العدد الظاهر.</li>
<li>أداة لدعم القرار وليست توصية استثمارية ولا تضمن نتيجة.</li>
</ul>
</section>

<footer>
آخر شمعة في بيانات الرادار: __ASOF__ · نطاق الاختبار: __RANGE__ · <a href="__REPO__">المصدر على GitHub</a>
</footer>
</main>
<script>
(function(){
  var url = "__LIVE__";
  var priceEl = document.getElementById("live-price"), metaEl = document.getElementById("live-meta");
  fetch(url + "?v=" + Math.floor(Date.now() / 300000), {cache: "no-store"})
    .then(function(r){ if(!r.ok) throw new Error(r.status); return r.json(); })
    .then(function(d){
      var p = Number(d.current_price);
      if(!isFinite(p) || p <= 0) throw new Error("bad price");
      priceEl.textContent = "$" + p.toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
      var ch = Number(d.price_change), parts = [];
      if(isFinite(ch)) parts.push("‎" + (ch >= 0 ? "+" : "") + (ch * 100).toFixed(2) + "%‎ يومياً");
      var t = d.updated_at ? new Date(d.updated_at) : null;
      if(t && !isNaN(t)){
        var mins = Math.round((Date.now() - t.getTime()) / 60000);
        parts.push(mins < 90 ? "محدّث منذ " + mins + " دقيقة" : "⚠️ آخر تحديث منذ " + Math.round(mins / 60) + " ساعة");
      }
      metaEl.textContent = parts.join(" · ");
    })
    .catch(function(){ priceEl.textContent = "—"; metaEl.textContent = "تعذر تحميل السعر الآن"; });
})();
</script>
</body>
</html>
"""


def _ltr(text):
    """يعزل نصاً لاتينياً (تاريخ) داخل فقرة RTL حتى لا ينعكس ترتيبه."""
    return f'<bdi dir="ltr">{html.escape(str(text))}</bdi>'


def _pct(value, digits=1):
    return f"{value * 100:.{digits}f}"


def _radar_block(result):
    if not result.get("gate_passed") or "level" not in result:
        return ('<span class="badge off">لا توجد إشارة موثوقة</span>'
                '<p class="muted">لم يتفوّق المؤشر على المعدل التاريخي في الاختبار الأخير، فلا نعرض مستوى.</p>')
    high = result["level_index"] == 1
    css, text = ("high", "مرتفع") if high else ("norm", "عادي")
    rate = result["levels"][1 if high else 0]["event_rate"]
    explain = (
        "الظروف الحالية تشبه أياماً تبعها هبوط بهذا الحجم في نحو %s%% من المرات تاريخياً (المتوسط العام %s%%)."
        % (_pct(rate, 0), _pct(result["base_rate"], 0))
    )
    return (f'<span class="badge {css}">{text}</span>'
            f'<p>{html.escape(explain)}</p>'
            f'<p class="muted">محسوب على إغلاق {_ltr(result["as_of"])}.</p>')


def _table_block(result):
    if "levels" not in result:
        return '<p class="muted">لا توجد بيانات كافية.</p>'
    top = max(level["event_rate"] for level in result["levels"]) or 1
    rows = []
    for level in result["levels"]:
        width = round(level["event_rate"] / top * 100)
        rows.append(
            f'<tr><td>{html.escape(level["level"])}</td><td>{_pct(level["event_rate"])}%</td>'
            f'<td><div class="bar" role="img" aria-label="{_pct(level["event_rate"])}%"><i style="width:{width}%"></i></div></td>'
            f'<td>{level["n"]:,}</td></tr>'
        )
    return ('<table><thead><tr><th>المستوى</th><th>نسبة الهبوط الفعلية</th><th></th><th>عدد الأيام</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table>")


def render(result):
    evaluation = result.get("evaluation", {})
    values = {
        "__DROP__": _pct(result["drop"], 0),
        "__HORIZON__": str(result["horizon"]),
        "__RADAR__": _radar_block(result),
        "__TABLE__": _table_block(result),
        "__BASE__": _pct(result.get("base_rate", 0), 1),
        "__AUC__": f'{evaluation.get("auc", 0):.2f}',
        "__ASOF__": _ltr(result["as_of"]),
        "__RANGE__": " – ".join(_ltr(day) for day in evaluation.get("test_range", ["—", "—"])),
        "__REPO__": REPO_URL,
        "__LIVE__": LIVE_URL,
    }
    page = TEMPLATE
    for key, value in values.items():
        page = page.replace(key, value)
    return page


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", default=os.path.join(ROOT, "data", "xauusd_d1_bid_2000_2026.csv"))
    parser.add_argument("--out", default="dist")
    args = parser.parse_args(argv)

    result = current_risk(load_gold_csv(args.gold))
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as file:
        file.write(render(result))
    with open(os.path.join(args.out, "risk.json"), "w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    with open(os.path.join(args.out, ".nojekyll"), "w", encoding="utf-8") as file:
        file.write("")
    print(f"built {args.out}/index.html  level={result.get('level')} as_of={result['as_of']}")


if __name__ == "__main__":
    main()
