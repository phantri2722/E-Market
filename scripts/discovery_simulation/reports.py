import csv
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit


SECRET_KEYS = {"authorization", "access_token", "refresh_token", "token", "password", "cookie",
               "set-cookie", "database_url", "amqp_url", "interest_embedding", "embedding", "email"}


def redact(value):
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items() if key.lower() not in SECRET_KEYS}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


def compare_pages(before, after, relevant=()):
    relevant = {str(product) for product in relevant}
    old = {str(item["id"]): i for i, item in enumerate(before["items"], 1)}
    new = {str(item["id"]): i for i, item in enumerate(after["items"], 1)}
    ids = sorted(old.keys() | new.keys(), key=int)
    rows = [{"product_id": pid, "before_rank": old.get(pid), "after_rank": new.get(pid),
             "rank_gain": old[pid] - new[pid] if pid in old and pid in new else None,
             "relevant": pid in relevant} for pid in ids]
    # None means outside the observed page, not outside the whole catalog.
    return {"top_k_overlap": len(old.keys() & new.keys()),
            "before_relevant": len(old.keys() & set(relevant)),
            "after_relevant": len(new.keys() & set(relevant)), "ranks": rows}


def write_preview(path):
    """Render existing redacted snapshots; never calls an API or re-runs a scenario."""
    path = Path(path)
    def read(name, default):
        file = path / name
        return json.loads(file.read_text(encoding="utf-8")) if file.exists() else default
    before, after = read("before.json", {}), read("after.json", {})
    checks, result = read("checks.json", []), read("result.json", {})
    def page(snapshot):
        api = snapshot.get("api", {})
        mode = escape(str(api.get("mode", api.get("ranking_at", ""))))
        cards = []
        for rank, product in enumerate(api.get("items", [])[:8], 1):
            raw_url = product.get("primary_image_url") or ""
            image = (f'<img loading="lazy" src="{escape(raw_url, quote=True)}" alt="">'
                     if urlsplit(raw_url).scheme in {"http", "https"} else '<div class="no-image">—</div>')
            name = escape(str(product["name"]))
            price = f'{int(product["unit_price_vnd"]):,}'.replace(",", ".")
            cards.append(f'<li><span class="rank">{rank:02}</span>{image}<div><strong>{name}</strong>'
                         f'<p>{price} đ · ID {escape(str(product["id"]))}</p></div></li>')
        return f'<p class="mode">{mode}</p><ol>{"".join(cards)}</ol>'
    sections = []
    for key, snapshot in before.items():
        if key not in after:
            continue
        title = escape(key.replace("_", " ").title())
        sections.append(f'<section><h2>{title}</h2><div class="columns"><article><h3>Trước giả lập</h3>'
                        f'{page(snapshot)}</article><article><h3>Sau giả lập</h3>{page(after[key])}'
                        '</article></div></section>')
    check_rows = "".join(f'<li class="{("pass" if c["passed"] else "fail")}">'
                         f'{"✓" if c["passed"] else "✕"} {escape(c["name"])}</li>' for c in checks)
    status = escape(result.get("status", "Chưa hoàn tất"))
    document = '''<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Discovery simulation</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f2;color:#172d27;font:15px/1.5 system-ui,sans-serif}
main{max-width:1400px;margin:auto;padding:40px 28px}header{border-bottom:2px solid #193f32;padding-bottom:20px}
.eyebrow{letter-spacing:.15em;text-transform:uppercase;font-size:12px}h1{font-size:38px;margin:8px 0}
h2{margin:38px 0 14px}h3{margin:0}.columns{display:grid;grid-template-columns:1fr 1fr;gap:22px}
article{background:white;padding:22px;border:1px solid #d9e1db;border-radius:12px}.mode{color:#356451;font-size:13px}
ol{list-style:none;padding:0;margin:0}ol li{display:flex;align-items:center;gap:14px;padding:16px 0;border-top:1px solid #e4e9e5}
.rank{font-size:13px;color:#728477}img,.no-image{width:72px;height:72px;object-fit:contain;flex-shrink:0}
strong{font-weight:600;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
li p{margin:6px 0 0;font-size:13px;color:#65736b}a{color:#1a664b}.checks{columns:2;list-style:none;padding:0}
.checks li{padding:6px 0;break-inside:avoid}.pass{color:#186343}.fail{color:#a22d2d}
footer{margin-top:32px;color:#65736b;font-size:13px}@media(max-width:800px){.columns{grid-template-columns:1fr}.checks{columns:1}}
</style><main><header><p class="eyebrow">E-Market / Discovery simulation</p><h1>Hành vi thay đổi gợi ý thế nào?</h1>'''
    document += f'<p>Run: {escape(path.name)} · Trạng thái: <strong>{status}</strong></p>'
    document += '<p>Hiển thị 8 vị trí đầu. Snapshot JSON lưu đầy đủ trang đã đo.</p></header>'
    document += "".join(sections) + f'<h2>Kiểm tra</h2><ul class="checks">{check_rows}</ul>'
    document += '''<footer><a href="timings.csv">Thời gian đo (CSV)</a> · <a href="rank_changes.csv">Thứ hạng (CSV)</a>
 · <a href="manifest.json">Cấu hình</a><p>Ảnh tải từ URL trong catalog; không phải ảnh do AI sinh.
Đây là demo trên một nhóm sản phẩm đã chọn, chưa phải benchmark chất lượng toàn catalog.</p></footer></main></html>'''
    (path / "report.html").write_text(document, encoding="utf-8")


class Report:
    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=False)
        self.actions, self.timings, self.checks, self.comparisons = [], [], [], []

    def json(self, filename, data):
        (self.path / filename).write_text(json.dumps(redact(data), indent=2, ensure_ascii=False,
                                                   default=str) + "\n", encoding="utf-8")

    def action(self, data):
        data = redact(data)
        self.actions.append(data)
        with (self.path / "actions.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(data, ensure_ascii=False, default=str) + "\n")

    def check(self, name, passed, **evidence):
        self.checks.append({"name": name, "passed": bool(passed), **evidence})

    def finish(self):
        self.json("checks.json", self.checks)
        self.json("comparisons.json", self.comparisons)
        for name, rows in (("timings", self.timings), ("rank_changes", [
            {"scenario": entry["scenario"], **row}
            for entry in self.comparisons for row in entry["ranks"]
        ])):
            fields = list(dict.fromkeys(key for row in rows for key in row))
            with (self.path / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(redact(rows))
        write_preview(self.path)
