"""生成 docs/架构图-v2.png：五层架构（A2A + MCP）示意图。

风格对齐用户给出的参考图：白底、黑框、按层分行、右侧项目实现思路与启动顺序、
彩色文字区分角色（蓝色=文件名/服务、绿色=专家、紫色=MCP 工具、蓝色=数据表）。

布局约定：
- 画布 1900x1000；左侧图区 x=20..1240，右侧说明区 x=1290..1880；
- 行高与坐标集中在下方常量，改布局只动常量；
- 层标签放在每行左上角（x=20），宽度受控，避免压到第一列箭头；
- 共享服务层标签放在大框内左上角（框够宽，避免与四个下行箭头冲突）。

运行（项目根目录）：
    <bundled-python> scripts/render_architecture.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1900, 1000
BG = "#FFFFFF"
INK = "#1A1A1A"
LAYER_RED = "#C00000"
NAME_BLUE = "#1F4E79"
EXPERT_GREEN = "#2E7D32"
MCP_PURPLE = "#6A1B9A"
DATA_BLUE = "#1565C0"
NOTE_GRAY = "#444444"
PORT_ORANGE = "#B35C00"

FONT_DIR = Path("C:/Windows/Fonts")
FONT_REG = FONT_DIR / "msyh.ttc"
FONT_BOLD = FONT_DIR / "msyhbd.ttc"

# 列布局：4 列，列宽 250，间距 40，首列 x=80 → 列中心 205/495/785/1075
COLS = (80, 370, 660, 950)
COL_W = 250


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """统一字体入口：微软雅黑，粗体走 msyhbd。"""
    return ImageFont.truetype(str(FONT_BOLD if bold else FONT_REG), size)


def draw_text(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, fnt, color: str, center_x=None):
    """单行文本；center_x 给定时以它为中心水平居中。返回文本宽度。"""
    w = draw.textlength(text, font=fnt)
    if center_x is not None:
        draw.text((center_x - w / 2, y), text, font=fnt, fill=color)
    else:
        draw.text((x, y), text, font=fnt, fill=color)
    return w


def draw_list(draw, x, y, items, line_h=28):
    """按行绘制列表，返回结束 y。items: [(text, font, color, line_h?)]。"""
    for item in items:
        text, fnt, color = item[0], item[1], item[2]
        draw.text((x, y), text, font=fnt, fill=color)
        y += item[3] if len(item) > 3 else line_h
    return y


def box(draw: ImageDraw.ImageDraw, xy, *, dashed=False, border=INK, width=2):
    """黑框盒子；dashed=True 画可选模块（合规专家/合规工具）。"""
    x0, y0, x1, y1 = xy
    if not dashed:
        draw.rectangle(xy, outline=border, width=width)
        return
    step, gap = 14, 10
    for start in range(x0, x1, step + gap):
        end = min(start + step, x1)
        draw.line([(start, y0), (end, y0)], fill=border, width=width)
        draw.line([(start, y1), (end, y1)], fill=border, width=width)
    for start in range(y0, y1, step + gap):
        end = min(start + step, y1)
        draw.line([(x0, start), (x0, end)], fill=border, width=width)
        draw.line([(x1, start), (x1, end)], fill=border, width=width)


def arrow_down(draw: ImageDraw.ImageDraw, x: int, y1: int, y2: int, color: str):
    """粗箭头：矩形杆 + 三角头。"""
    shaft_w, head_w, head_h = 12, 34, 24
    draw.rectangle([x - shaft_w // 2, y1, x + shaft_w // 2, y2 - head_h], fill=color)
    draw.polygon(
        [(x - head_w // 2, y2 - head_h), (x + head_w // 2, y2 - head_h), (x, y2)],
        fill=color,
    )


def main() -> None:
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # ---------- 行 1：客户端层（双端） ----------
    draw_text(draw, 20, 22, "① 客户端层（双端）", font(18, True), LAYER_RED)
    clients = [
        (120, 260, "demo.py", "命令行客户端"),
        (470, 300, "api_server.py", "Web 客户端（审批台）"),
    ]
    for x, w, name, sub in clients:
        box(draw, [x, 56, x + w, 152])
        draw_text(draw, 0, 72, name, font(17, True), NAME_BLUE, center_x=x + w / 2)
        draw_text(draw, 0, 104, sub, font(15), NOTE_GRAY, center_x=x + w / 2)
    arrow_down(draw, 250, 152, 222, INK)
    arrow_down(draw, 620, 152, 222, INK)

    # ---------- 行 2：共享服务层（orchestrator） ----------
    box(draw, [110, 222, 1200, 332])
    draw_text(draw, 130, 234, "② 共享服务层（orchestrator.py）", font(17, True), LAYER_RED)
    draw_text(
        draw, 0, 262, "对话/案件状态 + 上下文聚合 + Memory + 意图路由", font(15), NOTE_GRAY, center_x=655
    )
    draw_text(
        draw, 0, 290, "审批状态机（interrupt / 恢复） + 幂等台账 + 审计链", font(15), NOTE_GRAY, center_x=655
    )

    # ---------- 行 3：A2A 代理服务器（专家） ----------
    draw_text(draw, 20, 374, "③ A2A 专家层", font(18, True), LAYER_RED)
    experts = [
        (COLS[0], "triage_server.py", "分诊专家", False, ""),
        (COLS[1], "investigation_server.py", "调查专家", False, ""),
        (COLS[2], "containment_server.py", "处置专家", False, "input-required = 审批"),
        (COLS[3], "compliance_server.py", "合规专家（可选）", True, ""),
    ]
    for x, name, role, dashed, note in experts:
        box(draw, [x, 404, x + COL_W, 514], dashed=dashed)
        draw_text(draw, 0, 420, name, font(15, True), NAME_BLUE, center_x=x + COL_W / 2)
        draw_text(draw, 0, 446, role, font(16, True), EXPERT_GREEN, center_x=x + COL_W / 2)
        if note:
            draw_text(draw, 0, 476, note, font(13), LAYER_RED, center_x=x + COL_W / 2)
        arrow_down(draw, x + COL_W // 2, 332, 404, EXPERT_GREEN)

    # ---------- 行 4：MCP 服务器（工具标准化） ----------
    draw_text(draw, 20, 552, "④ MCP 工具层", font(18, True), LAYER_RED)
    mcps = [
        (COLS[0], "mcp_intel", "资产 / 情报工具", False),
        (COLS[1], "mcp_forensics", "日志 / 取证工具", False),
        (COLS[2], "mcp_actions", "封禁 / 隔离（令牌）", False),
        (COLS[3], "mcp_compliance", "控制项 / 映射工具", True),
    ]
    for x, name, sub, dashed in mcps:
        box(draw, [x, 580, x + COL_W, 676], dashed=dashed)
        draw_text(draw, 0, 596, name, font(16, True), MCP_PURPLE, center_x=x + COL_W / 2)
        draw_text(draw, 0, 624, sub, font(14), NOTE_GRAY, center_x=x + COL_W / 2)
        arrow_down(draw, x + COL_W // 2, 514, 580, MCP_PURPLE)

    # ---------- 行 5：数据层（业务库） ----------
    draw_text(draw, 20, 712, "⑤ 数据层", font(18, True), LAYER_RED)
    data = [
        (COLS[0], "资产表 / IOC 情报", False),
        (COLS[1], "告警表 alerts\n案件表 cases", False),
        (COLS[2], "动作台账 action_ledger", False),
        (COLS[3], "findings / controls 表", True),
    ]
    for x, text, dashed in data:
        box(draw, [x, 742, x + COL_W, 812], dashed=dashed)
        y = 756
        for line in text.split("\n"):
            draw_text(draw, 0, y, line, font(15, True), DATA_BLUE, center_x=x + COL_W / 2)
            y += 28
        arrow_down(draw, x + COL_W // 2, 676, 742, DATA_BLUE)

    # ---------- 行 6：知识层（文档解析 + 向量库） ----------
    # MinerU 负责 PDF/DOCX/OCR → Markdown；向量库 Milvus 与 pgvector 二选一（env 切换）
    draw_text(draw, 20, 842, "⑥ 知识层（RAG 存储与解析）", font(18, True), LAYER_RED)
    box(draw, [80, 872, 580, 942])
    draw_text(draw, 0, 884, "MinerU 解析服务", font(15, True), NAME_BLUE, center_x=330)
    draw_text(
        draw, 0, 912, "PDF / DOCX / PPTX / OCR → Markdown（表格/公式/版面）", font(13), NOTE_GRAY, center_x=330
    )

    box(draw, [620, 872, 1200, 942])
    draw_text(
        draw, 0, 884, "向量库：Milvus（HNSW / IVF_FLAT）+ pgvector", font(15, True), NAME_BLUE, center_x=910
    )
    draw_text(
        draw, 0, 912, "bge-m3 1024 维；SECOPS_VECTOR_STORE=milvus|pgvector|memory", font(13), NOTE_GRAY, center_x=910
    )

    # MinerU → 向量库 的短箭头（同一入库链路）
    draw.line([(584, 907), (614, 907)], fill=DATA_BLUE, width=6)
    draw.polygon([(614, 896), (614, 918), (620, 907)], fill=DATA_BLUE)

    draw_text(
        draw,
        20,
        956,
        "入库链路：PDF/DOCX → MinerU → chunking 切块 → bge-m3 embedding → Milvus/pgvector → RAG 召回",
        font(13),
        NOTE_GRAY,
    )
    draw_text(
        draw,
        20,
        978,
        "业务库：Postgres（cases / ledger / audit / findings） + Wazuh 采集（alerts.json / indexer）",
        font(13),
        NOTE_GRAY,
    )

    # ---------- 右侧说明区 ----------
    nx = 1290
    y = 22
    y = draw_list(
        draw,
        nx,
        y,
        [
            ("每一层都只做一件事，层与层之间通过 A2A / MCP 协议通信", font(15, True), LAYER_RED, 26),
            ("→ 这就是微服务架构在 AI 系统中的应用", font(15, True), LAYER_RED, 26),
        ],
    )

    y += 26
    y = draw_list(draw, nx, y, [("项目的实现思路：", font(16, True), INK, 30)])
    y = draw_list(
        draw,
        nx,
        y,
        [
            ("1. 初始化仓库与依赖（git / venv / requirements）", font(15), INK, 28),
            ("2. 初始化数据库（Alembic 迁移 0001–000N）", font(15), INK, 28),
            ("3. 数据采集（Wazuh alerts.json / indexer 分页）", font(15), INK, 28),
            ("4. 完成 MCP 服务器（3–4 个工具 server）", font(15), INK, 28),
            ("5. 完成 A2A 代理服务器（分诊/调查/处置/合规）", font(15), INK, 28),
            ("6. 记忆模块与共享服务（上下文 / 路由 / 审批）", font(15), INK, 28),
            ("7. 完成客户端（main.py + api_server.py + index.html）", font(15), INK, 28),
            ("8. 启动全部服务联调（多进程脚本 + 端到端验收）", font(15), INK, 28),
        ],
    )

    y += 24
    y = draw_list(draw, nx, y, [("正确的启动顺序：", font(16, True), INK, 30)])
    y = draw_list(
        draw,
        nx,
        y,
        [
            ("1. 启动 Postgres（脚本自动迁移建表）", font(15), INK, 28),
            ("2. 启动 MCP 服务器（6001 – 6004）", font(15), INK, 28),
            ("3. 启动 A2A 代理服务器（5010 – 5013）", font(15), INK, 28),
            ("4. 启动 orchestrator 共享服务（8788）", font(15), INK, 28),
            ("5. 启动客户端（CLI / 浏览器）", font(15), INK, 28),
        ],
    )

    y += 22
    y = draw_list(
        draw,
        nx,
        y,
        [
            ("确保表已创建、数据已迁移", font(15, True), PORT_ORANGE, 24),
            ("3–4 个 MCP 服务：端口 6001 – 6004", font(15), PORT_ORANGE, 24),
            ("3–4 个 A2A 服务：端口 5010 – 5013", font(15), PORT_ORANGE, 24),
            ("共享服务 8788（API + SSE 事件流）", font(15), PORT_ORANGE, 24),
        ],
    )

    y += 26
    y = draw_list(
        draw,
        nx,
        y,
        [
            ("A2A 任务状态机：", font(15, True), LAYER_RED, 24),
            ("submitted → working →（input-required = 审批）", font(14), NOTE_GRAY, 22),
            ("→ completed / failed / cancelled", font(14), NOTE_GRAY, 22),
            ("幂等键 = taskId = case_id；contextId = tenant", font(14), NOTE_GRAY, 22),
            ("A2A：核心子集 + 真实 HTTP 五端点（流式/鉴权不做）", font(14), NOTE_GRAY, 22),
            ("当前 triage 单专家挂在主 API 根路径；专家进程为目标形态", font(13), NOTE_GRAY, 22),
        ],
    )

    y += 24
    y = draw_list(
        draw,
        nx,
        y,
        [
            ("Milvus：compose standalone（etcd + MinIO），HNSW/IVF_FLAT 索引", font(13), NOTE_GRAY, 22),
            ("MinerU：PDF/DOCX/OCR 解析服务；离线不可用时降级 txt/md + pypdf", font(13), NOTE_GRAY, 22),
            ("解析结果 → chunking 切块 → bge-m3 embedding → 向量库 → RAG 召回", font(13), NOTE_GRAY, 22),
        ],
    )

    out = Path(__file__).resolve().parent.parent / "docs" / "架构图-v2.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PNG")
    print(f"saved: {out}")


if __name__ == "__main__":
    main()
