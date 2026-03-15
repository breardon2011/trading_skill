"""Generate PowerPoint presentation for Self-Evolving Trading Agent."""
import json
import os
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

# Colors
DARK_BG = RGBColor(0x0a, 0x0f, 0x1e)
DARK_CARD = RGBColor(0x12, 0x1a, 0x2e)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_GRAY = RGBColor(0xB0, 0xB8, 0xC8)
GREEN = RGBColor(0x00, 0xD4, 0xAA)
RED = RGBColor(0xFF, 0x47, 0x57)
BLUE = RGBColor(0x4A, 0x90, 0xD9)
CYAN = RGBColor(0x00, 0xBC, 0xD4)
YELLOW = RGBColor(0xFF, 0xD9, 0x3D)
ORANGE = RGBColor(0xFF, 0x9F, 0x43)

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

prs = Presentation()
prs.slide_width = SLIDE_W
prs.slide_height = SLIDE_H

def set_slide_bg(slide, color=DARK_BG):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color

def add_text(slide, left, top, width, height, text, font_size=18, color=WHITE, bold=False, alignment=PP_ALIGN.LEFT, font_name="Calibri"):
    txBox = slide.shapes.add_textbox(left, top, width, height)
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(font_size)
    p.font.color.rgb = color
    p.font.bold = bold
    p.font.name = font_name
    p.alignment = alignment
    return tf

def add_para(tf, text, font_size=18, color=WHITE, bold=False, alignment=PP_ALIGN.LEFT, space_before=Pt(6)):
    p = tf.add_paragraph()
    p.text = text
    p.font.size = Pt(font_size)
    p.font.color.rgb = color
    p.font.bold = bold
    p.font.name = "Calibri"
    p.alignment = alignment
    p.space_before = space_before
    return p

def add_shape_box(slide, left, top, width, height, fill_color=DARK_CARD):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_color
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape

# ─── SLIDE 1: TITLE ───
slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
set_slide_bg(slide)

add_text(slide, Inches(1), Inches(0.8), Inches(11), Inches(0.6),
         "TRACK 3: SELF-IMPROVING SKILLS", font_size=16, color=CYAN, bold=True)

add_text(slide, Inches(1), Inches(1.5), Inches(11), Inches(1.5),
         "Self-Evolving Trading Agent", font_size=48, color=WHITE, bold=True)

tf = add_text(slide, Inches(1), Inches(3.2), Inches(10), Inches(1),
         "An autonomous agent that discovers, backtests, and evolves", font_size=22, color=LIGHT_GRAY)
add_para(tf, "profitable trading strategies through iterative hypothesis testing.", font_size=22, color=LIGHT_GRAY)

add_text(slide, Inches(1), Inches(4.8), Inches(5), Inches(0.5),
         "Inspired by Karpathy's autoresearch", font_size=16, color=BLUE)

# Stats row
stats = [("9", "Experiments"), ("22%", "Pass Rate"), ("1.038", "Best OOS Sharpe")]
for i, (val, label) in enumerate(stats):
    x = Inches(1.5 + i * 3.5)
    add_shape_box(slide, x, Inches(5.6), Inches(2.4), Inches(1.2))
    add_text(slide, x, Inches(5.7), Inches(2.4), Inches(0.7),
             val, font_size=32, color=GREEN, bold=True, alignment=PP_ALIGN.CENTER)
    add_text(slide, x, Inches(6.3), Inches(2.4), Inches(0.4),
             label, font_size=14, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)


# ─── SLIDE 2: THE PROBLEM ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(1), Inches(0.5), Inches(11), Inches(0.8),
         "The Problem", font_size=40, color=WHITE, bold=True)

problems = [
    ("Most AI agents generate strategies but never learn from failures", RED),
    ("Manual quant research is slow: hypothesis → code → backtest → analyze → repeat", LIGHT_GRAY),
    ("Prediction markets (Kalshi) have real edges, but finding them is labor-intensive", LIGHT_GRAY),
]
for i, (text, color) in enumerate(problems):
    add_shape_box(slide, Inches(1), Inches(1.8 + i * 1.4), Inches(11), Inches(1.1))
    add_text(slide, Inches(1.4), Inches(1.95 + i * 1.4), Inches(10.2), Inches(0.8),
             text, font_size=22, color=color)

add_text(slide, Inches(1), Inches(6.0), Inches(11), Inches(0.8),
         "What if the agent could do the full research loop — and learn from each failure?",
         font_size=24, color=GREEN, bold=True)


# ─── SLIDE 3: HOW IT WORKS + ARCHITECTURE (combined) ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(0.5), Inches(0.2), Inches(12), Inches(0.7),
         "How It Works: The Self-Improvement Loop", font_size=34, color=WHITE, bold=True)

# Left side: 8-step loop (compact 2x4 grid)
steps = [
    ("1", "Decide Phase", "explore / exploit / pivot", BLUE),
    ("2", "Generate Hypotheses", "Claude generates ranked ideas", BLUE),
    ("3", "Rewrite Strategy", "Agent writes strategy.py", CYAN),
    ("4", "Walk-Forward Backtest", "70/30 IS/OOS split", CYAN),
    ("5", "Pitfall Detection", "8 checks: overfit, bias, etc.", YELLOW),
    ("6", "PM Reflection", "Quant diagnosis + next steps", ORANGE),
    ("7", "Git Ratchet", "Commit if improved, revert if not", GREEN),
    ("8", "Feed Back", "Reflections → next iteration", GREEN),
]

for i, (num, title, desc, color) in enumerate(steps):
    row = i // 4
    col = i % 4
    x = Inches(0.3 + col * 1.85)
    y = Inches(1.1 + row * 1.65)

    add_shape_box(slide, x, y, Inches(1.75), Inches(1.4))

    # Number circle
    circle = slide.shapes.add_shape(MSO_SHAPE.OVAL, x + Inches(0.08), y + Inches(0.08), Inches(0.35), Inches(0.35))
    circle.fill.solid()
    circle.fill.fore_color.rgb = color
    circle.line.fill.background()
    ctf = circle.text_frame
    ctf.paragraphs[0].text = num
    ctf.paragraphs[0].font.size = Pt(14)
    ctf.paragraphs[0].font.bold = True
    ctf.paragraphs[0].font.color.rgb = DARK_BG
    ctf.paragraphs[0].alignment = PP_ALIGN.CENTER
    ctf.vertical_anchor = MSO_ANCHOR.MIDDLE

    add_text(slide, x + Inches(0.08), y + Inches(0.48), Inches(1.55), Inches(0.35),
             title, font_size=13, color=WHITE, bold=True)
    add_text(slide, x + Inches(0.08), y + Inches(0.85), Inches(1.55), Inches(0.5),
             desc, font_size=11, color=LIGHT_GRAY)

# Divider label
add_text(slide, Inches(0.3), Inches(4.5), Inches(7), Inches(0.4),
         "Each step maps to a module:", font_size=14, color=LIGHT_GRAY)

# Bottom: Key architecture modules (horizontal strip)
modules_compact = [
    ("idea_engine.py", "Claude Brain", CYAN),
    ("backtester.py", "Walk-Forward", GREEN),
    ("pitfall_detector.py", "Quality Gate", ORANGE),
    ("strategy.py", "Mutable Target", YELLOW),
    ("research_journal.py", "Audit Trail", LIGHT_GRAY),
    ("program.md", "Human Steering", RGBColor(0xBB, 0x86, 0xFC)),
]

for i, (fname, title, color) in enumerate(modules_compact):
    col = i % 3
    row = i // 3
    x = Inches(0.3 + col * 2.5)
    y = Inches(5.0 + row * 1.15)
    add_shape_box(slide, x, y, Inches(2.35), Inches(0.95))
    add_text(slide, x + Inches(0.1), y + Inches(0.05), Inches(2.15), Inches(0.35),
             fname, font_size=11, color=color, bold=True, font_name="Courier New")
    add_text(slide, x + Inches(0.1), y + Inches(0.45), Inches(2.15), Inches(0.4),
             title, font_size=14, color=WHITE, bold=True)

# Right side: architecture diagram placeholder
add_shape_box(slide, Inches(7.8), Inches(1.1), Inches(5.2), Inches(6.0))
add_text(slide, Inches(8.0), Inches(1.2), Inches(4.8), Inches(0.4),
         "Architecture Overview", font_size=18, color=CYAN, bold=True)

arch_lines = [
    "Claude (idea_engine.py)",
    "   ↓ hypothesis + strategy code",
    "strategy.py  ← rewritten each iter",
    "   ↓",
    "backtester.py (walk-forward 70/30)",
    "   ↓ results",
    "pitfall_detector.py (8 checks)",
    "   ↓ pass/fail",
    "research_journal.py (log + commit)",
    "   ↓ reflections",
    "Claude PM reflection → next iter",
]
tf = add_text(slide, Inches(8.0), Inches(1.8), Inches(4.8), Inches(5.0),
              arch_lines[0], font_size=13, color=CYAN, bold=False, font_name="Courier New")
for line in arch_lines[1:]:
    c = GREEN if "↓" in line else (YELLOW if "strategy" in line.lower() else (ORANGE if "pitfall" in line else LIGHT_GRAY))
    add_para(tf, line, font_size=13, color=c, space_before=Pt(6))


# ─── SLIDE 4: SELF-CORRECTION DEMO ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(1), Inches(0.3), Inches(11), Inches(0.8),
         "Self-Correction in Action", font_size=36, color=WHITE, bold=True)

add_text(slide, Inches(1), Inches(1.0), Inches(11), Inches(0.5),
         "Real output from a live run on Austin climate markets:", font_size=18, color=LIGHT_GRAY)

# Failure card
add_shape_box(slide, Inches(0.5), Inches(1.7), Inches(5.8), Inches(4.8), RGBColor(0x2a, 0x10, 0x10))
add_text(slide, Inches(0.8), Inches(1.8), Inches(5.2), Inches(0.5),
         "Iteration 8 — FAILURE", font_size=24, color=RED, bold=True)

fail_items = [
    ("Hypothesis:", "Spring Shoulder Season Regime Detection"),
    ("Result:", "2 trades, Sharpe -47.6"),
    ("Pitfall:", "small_sample (critical)"),
]
for i, (label, val) in enumerate(fail_items):
    y = Inches(2.5 + i * 0.65)
    add_text(slide, Inches(0.8), y, Inches(1.8), Inches(0.5),
             label, font_size=15, color=LIGHT_GRAY, bold=True)
    add_text(slide, Inches(2.6), y, Inches(3.4), Inches(0.5),
             val, font_size=15, color=WHITE)

# Reflection quote
add_shape_box(slide, Inches(0.8), Inches(4.6), Inches(5.2), Inches(1.6), RGBColor(0x1a, 0x1a, 0x30))
add_text(slide, Inches(1.0), Inches(4.7), Inches(2.5), Inches(0.3),
         "Agent Reflection:", font_size=12, color=YELLOW, bold=True)
add_text(slide, Inches(1.0), Inches(5.05), Inches(4.8), Inches(1.0),
         '"Abandon seasonal regime detection entirely. Instead, implement a simple forecast error mean reversion strategy."',
         font_size=14, color=YELLOW)

# Arrow
add_text(slide, Inches(6.1), Inches(3.5), Inches(0.8), Inches(0.8),
         "→", font_size=60, color=GREEN, bold=True, alignment=PP_ALIGN.CENTER)

# Success card
add_shape_box(slide, Inches(6.8), Inches(1.7), Inches(5.8), Inches(4.8), RGBColor(0x0a, 0x2a, 0x1a))
add_text(slide, Inches(7.1), Inches(1.8), Inches(5.2), Inches(0.5),
         "Iteration 9 — SUCCESS", font_size=24, color=GREEN, bold=True)

succ_items = [
    ("Hypothesis:", "Forecast Error Volatility Signal"),
    ("Result:", "166 trades, Sharpe 1.038, +$13.71"),
    ("Pitfalls:", "clean (none detected)"),
]
for i, (label, val) in enumerate(succ_items):
    y = Inches(2.5 + i * 0.65)
    add_text(slide, Inches(7.1), y, Inches(1.8), Inches(0.5),
             label, font_size=15, color=LIGHT_GRAY, bold=True)
    add_text(slide, Inches(8.9), y, Inches(3.4), Inches(0.5),
             val, font_size=15, color=WHITE)

add_shape_box(slide, Inches(7.1), Inches(4.6), Inches(5.2), Inches(1.6), RGBColor(0x1a, 0x2a, 0x1a))
add_text(slide, Inches(7.3), Inches(4.7), Inches(2.5), Inches(0.3),
         "Agent Reflection:", font_size=12, color=GREEN, bold=True)
add_text(slide, Inches(7.3), Inches(5.05), Inches(4.8), Inches(1.0),
         '"You have a real volatility edge but are using toy calibration. Replace hardcoded volatility with empirical percentile mapping."',
         font_size=14, color=GREEN)

# Bottom callout
add_text(slide, Inches(1), Inches(6.7), Inches(11), Inches(0.5),
         "The agent read its own failure diagnosis, pivoted approach, and found a profitable strategy.",
         font_size=20, color=GREEN, bold=True, alignment=PP_ALIGN.CENTER)


# ─── SLIDE 5: ALL 9 EXPERIMENTS ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(0.5), Inches(0.3), Inches(12), Inches(0.7),
         "The Learning Curve: 9 Experiments", font_size=36, color=WHITE, bold=True)

# Read TSV data
import csv
experiments = []
seen = set()
with open(os.path.join(os.path.dirname(__file__), "experiment_log.tsv")) as f:
    reader = csv.DictReader(f, delimiter="\t")
    for row in reader:
        eid = int(row["exp_id"])
        if eid not in seen:
            seen.add(eid)
            experiments.append(row)

# Table header
headers = ["#", "Phase", "Hypothesis", "City", "OOS Sharpe", "P&L", "Trades", "Status"]
col_widths = [0.4, 0.8, 3.5, 0.6, 1.1, 0.9, 0.8, 0.8]
col_x = [0.5]
for w in col_widths[:-1]:
    col_x.append(col_x[-1] + w)

y_start = Inches(1.2)
row_h = Inches(0.5)

# Header row
add_shape_box(slide, Inches(0.4), y_start - Inches(0.05), Inches(9.1), row_h, RGBColor(0x1a, 0x25, 0x3e))
for i, h in enumerate(headers):
    add_text(slide, Inches(col_x[i]), y_start, Inches(col_widths[i]), row_h,
             h, font_size=12, color=CYAN, bold=True)

# Data rows
for ri, exp in enumerate(experiments):
    y = y_start + row_h * (ri + 1)
    passed = exp["passed"] == "True"
    oos_sharpe = float(exp["oos_sharpe"])
    oos_pnl = float(exp["oos_pnl"])

    if ri % 2 == 0:
        add_shape_box(slide, Inches(0.4), y - Inches(0.05), Inches(9.1), row_h, RGBColor(0x10, 0x16, 0x28))

    row_color = GREEN if passed else (RED if oos_sharpe < -5 else LIGHT_GRAY)
    vals = [
        exp["exp_id"],
        "explore" if "explore" in str(exp.get("phase", "")) else "pivot",
        exp["notes"][:35],
        exp["city"],
        f"{oos_sharpe:.2f}",
        f"${oos_pnl:.0f}",
        exp["oos_trades"],
        "PASS" if passed else "FAIL"
    ]
    for ci, v in enumerate(vals):
        c = GREEN if ci == 7 and passed else (RED if ci == 7 and not passed else row_color)
        add_text(slide, Inches(col_x[ci]), y, Inches(col_widths[ci]), row_h,
                 str(v), font_size=11, color=c, bold=(ci == 7))

# Insight text on the right
add_shape_box(slide, Inches(9.8), Inches(1.2), Inches(3.2), Inches(5.5), DARK_CARD)
add_text(slide, Inches(10.0), Inches(1.3), Inches(2.8), Inches(0.4),
         "Key Observations", font_size=16, color=CYAN, bold=True)

insights = [
    "7 of 9 experiments failed — that's the point. Each failure teaches.",
    "Exp #3-4 had look-ahead bias → pitfall detector caught it.",
    "Exp #8 had only 2 trades → agent pivoted entire approach.",
    "Exp #9 succeeded because it learned from #8's reflection.",
    "Pass rate will improve as the reflection memory grows.",
]
tf = add_text(slide, Inches(10.0), Inches(1.9), Inches(2.8), Inches(4.5),
              f"• {insights[0]}", font_size=12, color=LIGHT_GRAY)
for ins in insights[1:]:
    add_para(tf, f"• {ins}", font_size=12, color=LIGHT_GRAY, space_before=Pt(12))


# ─── SLIDE 6: WHAT MAKES THIS DIFFERENT ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(1), Inches(0.3), Inches(11), Inches(0.7),
         "What Makes This Different", font_size=36, color=WHITE, bold=True)

features = [
    ("Reflection Loop", "Most tools generate strategies but don't learn from failures. Ours performs post-trade analysis like a senior quant PM and feeds insights back.", GREEN),
    ("Pitfall Detection", "8 automated checks catch common research mistakes: overfitting, look-ahead bias, small samples, suspiciously good results.", YELLOW),
    ("Walk-Forward Backtest", "Real out-of-sample validation on actual Kalshi market data. No peeking, no data leakage.", CYAN),
    ("Git Ratchet", "Only improvements survive. Failed experiments are reverted. The codebase only moves forward.", BLUE),
    ("program.md Steering", "Guide the agent in plain English. Like Karpathy's autoresearch but for trading.", RGBColor(0xBB, 0x86, 0xFC)),
    ("Market-Agnostic", "Swap the data loader → works for crypto, sports, elections. The self-improvement loop transfers unchanged.", ORANGE),
]

for i, (title, desc, color) in enumerate(features):
    row = i // 2
    col = i % 2
    x = Inches(0.5 + col * 6.2)
    y = Inches(1.3 + row * 1.9)
    add_shape_box(slide, x, y, Inches(5.9), Inches(1.6))
    add_text(slide, x + Inches(0.2), y + Inches(0.1), Inches(5.4), Inches(0.45),
             title, font_size=20, color=color, bold=True)
    add_text(slide, x + Inches(0.2), y + Inches(0.6), Inches(5.4), Inches(0.9),
             desc, font_size=14, color=LIGHT_GRAY)


# ─── SLIDE 8: EXTENSIBILITY ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(1), Inches(0.3), Inches(11), Inches(0.7),
         "Extending to Other Markets", font_size=36, color=WHITE, bold=True)

add_text(slide, Inches(1), Inches(1.1), Inches(10), Inches(0.5),
         "The architecture is market-agnostic. To apply to a new domain:", font_size=20, color=LIGHT_GRAY)

ext_steps = [
    ("1. Data Loader", "Swap real_data_loader.py to pull from crypto APIs, sports feeds, election polls", BLUE),
    ("2. Strategy Contract", "predict() signature stays the same: input data → {bucket: {confidence, side}}", CYAN),
    ("3. program.md", "Update research directives for the new domain", GREEN),
    ("4. Config", "Adjust fee structure and evaluation thresholds", YELLOW),
]

for i, (title, desc, color) in enumerate(ext_steps):
    y = Inches(1.9 + i * 1.2)
    add_shape_box(slide, Inches(1), y, Inches(11), Inches(0.95))

    circle = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(1.2), y + Inches(0.15), Inches(0.6), Inches(0.6))
    circle.fill.solid()
    circle.fill.fore_color.rgb = color
    circle.line.fill.background()
    ctf = circle.text_frame
    ctf.paragraphs[0].text = str(i + 1)
    ctf.paragraphs[0].font.size = Pt(20)
    ctf.paragraphs[0].font.bold = True
    ctf.paragraphs[0].font.color.rgb = DARK_BG
    ctf.paragraphs[0].alignment = PP_ALIGN.CENTER
    ctf.vertical_anchor = MSO_ANCHOR.MIDDLE

    add_text(slide, Inches(2.1), y + Inches(0.05), Inches(9.5), Inches(0.4),
             title, font_size=18, color=WHITE, bold=True)
    add_text(slide, Inches(2.1), y + Inches(0.45), Inches(9.5), Inches(0.45),
             desc, font_size=14, color=LIGHT_GRAY)

# Bottom: example domains
domains = [
    ("Climate", "Kalshi temp markets", GREEN),
    ("Crypto", "BTC/ETH prediction", BLUE),
    ("Sports", "NBA/NFL outcomes", ORANGE),
    ("Elections", "Polymarket events", RGBColor(0xBB, 0x86, 0xFC)),
]
for i, (name, desc, color) in enumerate(domains):
    x = Inches(1 + i * 3.0)
    add_shape_box(slide, x, Inches(6.2), Inches(2.7), Inches(0.9))
    add_text(slide, x + Inches(0.15), Inches(6.2), Inches(2.4), Inches(0.45),
             name, font_size=18, color=color, bold=True, alignment=PP_ALIGN.CENTER)
    add_text(slide, x + Inches(0.15), Inches(6.6), Inches(2.4), Inches(0.35),
             desc, font_size=12, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)


# ─── SLIDE 9: LIVE DEMO ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(1), Inches(2.0), Inches(11), Inches(1.2),
         "Live Demo", font_size=56, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

add_text(slide, Inches(2), Inches(3.5), Inches(9), Inches(0.8),
         "python3.9 main.py --single-iteration --cities AUS",
         font_size=24, color=GREEN, alignment=PP_ALIGN.CENTER, font_name="Courier New")

add_text(slide, Inches(2), Inches(4.8), Inches(9), Inches(0.5),
         "Watch the agent generate a hypothesis, write strategy code, backtest, and reflect — in real time.",
         font_size=18, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)

add_text(slide, Inches(2), Inches(5.8), Inches(9), Inches(0.5),
         "Dashboard: http://localhost:8050",
         font_size=18, color=BLUE, alignment=PP_ALIGN.CENTER, font_name="Courier New")


# ─── SLIDE 10: CLOSING ───
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide)

add_text(slide, Inches(1), Inches(1.5), Inches(11), Inches(1.2),
         "The Key Insight", font_size=44, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

add_text(slide, Inches(1.5), Inches(3.0), Inches(10), Inches(1.5),
         '"Most AI agents generate code. Ours learns from its own failures."',
         font_size=28, color=GREEN, bold=True, alignment=PP_ALIGN.CENTER)

tf = add_text(slide, Inches(2), Inches(4.8), Inches(9), Inches(1.5),
         "After 9 iterations, it evolved from a -47 Sharpe disaster to a profitable",
         font_size=20, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)
add_para(tf, "strategy with 1.038 Sharpe — without human intervention.",
         font_size=20, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)
add_para(tf, "", font_size=10, color=LIGHT_GRAY)
add_para(tf, "The reflection loop is market-agnostic. Swap the data loader",
         font_size=18, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)
add_para(tf, "and it self-improves on crypto, sports, or elections.",
         font_size=18, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)

add_text(slide, Inches(1), Inches(6.5), Inches(11), Inches(0.5),
         "Built for AGI House Skill Day — Track 3: Self-Improving Skills",
         font_size=14, color=BLUE, alignment=PP_ALIGN.CENTER)


# ─── SAVE ───
out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Self_Evolving_Trading_Agent.pptx")
prs.save(out_path)
print(f"Saved to {out_path}")
print(f"Slides: {len(prs.slides)}")
