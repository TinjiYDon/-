from __future__ import annotations

import math
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# 智学 · 多智能体学习会诊室 —— 架构草图 v0.1
# 同一套图元同时输出 SVG（可编辑）与 PNG（便于查看）。
# ---------------------------------------------------------------------------

W, H = 2060, 1610
OUT_DIR = Path(__file__).resolve().parent.parent
SVG_PATH = OUT_DIR / "智学多智能体学习会诊室_架构草图_v0.1.svg"
PNG_PATH = OUT_DIR / "智学多智能体学习会诊室_架构草图_v0.1.png"

FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
SANS = "Microsoft YaHei, Microsoft YaHei UI, Noto Sans SC, sans-serif"

# 调色板
BG = "#F7F3EA"
INK = "#172536"
MUTED = "#56677A"
LINE = "#D8D2C5"
WHITE = "#FFFDF8"

BLUE = "#2364D8"
BLUE_D = "#184A9E"
BLUE_BG = "#ECF3FF"
BLUE_BD = "#C8D9FB"

TEAL = "#0B806F"
TEAL_D = "#075E52"
TEAL_BG = "#E8F7F2"
TEAL_BD = "#A4DACD"

ORANGE = "#C7681A"
ORANGE_D = "#8A420D"
ORANGE_BG = "#FFF1E3"
ORANGE_BD = "#F1C18C"

GOLD = "#9A6410"
GOLD_BG = "#FFF6E2"
GOLD_BD = "#F0D189"

RED = "#B23B46"
RED_D = "#872A33"
RED_BG = "#FDEBEC"
RED_BD = "#F3B8BC"

VIOLET = "#654CCB"
VIOLET_D = "#493399"
VIOLET_BG = "#F1EDFF"
VIOLET_BD = "#D5C8FF"

DARK = "#172536"
DARK_CARD = "#22374C"
DARK_BD = "#3A526B"
LIGHT_TEXT = "#E7EEF5"

MARKER_COLORS = {
    "blue": BLUE,
    "teal": TEAL,
    "orange": ORANGE,
    "violet": VIOLET,
    "red": RED,
    "brown": "#996235",
}


def rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


img = Image.new("RGBA", (W, H), rgb(BG))
draw = ImageDraw.Draw(img, "RGBA")
fonts: dict[tuple[int, bool], ImageFont.FreeTypeFont] = {}
svg_items: list[str] = []


def get_font(size: float, bold: bool = False):
    key = (int(round(size)), bold)
    if key not in fonts:
        fonts[key] = ImageFont.truetype(FONT_BOLD if bold else FONT_REG, key[0])
    return fonts[key]


def text_width(s: str, size: float, bold: bool = False) -> float:
    return get_font(size, bold).getlength(s)


def text(
    x: float,
    y: float,
    s: str,
    size: float = 16,
    color: str = INK,
    bold: bool = False,
    anchor: str = "start",
):
    """y 是基线。anchor: start / middle / end。"""
    pil_anchor = {"start": "ls", "middle": "ms", "end": "rs"}[anchor]
    draw.text((x, y), s, font=get_font(size, bold), fill=rgb(color), anchor=pil_anchor)
    weight = 700 if bold else 400
    svg_items.append(
        f'<text x="{x}" y="{y}" font-family="{SANS}" font-size="{size}" '
        f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{escape(s)}</text>'
    )


def rr(
    x: float,
    y: float,
    w: float,
    h: float,
    r: float,
    fill: str,
    stroke: str | None = None,
    sw: float = 1.5,
    shadow: bool = False,
    dash: str | None = None,
):
    if shadow:
        draw.rounded_rectangle(
            [x + 1, y + 6, x + w + 1, y + h + 6],
            radius=r,
            fill=rgb("#E8E1D3"),
        )
    draw.rounded_rectangle(
        [round(x), round(y), round(x + w), round(y + h)],
        radius=round(r),
        fill=rgb(fill),
        outline=rgb(stroke) if stroke else None,
        width=max(1, round(sw)) if stroke else 1,
    )
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    stroke_attr = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    svg_items.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" ry="{r}" '
        f'fill="{fill}"{stroke_attr}{dash_attr}/>'
    )


def circle(cx: float, cy: float, r: float, fill: str, stroke: str | None = None, sw: float = 1.5):
    draw.ellipse(
        [round(cx - r), round(cy - r), round(cx + r), round(cy + r)],
        fill=rgb(fill),
        outline=rgb(stroke) if stroke else None,
        width=max(1, round(sw)) if stroke else 1,
    )
    stroke_attr = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    svg_items.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}"{stroke_attr}/>')


def arrow(x1: float, y1: float, x2: float, y2: float, color_name: str, width: float = 3.6, head: float = 14):
    color = MARKER_COLORS[color_name]
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    bx, by = x2 - ux * head, y2 - uy * head  # 箭头底边中点
    half = head * 0.46
    # Pillow: 线略短，箭头三角覆盖末端
    draw.line([(x1, y1), (x2 - ux * (head * 0.6), y2 - uy * (head * 0.6))], fill=rgb(color), width=max(1, round(width)))
    draw.polygon(
        [(x2, y2), (bx + px * half, by + py * half), (bx - px * half, by - py * half)],
        fill=rgb(color),
    )
    svg_items.append(
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}" '
        f'stroke-linecap="round" marker-end="url(#arr-{color_name})"/>'
    )


def poly_arrow(points: list[tuple[float, float]], color_name: str, width: float = 3.6, head: float = 14):
    color = MARKER_COLORS[color_name]
    pts = [(round(x), round(y)) for x, y in points]
    # 最后一段留箭头长度
    (x1, y1), (x2, y2) = pts[-2], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    line_pts = pts[:-1] + [(round(x2 - ux * head * 0.6), round(y2 - uy * head * 0.6))]
    draw.line(line_pts, fill=rgb(color), width=max(1, round(width)), joint="curve")
    bx, by = x2 - ux * head, y2 - uy * head
    half = head * 0.46
    draw.polygon([(x2, y2), (bx + px * half, by + py * half), (bx - px * half, by - py * half)], fill=rgb(color))
    path = "M " + " L ".join(f"{x} {y}" for x, y in pts)
    svg_items.append(
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}" '
        f'stroke-linejoin="round" stroke-linecap="round" marker-end="url(#arr-{color_name})"/>'
    )


def pill_text(x: float, y: float, w: float, h: float, label: str, *, fill: str, stroke: str, color: str, size: float = 15.2, bold: bool = False, align: str = "middle"):
    rr(x, y, w, h, h / 2, fill, stroke, 1.15)
    baseline = y + h / 2 + size * 0.36
    if align == "start":
        text(x + 14, baseline, label, size, color, bold, "start")
    else:
        text(x + w / 2, baseline, label, size, color, bold, "middle")


def warn_if_too_wide(label: str, width: float, limit: float):
    if width > limit:
        print(f"[OVERFLOW] {label}: {width:.1f} > {limit:.1f}")


# ---------------------------------------------------------------------------
# 背景点阵
# ---------------------------------------------------------------------------
for yy in range(2, H, 30):
    for xx in range(2, W, 30):
        draw.ellipse((xx - 1, yy - 1, xx + 1, yy + 1), fill=rgb("#D9D1C2"))
svg_items.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="url(#dots)"/>')

# ---------------------------------------------------------------------------
# 页眉
# ---------------------------------------------------------------------------
text(50, 46, "云计算系统大作业 · 新方向讨论稿｜架构草图 v0.1", 19, "#086A5C", True)
text(48, 116, "智学 · 多智能体学习会诊室", 54, INK, True)
text(50, 158, "预习、学习、复习共用一条闭环：先看学情 → 按需请老师 → 作答留证据 → 下一步随之改变", 21, "#4F6175")
rr(1512, 46, 478, 52, 26, DARK)
text(1751, 80, "讨论稿｜六个角色 · 四本账 · 一条闭环", 18.5, "#FFFFFF", True, "middle")

# ---------------------------------------------------------------------------
# 三种入口
# ---------------------------------------------------------------------------
card_w = 634
xs = [50, 703, 1356]
modes = [
    ("预习 · 先探底", "先看已经会什么、缺哪块前置知识", "短讲解 + 小检查铺路，不急着判“掌握”", BLUE_BG, BLUE_BD, BLUE_D, "#35578A"),
    ("学习 · 跟着一个知识点", "例子 → 追问 → 练习 → 纠错", "每一步留证据，再决定下一步", TEAL_BG, TEAL_BD, TEAL_D, "#2F6259"),
    ("复习 · 清点后再练", "从学情档案挑到期 / 薄弱的知识点", "出新变式 → 重答 → 调整下次复习时间", VIOLET_BG, VIOLET_BD, VIOLET_D, "#51447A"),
]
for i, (title, d1, d2, bg, bd, tc, dc) in enumerate(modes):
    x = xs[i]
    rr(x, 190, card_w, 134, 20, bg, bd, 1.4, shadow=True)
    text(x + 24, 232, title, 26, tc, True)
    text(x + 24, 270, d1, 16.7, dc)
    text(x + 24, 299, d2, 16.7, dc)

text(1020, 357, "三种入口只改变「学习教练」的下一步计划；下面的老师、题库、知识地图与学习档案共用。", 16.6, MUTED, anchor="middle")

# ---------------------------------------------------------------------------
# 学生侧 · 学习台
# ---------------------------------------------------------------------------
SX, SY, SW, SH = 50, 382, 414, 768
rr(SX, SY, SW, SH, 26, BLUE_BG, BLUE_BD, 1.6, shadow=True)
text(72, 432, "学生侧 · 学习台", 30, BLUE_D, True)
text(72, 463, "看材料、答题、查学情都在这一处", 16.5, "#35578A")

# ① 发起 / 作答
rr(70, 478, 374, 164, 16, WHITE, "#D8E2F3", 1.2)
text(88, 514, "① 发起 / 作答", 20.5, BLUE_D, True)
for i, line in enumerate(["选模式：预习 / 学习 / 复习", "看讲解、做一题、提交答案", "对题有异议，也能直接说"]):
    text(88, 550 + i * 29, line, 16.5, "#263A52")
    warn_if_too_wide(line, text_width(line, 16.5), 338)

# ② 学情清点
rr(70, 658, 374, 258, 16, WHITE, "#D8E2F3", 1.2)
text(88, 694, "② 学情清点", 20.5, BLUE_D, True)
text(88, 726, "知识点状态（学习地图上直接看颜色）", 14.6, "#5B6979")
status_pills = [
    ("已掌握", TEAL_BG, TEAL_BD, TEAL_D),
    ("巩固中", GOLD_BG, GOLD_BD, "#80520A"),
    ("薄弱", RED_BG, RED_BD, RED_D),
    ("未测", "#EEF1F5", "#C9D3DF", "#506176"),
    ("待核实", VIOLET_BG, VIOLET_BD, VIOLET_D),
]
px = 88
row_y = 740
for label, bg, bd, tc in status_pills:
    w_label = max(68, text_width(label, 14.6, True) + 24)
    if px + w_label > 320:  # 3 个一行、2 个一行，视觉更平衡
        px = 88
        row_y += 40
    pill_text(px, row_y, w_label, 32, label, fill=bg, stroke=bd, color=tc, size=14.6, bold=True)
    px += w_label + 7
text(88, 858, "错题本：待纠正 → 验证中 → 已巩固", 15.3, "#263A52")
text(88, 890, "缺口：没题？没依据？→ 让教练补", 15.3, "#263A52")
warn_if_too_wide("错题本", text_width("错题本：待纠正 → 验证中 → 已巩固", 15.3), 338)

# ③ 收到下一步
rr(70, 932, 374, 196, 16, WHITE, "#D8E2F3", 1.2)
text(88, 968, "③ 收到下一步", 20.5, BLUE_D, True)
for i, line in enumerate(["今日计划 · 题目 / 讲解", "错题纠正 + 可点开的依据", "重答后更新：掌握状态、复习时间"]):
    text(88, 1004 + i * 31, line, 16.5, "#263A52")
    warn_if_too_wide("学生侧3", text_width(line, 16.5), 338)

# ---------------------------------------------------------------------------
# 学习教练（LLM 主持）
# ---------------------------------------------------------------------------
CX, CY, CW, CH = 560, 382, 1430, 240
rr(CX, CY, CW, CH, 24, ORANGE_BG, ORANGE_BD, 1.7, shadow=True)
text(588, 433, "学习教练｜LLM 主持 · 学情盘点 · 匹配", 30, ORANGE_D, True)
subtitle = "每轮先读学生目标、个人档案和最近结果，判断现在叫谁、是否同时叫、何时收尾；不是关键词表。"
text(588, 469, subtitle, 17.6, "#5B3A21")
warn_if_too_wide("coach subtitle", text_width(subtitle, 17.6), 1374)

chips = [
    "独立答对 → 升难度 / 换知识点 / 拉长间隔",
    "概念错 → 批改定错因；资料 + 变式题可并行",
    "新证据推翻旧判断 → 撤回、重排、旧内容作废",
    "题目被质检拦下 → 暂停发放，先打回返修",
    "改考试日期 / 范围 → 只重排计划，不改掌握记录",
    "无新证据不重复调用；目标达成或预算到 → 收尾",
]
chip_w = 450
chip_gap = 12
for idx, label in enumerate(chips):
    col = idx % 3
    row = idx // 3
    x = 588 + col * (chip_w + chip_gap)
    y = 491 + row * 51
    rr(x, y, chip_w, 43, 21.5, "#FFF9F1", "#E8BD8B", 1.15)
    text(x + 16, y + 28, label, 15.1, "#7D3E12", True)
    warn_if_too_wide("chip " + str(idx), text_width(label, 15.1, True), chip_w - 28)

# ---------------------------------------------------------------------------
# 学生 ↔ 教练 的箭头
# ---------------------------------------------------------------------------
arrow(466, 470, 554, 470, "blue", 3.6)
text(512, 458, "作答 / 目标", 12.8, BLUE, True, "middle")
arrow(554, 560, 468, 560, "violet", 3.6)
text(512, 579, "计划 / 反馈", 12.8, VIOLET, True, "middle")

# ---------------------------------------------------------------------------
# 专家团
# ---------------------------------------------------------------------------
EX, EY, EW, EH = 560, 666, 1430, 484
rr(EX, EY, EW, EH, 28, "#FBFCFD", "#BCCAD7", 1.7, dash="7 7")
text(588, 704, "专家老师｜各交一种独立结果；既能被单独抽测，也能被教练同时叫", 22, INK, True)
# 教练 ↔ 专家 的箭头
arrow(850, 622, 850, 661, "orange", 4.0)
text(864, 651, "按需叫 · 可同时派活", 15.4, "#934711", True)
arrow(1550, 661, 1550, 628, "teal", 4.0)
text(1536, 651, "结果回传 · 申请复核 / 打断", 15.4, "#086A5C", True, "end")

row1_y = 720
row2_y = 936
row1_x = [584, 1050, 1516]
row1_w = 448

# 知识梳理
x, y, w, h = row1_x[0], row1_y, row1_w, 200
rr(x, y, w, h, 18, BLUE_BG, BLUE_BD, 1.25)
circle(x + 38, y + 38, 20, BLUE)
text(x + 38, y + 45.5, "梳", 20, "#FFFFFF", True, "middle")
text(x + 68, y + 46, "知识梳理", 23.5, BLUE_D, True)
for i, line in enumerate(["读：课件 / 教材 / 讲义", "交：知识点地图（定义 · 先后关系 · 出处）", "用：教练看出该学什么，出题找准知识点"]):
    text(x + 20, y + 86 + i * 30, line, 16.1, "#22364B")
    warn_if_too_wide("知识梳理" + str(i), text_width(line, 16.1), w - 34)
text(x + 20, y + 181, "多人卡在同一前置 → 提议复核地图，不擅自改事实", 15.2, "#184A9E", True)
warn_if_too_wide("知识梳理 accent", text_width("多人卡在同一前置 → 提议复核地图，不擅自改事实", 15.2, True), w - 34)

# 出题
x, y, w, h = row1_x[1], row1_y, row1_w, 200
rr(x, y, w, h, 18, GOLD_BG, GOLD_BD, 1.25)
circle(x + 38, y + 38, 20, "#C58A23")
text(x + 38, y + 45.5, "题", 20, "#FFFFFF", True, "middle")
text(x + 68, y + 46, "出题", 23.5, "#80520A", True)
for i, line in enumerate(["看：目标知识点、学情、最近错法", "交：新题 + 答案 + 评分要点 + 难度", "回执：学生答后，题目难度 / 歧义被反馈"]):
    text(x + 20, y + 86 + i * 30, line, 16.1, "#4A3B1F")
    warn_if_too_wide("出题" + str(i), text_width(line, 16.1), w - 34)
text(x + 20, y + 181, "质检不过 → 返修或作废，不发给学生", 15.2, "#80520A", True)

# 独立质检
x, y, w, h = row1_x[2], row1_y, row1_w, 200
rr(x, y, w, h, 18, TEAL_BG, TEAL_BD, 1.25)
circle(x + 38, y + 38, 20, TEAL)
text(x + 38, y + 45.5, "检", 20, "#FFFFFF", True, "middle")
text(x + 68, y + 46, "独立质检", 23.5, TEAL_D, True)
for i, line in enumerate(["做：不看参考答案，先独立做一遍", "交：可发 / 有歧义 / 答案错 / 超纲", "目的：不让有问题的题算到学生头上"]):
    text(x + 20, y + 86 + i * 30, line, 16.1, "#244A44")
    warn_if_too_wide("质检" + str(i), text_width(line, 16.1), w - 34)
text(x + 20, y + 181, "发现冲突 → 拦下题目，申请打回出题", 15.2, TEAL_D, True)

# 批改纠错
x, y, w, h = 584, row2_y, 681, 200
rr(x, y, w, h, 18, RED_BG, RED_BD, 1.25)
circle(x + 38, y + 38, 20, RED)
text(x + 38, y + 45.5, "改", 20, "#FFFFFF", True, "middle")
text(x + 68, y + 46, "批改纠错", 23.5, RED_D, True)
for i, line in enumerate(["看：学生答案 + 评分要点 + 答题过程", "交：对 / 半对 / 错 + 具体错因 + 针对性纠正", "写回：错题本（误解 · 证据 · 状态）+ 掌握证据"]):
    text(x + 20, y + 86 + i * 30, line, 16.1, "#4A2A31")
    warn_if_too_wide("批改" + str(i), text_width(line, 16.1), w - 34)
text(x + 20, y + 181, "不是只打分：一次答错不会直接永久贴标签", 15.2, RED_D, True)

# 资料检索
x, y, w, h = 1283, row2_y, 681, 200
rr(x, y, w, h, 18, VIOLET_BG, VIOLET_BD, 1.25)
circle(x + 38, y + 38, 20, VIOLET)
text(x + 38, y + 45.5, "找", 20, "#FFFFFF", True, "middle")
text(x + 68, y + 46, "资料检索", 23.5, VIOLET_D, True)
for i, line in enumerate(["找：课件页、教材段落、视频时间点", "交：可点开的原始依据；找不到就直说", "回执：无依据 → 标待核实，不编造出处"]):
    text(x + 20, y + 86 + i * 30, line, 16.1, "#3E3463")
    warn_if_too_wide("检索" + str(i), text_width(line, 16.1), w - 34)
text(x + 20, y + 181, "答错后可与「出题做变式」同时开工", 15.2, VIOLET_D, True)

# ---------------------------------------------------------------------------
# 专家 → 数据库，数据库 → 教练（右侧回流）
# ---------------------------------------------------------------------------
arrow(1040, 1150, 1040, 1186, "teal", 4.0)
text(1054, 1175, "写回：知识地图 / 题目 / 作答证据 / 资料", 15.2, "#086A5C", True)
poly_arrow([(1990, 1410), (2022, 1410), (2022, 520), (1996, 520)], "violet", 4.0)

# ---------------------------------------------------------------------------
# 共享数据库：四本账
# ---------------------------------------------------------------------------
DX, DY, DW, DH = 50, 1190, 1940, 356
rr(DX, DY, DW, DH, 26, DARK, "#0E1D2D", 1.6, shadow=True)
text(78, 1238, "共享数据库｜四本账", 28, "#FFFFFF", True)
text(78, 1272, "学生答错只改自己的学习档案和下一步，不改学科事实；所有老师与教练都读它，也把结果写回来。", 16.3, "#B9C9D9")
text(1964, 1238, "学情回流 → 教练重排 → 下一步改变", 15.0, "#C9B8FF", True, "end")

db_cards = [
    (
        "知识地图", "公共", "#8FB7FF",
        [
            "知识点 · 定义 · 先学后学关系 · 出处",
            "写：知识梳理　读：教练 / 出题 / 资料",
            "学生答错不改这里；多人卡住才提议复核",
        ],
        "公共学科地图｜一个学生错了，不改事实",
    ),
    (
        "题库", "公共", "#FFC27A",
        [
            "题干 · 答案 · 评分要点 · 知识点 · 难度",
            "写：出题起草 → 质检放行　读：教练",
            "状态：草案 / 可发 / 已作废",
        ],
        "学生争议 → 回到质检复核题目",
    ),
    (
        "学习档案 · 错题本", "个人", "#8FE0CF",
        [
            "作答历史 · 知识点状态 · 下次复习时间",
            "错题：误解 · 证据 · 待纠正/验证中/已巩固",
            "写：批改纠错 / 教练　读：教练 / 出题",
        ],
        "按匿名编号存；只存学习相关信息",
    ),
    (
        "资料库", "公共", "#D0C2FF",
        [
            "课件页 · 教材段落 · 视频时间点 · 出处",
            "写：知识梳理挂接　查：资料检索",
            "找不到依据 → 标“待核实”，不编出处",
        ],
        "资料更新 → 只重查受影响的讲解与题",
    ),
]
db_x = [78, 554, 1030, 1506]
db_y, db_w, db_h = 1298, 458, 224
for i, (title, tag, tc, lines, accent) in enumerate(db_cards):
    x = db_x[i]
    rr(x, db_y, db_w, db_h, 16, DARK_CARD, DARK_BD, 1.25)
    text(x + 18, db_y + 38, title, 21.5, tc, True)
    # 公共 / 个人 tag
    tag_fill = "#1E4250" if tag == "个人" else "#1E3A56"
    tag_text = "#8FE0CF" if tag == "个人" else "#9EC3FF"
    pill_text(x + db_w - 80, db_y + 15, 62, 27, tag, fill=tag_fill, stroke=tag_fill, color=tag_text, size=13.2, bold=True)
    for j, line in enumerate(lines):
        text(x + 18, db_y + 82 + j * 31, line, 15.6, LIGHT_TEXT)
        warn_if_too_wide(f"db {i} line{j}", text_width(line, 15.6), db_w - 34)
    text(x + 18, db_y + 192, accent, 14.8, "#FFD37D", True)
    warn_if_too_wide(f"db {i} accent", text_width(accent, 14.8, True), db_w - 34)

# ---------------------------------------------------------------------------
# 页脚
# ---------------------------------------------------------------------------
text(50, 1580, "讨论稿 v0.1｜只画角色、数据与信息流，尚未实现；技术框架与模型未定。", 13.8, "#6A7887")
text(1990, 1580, "个人档案用合成学生数据演示，不存无关隐私", 13.8, "#6A7887", anchor="end")

# ---------------------------------------------------------------------------
# 写 SVG / PNG
# ---------------------------------------------------------------------------
defs = [
    '<pattern id="dots" width="30" height="30" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.05" fill="#D9D1C2"/></pattern>'
]
for name, color in MARKER_COLORS.items():
    defs.append(
        f'<marker id="arr-{name}" viewBox="0 0 14 14" refX="12" refY="7" markerWidth="14" markerHeight="14" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,0 L14,7 L0,14 Z" fill="{color}"/></marker>'
    )

svg = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
    '<defs>' + "".join(defs) + '</defs>',
    f'<rect x="0" y="0" width="{W}" height="{H}" fill="{BG}"/>',
    *svg_items,
    '</svg>',
]
SVG_PATH.write_text("\n".join(svg), encoding="utf-8")
img.convert("RGB").save(PNG_PATH, "PNG", optimize=True)
print(f"wrote {SVG_PATH}")
print(f"wrote {PNG_PATH}")
print(f"canvas: {W} x {H}")
