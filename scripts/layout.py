#!/usr/bin/env python3
"""输出与离线图谱同源的布局坐标，无需浏览器或第三方包。"""
import argparse
import json
from pathlib import Path

ATLAS = Path(__file__).resolve().parents[1] / "references" / "atlas.html"
SCALE = {"pt": 1, "px": 4 / 3, "cm": 2.54 / 72, "emu": 12700}
NAMES = ["研究背景", "研究现状", "研究路线", "第一项研究", "第二项研究", "第三项研究"]


def read_data():
    html = ATLAS.read_text(encoding="utf-8")
    marker = '<script id="blueprints" type="application/json">'
    block = html.partition(marker)[2].partition("</script>")[0]
    if not block:
        raise ValueError("图谱数据缺失，请保留完整的技能目录。")
    return json.loads(block)


def layers(data, key, tasks):
    page = data["layouts"][key]
    parts = page["parts"]
    if tasks == 3:
        return parts
    variant = data["twoTasks"]
    if key == "B":
        return variant["B"]
    if not page["section"]:
        return parts
    start = next(i for i, p in enumerate(parts) if "slot" in p)
    end = next(i for i, p in enumerate(parts) if p["style"] == "gold") + 2
    body = variant["H"] if key == "H" else parts[end:]
    return parts[:start] + variant["tabs"] + parts[end - 2:end] + body


def layout(data, key, unit="pt", section=None, lines=1, tasks=3):
    page = data["layouts"][key]
    section = section or min(page["section"], tasks + 3) or (1 if key == "C" else 0)
    guidance = page["note"].replace("六条底线", "五条底线") if tasks == 2 else page["note"]
    scale = SCALE[unit]

    def convert(value):
        return round(value * scale) if unit == "emu" else round(value * scale, 4)

    parts = []
    for item in layers(data, key, tasks):
        part = item.copy()
        x, y, w, h = part["box"]
        if part.get("slot"):
            if part.get("flatRight"):
                w = 954.5 - x
            if part["slot"] == section:
                x, w = x + 11, w - 11
                part["style"] = "current"
        if part["style"] == "gold":
            x = 65.3 + (section - 1) * (169.8 if tasks == 2 else 141.5)
        if key == "C":
            if part["style"] == "chapNumber":
                part["text"] = f"{section:02d}"
            if part["style"] == "chapTitle":
                part["text"] = NAMES[section - 1]
            if lines == 2 and "twoBox" in part:
                x, y, w, h = part["twoBox"]
                if "twoLines" in part:
                    part["lines"] = part["twoLines"]
                    part.pop("text", None)
        for prop in ("twoLines", "twoBox"):
            part.pop(prop, None)
        part["box"] = [convert(v) for v in (x, y, w, h)]
        for prop in ("bottomWidth", "slant", "edgeDrop"):
            if prop in part:
                part[prop] = convert(part[prop])
        parts.append(part)

    used = {part["style"] for part in parts}
    return {
        "id": key, "title": page["title"], "section": section, "pages": page["pages"],
        "canvas": [convert(v) for v in data["canvas"]], "unit": unit,
        "boxOrder": ["left", "top", "width", "height"],
        "styleUnit": "pt", "note": data["note"] + " 样式中的字号、线宽、间距等长度始终为 pt。",
        "tasks": tasks, "guidance": guidance,
        "styles": {k: v for k, v in data["styles"].items() if k in used},
        "parts": parts
    }


def main():
    data = read_data()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", nargs="?", type=str.upper, choices=list(data["layouts"]))
    parser.add_argument("--list", action="store_true", help="列出版式、用途和原型页码")
    parser.add_argument("--unit", choices=list(SCALE), default="pt", help="几何单位，px 按 96 dpi 换算")
    parser.add_argument("--tasks", type=int, choices=(2, 3), default=3, help="两项或三项研究，联动目录、导航与路线")
    parser.add_argument("--section", type=int, choices=range(1, 7), help="分节章号或正文当前签")
    parser.add_argument("--lines", type=int, choices=(1, 2), default=1, help="分节标题行数")
    args = parser.parse_args()
    if args.list or not args.key:
        for k, item in data["layouts"].items():
            print(k, item["title"], "原型第" + item["pages"] + "页", sep="\t")
        return
    if args.section and args.key in "ABQ":
        parser.error("只有分节页与正文页需要指定章节。")
    if args.section and args.section > args.tasks + 3:
        parser.error("两项研究的末节为 05，请改用第五签。")
    if args.lines == 2 and args.key != "C":
        parser.error("双行标题选项仅用于 C 分节页。")
    print(json.dumps(layout(data, args.key, args.unit, args.section, args.lines, args.tasks),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
