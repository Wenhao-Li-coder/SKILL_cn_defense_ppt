#!/usr/bin/env python3
"""只读核对本技能风格的 PPTX 结构。返回码 0 表示未见异常，1 表示需复核，2 表示文件无法读取。"""
import argparse
from collections import Counter
import posixpath
import re
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def relationships(z, name):
    path, base = posixpath.split(name)
    rels = posixpath.join(path, "_rels", base + ".rels")
    if rels not in z.namelist():
        return {}
    return {r.get("Id"): (r.get("Type", "").split("/")[-1],
                          posixpath.normpath(posixpath.join(path, r.get("Target"))).lstrip("/"))
            for r in ET.fromstring(z.read(rels)) if r.get("TargetMode") != "External"}


def shapes(tree, transform=(0, 0, 1, 1)):
    if tree is None:
        return
    tx, ty, sx, sy = transform
    for e in tree:
        if e.tag not in (P + "sp", P + "grpSp"):
            continue
        prop = e.find(P + ("grpSpPr" if e.tag == P + "grpSp" else "spPr"))
        tr = None if prop is None else prop.find(A + "xfrm")
        if tr is None:
            continue
        off, ext = tr.find(A + "off"), tr.find(A + "ext")
        if off is None or ext is None:
            continue
        x, y = tx + sx * int(off.get("x")), ty + sy * int(off.get("y"))
        w, h = sx * int(ext.get("cx")), sy * int(ext.get("cy"))
        if e.tag == P + "grpSp":
            origin, span = tr.find(A + "chOff"), tr.find(A + "chExt")
            if origin is None or span is None:
                continue
            rx, ry = w / max(int(span.get("cx")), 1), h / max(int(span.get("cy")), 1)
            yield from shapes(e, (x - int(origin.get("x")) * rx,
                                  y - int(origin.get("y")) * ry, rx, ry))
            continue
        if e.find(P + "nvSpPr/" + P + "nvPr/" + P + "ph") is not None:
            continue
        raw = "".join(node.text or "" for node in e.iter(A + "t"))
        label = re.sub(r"\s+", "", unicodedata.normalize("NFKC", raw)).upper()
        if not label:
            continue
        f = prop.find(A + "solidFill/" + A + "srgbClr")
        fill = f.get("val", "").upper() if f is not None else ""
        bold = any(r.get("b") in ("true", "1") for r in e.iter(A + "rPr"))
        yield (x + w / 2, y + h / 2, w, h, label, fill, bold)


def inspect(z):
    main = "ppt/presentation.xml"
    pres = ET.fromstring(z.read(main))
    size = pres.find(P + "sldSz")
    width, height = int(size.get("cx")), int(size.get("cy"))
    rel = relationships(z, main)
    pages = []
    for entry in pres.find(P + "sldIdLst"):
        name = rel[entry.get(R + "id")][1]
        tabs, section, toc = {}, None, []
        for kind in ("slideLayout", "slideMaster", None):
            xml = ET.fromstring(z.read(name))
            for cx, cy, w, h, label, fill, bold in shapes(xml.find(P + "cSld/" + P + "spTree")):
                u, v = cx / width, cy / height
                if .42 < u < .58 and .34 < v < .56 and h > .10 * height and re.fullmatch(r"\d{2}", label):
                    section = int(label)
                if re.fullmatch(r"PART\d{1,2}", label):
                    toc.append((v, int(label[4:])))
                if (.09 < u < .99 and .01 <= v <= .109 and .045 <= w / width <= .26
                        and h <= .124 * height and len(label) <= 16):
                    tabs.setdefault((round(u, 2), label), (u, label, fill, bold))
            if kind is None or xml.get("showMasterSp") in ("false", "0"):
                break
            name = next((p for k, p in relationships(z, name).values() if k == kind), None)
            if not name:
                break
        pages.append((section, sorted(tabs.values()), [n for _, n in sorted(toc)]))
    return width, height, pages


def check(filename, sections=None):
    with ZipFile(filename) as z:
        width, height, pages = inspect(z)
    warnings = []
    if abs(width / height - 16 / 9) > .002:
        warnings.append("宽高比与 16∶9 不符。")
    elif (width, height) != (12192000, 6858000):
        warnings.append("比例正确，但物理尺寸不同，请同步换算字号和坐标。")
    dividers = [(i, n) for i, (n, _, _) in enumerate(pages, 1) if n is not None]
    agenda = max((v for _, _, v in pages), key=len, default=[])
    navs = {i: tabs for i, (_, tabs, _) in enumerate(pages, 1) if len(tabs) >= 3}
    typical = Counter(len(row) for row in navs.values()).most_common(1)
    expected = sections or (len(agenda) if len(agenda) >= 3 else 0) or (typical[0][0] if typical else len(dividers))
    print(f"共 {len(pages)} 页，识别出 {len(dividers)} 张分节页、{len(navs)} 张导航页。")
    if len(agenda) >= 3 and agenda != list(range(1, expected + 1)):
        warnings.append("目录 Part 编号不连续或与章节数量不同。")
    if dividers:
        for pos, (page, number) in enumerate(dividers, 1):
            if number != pos:
                warnings.append(f"第 {page} 页章号为 {number:02d}，按分节顺序应为 {pos:02d}。")
        if expected != len(dividers):
            warnings.append(f"识别到 {len(dividers)} 张分节页，预期 {expected} 节。若有意压缩过渡页，可忽略此项。")
    if not navs:
        warnings.append("未能识别导航，请核对顶栏是否为可编辑文本。")
    else:
        signatures = Counter(tuple(t[1] for t in row) for row in navs.values() if len(row) == expected)
        signature = signatures.most_common(1)[0][0] if signatures else None
        last_slot = 0
        for i in range(min(navs), max(navs) + 1):
            if pages[i-1][0] is not None:
                continue
            row = navs.get(i, [])
            if len(row) != expected:
                warnings.append(f"第 {i} 页识别到 {len(row)} 个导航项，预期 {expected} 个。")
                continue
            if signature and tuple(t[1] for t in row) != signature:
                warnings.append(f"第 {i} 页导航名称或次序与多数正文页不同。")
            colored = [j for j, t in enumerate(row, 1) if t[2] in {"094FB4", "0C49B7"}]
            active = colored or [j for j, t in enumerate(row, 1) if t[3]]
            if len(active) != 1:
                warnings.append(f"第 {i} 页无法确认唯一的当前章节，请查看实际高亮。")
            elif len(dividers) == expected and active[0] != sum(p < i for p, _ in dividers):
                warnings.append(f"第 {i} 页当前签位置与分节顺序不一致。")
            elif not dividers and active[0] < last_slot:
                warnings.append(f"第 {i} 页当前签回到更早的章节，若为回顾页可忽略。")
            if len(active) == 1:
                last_slot = active[0]
    if navs and not dividers:
        print("未识别到独立分节页。已检查高亮是否回退，请另按提纲核对各节起始页。")
    for warning in warnings:
        print("· " + warning)
    if not warnings:
        print("可识别的导航与章号未见异常。")
    print("仅识别常见的可编辑形状。图片化文字、占位符、主题继承和实际溢出需另查渲染。")
    return int(bool(warnings))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="本地 PPTX 路径")
    parser.add_argument("--sections", type=int, choices=range(3, 10), help="指定预期章节数，默认从目录或导航推断")
    args = parser.parse_args()
    try:
        raise SystemExit(check(args.file, args.sections))
    except (OSError, BadZipFile, KeyError, ValueError, ET.ParseError, TypeError, AttributeError) as error:
        parser.error(f"无法读取 PPTX 结构。{error}")
