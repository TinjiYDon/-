from __future__ import annotations

import math
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# 智学 · 多智能体学习会诊室 —— 数据结构关系图 v0.1
# 与架构草图同一套配色；本文件只生成数据关系图。
# ---------------------------------------------------------------------------

W, H = 2060, 1670
OUT_DIR = Path(__file__).resolve().parent.parent
SVG_PATH = OUT_DIR / "智学多智能体学习会诊室_数据结构关系图_v0.1.svg"
PNG_PATH = OUT_DIR / "智学多智能体学习会诊室_数据结构关系图_v0.1.png"

FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
SANS = "Microsoft YaHei, Microsoft YaHei UI, Noto Sans SC, sans-serif"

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

GOLD = "#C58A23"
GOLD_D = "#80520A"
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

MARKER_COLORS = {
    "blue": BLUE,
    "teal": TEAL,
    "orange": ORANGE,
    "violet": VIOLET,
    "red": RED,
    "gold": GOLD,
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


def text(x, y, s, size=16, color=INK, bold=False, anchor="start"):
    pil_anchor = {"start": "ls", "middle": "ms", "end": "rs"}[anchor]
    draw.text((x, y), s, font=get_font(size, bold), fill=rgb(color), anchor=pil_anchor)
    svg_items.append(
        f'<text x="{x}" y="{y}" font-family="{SANS}" font-size="{size}" '
        f'font-weight="{700 if bold else 400}" fill="{color}" text-anchor="{anchor}">{escape(s)}</text>'
    )


def rr(x, y, w, h, r, fill, stroke=None, sw=1.5, shadow=False, dash: str | None = None):
    if shadow:
        draw.rounded_rectangle([x + 1, y + 6, x + w + 1, y + h + 6], radius=r, fill=rgb("#E8E1D3"))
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
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" ry="{r}" fill="{fill}"{stroke_attr}{dash_attr}/>'
    )


def circle(cx, cy, r, fill, stroke=None, sw=1.5):
    draw.ellipse(
        [round(cx - r), round(cy - r), round(cx + r), round(cy + r)],
        fill=rgb(fill),
        outline=rgb(stroke) if stroke else None,
        width=max(1, round(sw)) if stroke else 1,
    )
    stroke_attr = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    svg_items.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}"{stroke_attr}/>')


def arrow(x1, y1, x2, y2, color_name, width=3.4, head=12):
    color = MARKER_COLORS[color_name]
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    bx, by = x2 - ux * head, y2 - uy * head
    half = head * 0.46
    draw.line(
        [(x1, y1), (x2 - ux * head * 0.6, y2 - uy * head * 0.6)],
        fill=rgb(color),
        width=max(1, round(width)),
    )
    draw.polygon([(x2, y2), (bx + px * half, by + py * half), (bx - px * half, by - py * half)], fill=rgb(color))
    svg_items.append(
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}" '
        f'stroke-linecap="round" marker-end="url(#arr-{color_name})"/>'
    )


def warn(name, s, size, bold, limit):
    w = text_width(s, size, bold)
    if w > limit:
        print(f"[OVERFLOW] {name}: {w:.1f} > {limit:.1f} :: {s}")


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
text(50, 44, "云计算系统大作业 · 学习会诊室｜数据结构草图 v0.1", 19, "#086A5C", True)
text(48, 113, "学情与知识分开存：一套编号串起所有记录", 52, INK, True)
text(50, 156, "公共课程库共享只读 · 每个学生一个独立目录 · 智能体交回执，程序按固定规则写库和算状态", 20.5, "#4F6175")
rr(1512, 46, 478, 52, 26, DARK)
text(1751, 80, "讨论稿｜本地文件 · 不上云", 18.5, "#FFFFFF", True, "middle")

# ---------------------------------------------------------------------------
# 统一回执字段
# ---------------------------------------------------------------------------
rr(50, 186, 1960, 96, 20, WHITE, LINE, 1.3)
text(78, 222, "所有智能体 ↔ 数据库：统一回执字段", 20, INK, True)
fields_line = "record_id · kind · student_id? · kp_ids[] · author · content · refs[] · status · created_at · version / session_id"
text(78, 253, fields_line, 15.2, "#2B4B66")
warn("common fields", fields_line, 15.2, False, 1880)

# ---------------------------------------------------------------------------
# 公共课程空间
# ---------------------------------------------------------------------------
rr(50, 300, 1960, 404, 26, "#F4F8FF", "#C8D9FB", 1.5, shadow=True)
text(78, 346, "公共课程空间｜data/shared/（共享 · 只读）", 26, BLUE_D, True)
pub_sub = "question / material 的 kp_ids[] 都指向 knowledge_point.kp_id"
text(1982, 346, pub_sub, 15.6, "#35578A", anchor="end")

PUB_Y, PUB_H, PUB_W = 378, 286, 590
PUB_X = [82, 735, 1388]
ACC_PUB = PUB_Y + PUB_H - 36


def entity_title(x, y, icon, title, accent, title_color, border_color, bg, title_size=24):
    circle(x + 36, y + 37, 19, accent)
    text(x + 36, y + 44, icon, 19.5, "#FFFFFF", True, "middle")
    text(x + 64, y + 45, title, title_size, title_color, True)


def body_lines(x, y, lines, color="#263A52", size=15.7, start=86, step=29.5):
    for i, line in enumerate(lines):
        text(x + 20, y + start + i * step, line, size, color)
        warn("body", line, size, False, 550)


# 题库
x, y, w, h = PUB_X[0], PUB_Y, PUB_W, PUB_H
rr(x, y, w, h, 18, GOLD_BG, GOLD_BD, 1.25)
entity_title(x, y, "题", "question｜题库", GOLD, GOLD_D, GOLD_BD, GOLD_BG)
body_lines(
    x, y,
    [
        "question_id · kp_ids[] · difficulty",
        "stem 题干 · answer 答案 · rubric 评分要点",
        "qa_status：draft / approved / rejected",
        "version · created_by · qa_note",
    ],
    color="#4A3B1F",
)
text(x + 20, ACC_PUB, "只有 approved 才能发给学生；有争议 → 回质检", 15.2, GOLD_D, True)
warn("question accent", "只有 approved 才能发给学生；有争议 → 回质检", 15.2, True, 550)

# 知识地图
x, y, w, h = PUB_X[1], PUB_Y, PUB_W, PUB_H
rr(x, y, w, h, 18, BLUE_BG, BLUE_BD, 1.25)
entity_title(x, y, "知", "knowledge_point｜知识地图", BLUE, BLUE_D, BLUE_BD, BLUE_BG)
body_lines(
    x, y,
    [
        "kp_id · name · definition",
        "prereq_kp_ids[]：先学 → 后学（自关联）",
        "source_refs[]：课件页 / 段落 / 视频点",
        "version · status：draft / verified",
    ],
    color="#22364B",
)
text(x + 20, ACC_PUB, "个人答错不改这里；多人卡住 → 提议复核", 15.2, BLUE_D, True)
warn("kp accent", "个人答错不改这里；多人卡住 → 提议复核", 15.2, True, 550)

# 资料库
x, y, w, h = PUB_X[2], PUB_Y, PUB_W, PUB_H
rr(x, y, w, h, 18, VIOLET_BG, VIOLET_BD, 1.25)
entity_title(x, y, "料", "material｜资料库", VIOLET, VIOLET_D, VIOLET_BD, VIOLET_BG)
body_lines(
    x, y,
    [
        "material_id · kp_ids[] · locator",
        "locator：课件页 / 段落 / 视频时间点",
        "quote：原文摘录（可点开的出处）",
        "verified · version · attached_by",
    ],
    color="#3E3463",
)
text(x + 20, ACC_PUB, "找不到依据 → 标「缺依据」；更新 → 题标需复核", 15.2, VIOLET_D, True)
warn("material accent", "找不到依据 → 标「缺依据」；更新 → 题标需复核", 15.2, True, 550)

# 公共卡片之间的 kp_ids 关联箭头
arrow(672, 466, 733, 466, "gold", 3.0, 11)
text(703, 455, "kp_ids[]", 12.2, GOLD_D, True, "middle")
arrow(1388, 466, 1327, 466, "violet", 3.0, 11)
text(1357, 455, "kp_ids[]", 12.2, VIOLET_D, True, "middle")

# ---------------------------------------------------------------------------
# 个人学习空间
# ---------------------------------------------------------------------------
rr(50, 720, 1960, 636, 26, "#F2FBF8", TEAL_BD, 1.5, shadow=True)
text(78, 768, "个人学习空间｜每个学生一个目录", 26, TEAL_D, True)
text(1982, 768, "data/students/<student_id>/ · 互不可见，只能访问本人", 15.6, "#2F6259", anchor="end")

P_TOP1, P_H1 = 806, 260
P_TOP2, P_H2 = 1090, 238
P_X = [82, 735, 1388]
P_W = 590
ACC1 = P_TOP1 + P_H1 - 35
ACC2 = P_TOP2 + P_H2 - 35

# attempt
x, y, w, h = P_X[0], P_TOP1, P_W, P_H1
rr(x, y, w, h, 18, ORANGE_BG, ORANGE_BD, 1.25)
entity_title(x, y, "答", "attempt｜作答记录", ORANGE, ORANGE_D, ORANGE_BD, ORANGE_BG)
body_lines(
    x, y,
    [
        "attempt_id · student_id · question_id",
        "kp_ids[] · mode · answer",
        "hint_used · result（对 / 半对 / 错）· created_at",
        "error_type · 错因说明",
    ],
    color="#4A3220",
)
text(x + 20, ACC1, "只追加；判分被推翻 → 另写更正，不删原记录", 15.0, ORANGE_D, True)
warn("attempt accent", "只追加；判分被推翻 → 另写更正，不删原记录", 15.0, True, 550)

# learner_kp_state
x, y, w, h = P_X[1], P_TOP1, P_W, P_H1
rr(x, y, w, h, 18, TEAL_BG, TEAL_BD, 1.35)
entity_title(x, y, "态", "learner_kp_state｜学情表（中心）", TEAL, TEAL_D, TEAL_BD, TEAL_BG)
body_lines(
    x, y,
    [
        "student_id + kp_id（联合主键，一人一点一行）",
        "status：未测 / 薄弱 / 巩固中 / 已掌握 / 待核实",
        "evidence_attempt_ids[] · open_misconception_ids[]",
        "next_review_at · review_round · updated_at",
    ],
    color="#244A44",
)
text(x + 20, ACC1, "固定规则从作答证据算出；不是模型随口改", 15.2, TEAL_D, True)
warn("state accent", "固定规则从作答证据算出；不是模型随口改", 15.2, True, 550)

# misconception
x, y, w, h = P_X[2], P_TOP1, P_W, P_H1
rr(x, y, w, h, 18, RED_BG, RED_BD, 1.25)
entity_title(x, y, "错", "misconception｜错题本", RED, RED_D, RED_BD, RED_BG)
body_lines(
    x, y,
    [
        "misconception_id · student_id · kp_id",
        "statement：具体错法（学生原话或答案）",
        "status：待纠正 / 已讲解 / 验证中 / 已巩固",
        "evidence_attempt_ids[] · corrected_by_material_id",
    ],
    color="#4A2A31",
)
text(x + 20, ACC1, "重做验证通过才「已巩固」；看讲解不算", 15.2, RED_D, True)
warn("misconception accent", "重做验证通过才「已巩固」；看讲解不算", 15.2, True, 550)

# 跨层关系箭头
arrow(620, 664, 620, 802, "gold", 3.4, 13)
text(634, 742, "question_id → attempt", 14.5, GOLD_D, True)
arrow(1150, 664, 1150, 802, "blue", 3.4, 13)
text(1164, 742, "kp_id：一人一点一行", 14.5, BLUE_D, True)
# 同一层：作答证据、未纠正误解进入学情表
arrow(672, 921, 733, 921, "teal", 3.0, 11)
text(703, 910, "证据", 12.8, TEAL_D, True, "middle")
arrow(1388, 921, 1327, 921, "red", 3.0, 11)
text(1357, 910, "误解", 12.8, RED_D, True, "middle")

# student_profile
x, y, w, h = P_X[0], P_TOP2, P_W, P_H2
rr(x, y, w, h, 18, "#F8FBFF", BLUE_BD, 1.25)
entity_title(x, y, "人", "student_profile｜学生档案", "#5C8FE0", BLUE_D, BLUE_BD, "#F8FBFF")
body_lines(
    x, y,
    [
        "student_id（匿名）· 目标 · 考试日期",
        "可用时间 · 偏好 · 最近活动",
        "只存学习相关信息；演示用合成数据",
    ],
    color="#22364B", start=84, step=31,
)
text(x + 20, ACC2, "一个 student_id 对应一个隔离子目录", 15.0, BLUE_D, True)

# review_plan
x, y, w, h = P_X[1], P_TOP2, P_W, P_H2
rr(x, y, w, h, 18, VIOLET_BG, VIOLET_BD, 1.25)
entity_title(x, y, "计", "review_plan｜复习计划", VIOLET, VIOLET_D, VIOLET_BD, VIOLET_BG)
body_lines(
    x, y,
    [
        "plan_id · student_id · date · mode",
        "target_kp_ids[] · question_ids[]",
        "reason：为什么选它（引用学情证据）",
        "status：待做 / 进行中 / 已完成",
    ],
    color="#3E3463", start=86, step=29.5,
)
text(x + 20, ACC2, "教练写；改日期/范围只重排这里，旧掌握不变", 15.0, VIOLET_D, True)

# session_log
x, y, w, h = P_X[2], P_TOP2, P_W, P_H2
rr(x, y, w, h, 18, "#F6F2EA", LINE, 1.25)
entity_title(x, y, "录", "session_log｜运行记录", "#8A6E4B", "#5F4B2D", LINE, "#F6F2EA")
body_lines(
    x, y,
    [
        "session_id · student_id · mode · 起止时间",
        "messages[] · decisions[] · 工具回执",
        "每个角色的输入输出 token · 为什么叫它",
    ],
    color="#4B4032", start=84, step=31,
)
text(x + 20, ACC2, "群聊回放 / 证据追溯 / 固定轮询对照都读它", 15.0, "#5F4B2D", True)

# 计划 ←→ 学情：教练先读学情，再写/改计划
arrow(1020, 1090, 1020, 1068, "violet", 3.0, 11)
text(1034, 1085, "读学情 → 再定计划", 12.6, VIOLET_D, True)

# ---------------------------------------------------------------------------
# 谁能写哪本账
# ---------------------------------------------------------------------------
rr(50, 1390, 1960, 190, 22, WHITE, LINE, 1.3, shadow=True)
text(78, 1428, "谁可以写哪本账？（程序把门，不靠模型自觉）", 21, INK, True)
text(1982, 1428, "角色只能读 / 写自己的范围；写库统一走回执", 15.0, MUTED, anchor="end")
perm_col1 = [
    "学习教练：读学情、错题、已放行题库 → 写本人 review_plan；不改题、不改公共地图",
    "出题：只为公共题库写 question 草案；只接收教练给的学情摘要，不读个人目录",
    "批改纠错：写本人 attempt、misconception；读题目与评分要点；不改题和公共地图",
]
perm_col2 = [
    "知识梳理：写公共 knowledge_point（提新版本）与 material 挂接；不碰个人档案",
    "独立质检：把 question.qa_status 改为 approved / rejected / 需复核；不改题干，退回出题",
    "资料检索：只读 material / knowledge_point；找不到就标「缺依据」，不编造",
]
for i, line in enumerate(perm_col1):
    text(78, 1467 + i * 31, line, 15.0, "#2B3E52")
    warn("perm col1", line, 15.0, False, 900)
for i, line in enumerate(perm_col2):
    text(1040, 1467 + i * 31, line, 15.0, "#2B3E52")
    warn("perm col2", line, 15.0, False, 925)

# ---------------------------------------------------------------------------
# 页脚
# ---------------------------------------------------------------------------
foot1 = "同名字段关联：attempt.question_id → question.question_id；attempt.kp_ids[] → knowledge_point.kp_id；misconception.corrected_by_material_id → material.material_id"
text(50, 1618, foot1, 13.4, "#4F6175")
warn("foot1", foot1, 13.4, False, 1960)
foot2 = "讨论稿 v0.1｜字段为最小建议集，存储可用本地 SQLite / JSON，尚未实现；记录只追加，状态可重算，个人目录互不可见。"
text(50, 1644, foot2, 13.4, "#6A7887")
warn("foot2", foot2, 13.4, False, 1960)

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
