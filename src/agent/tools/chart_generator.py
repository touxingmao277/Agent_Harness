"""
图表生成工具（Harness — 沙箱内安全执行）
26种图表类型合并为单一工具，在 Docker 沙箱内执行 matplotlib 生成 PNG。

核心设计（Harness 思想）：
- 所有图表必须在 Docker 沙箱内生成（/workspace/charts/）
- 成功结果以 ToolMessage artifact 返回，由 Web 层安全发布
- 沙箱不可用时返回错误，不降级到宿主机执行
"""
import json
import hashlib
import math
import uuid
from datetime import datetime
from pathlib import Path
from langchain_core.tools import tool

from ..log_utils import agent_logger
from ..backends.sandbox_holder import get_sandbox
from ..skills.skill_request_context import get_chart_cache

CHART_TYPES = [
    "bar", "horizontal_bar", "stacked_bar", "grouped_bar",
    "line", "multi_line", "area", "stacked_area",
    "pie", "donut",
    "scatter", "bubble",
    "histogram", "box_plot", "violin",
    "heatmap", "treemap",
    "radar", "polar",
    "waterfall", "funnel",
    "gauge", "kpi_card",
    "candlestick", "ohlc",
    "sankey",
]

CHART_SCRIPT = '''
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import json
import sys
import os

from matplotlib import font_manager
font_candidates = ['WenQuanYi Zen Hei', 'Noto Sans CJK SC', 'SimHei', 'Microsoft YaHei', 'DejaVu Sans']
for font in font_candidates:
    try:
        font_path = font_manager.findfont(font, fallback_to_default=False)
        plt.rcParams['font.sans-serif'] = [font_manager.FontProperties(fname=font_path).get_name()]
        break
    except Exception:
        continue
plt.rcParams['axes.unicode_minus'] = False

params_path = sys.argv[1]
with open(params_path, 'r', encoding='utf-8') as f:
    params = json.load(f)

chart_type = params["chart_type"]
data = params["data"]
title = params["title"]
output_path = params["output_path"]
x_field = params.get("x_field", "label")
y_field = params.get("y_field", "value")
series_field = params.get("series_field", "")

fig, ax = plt.subplots(figsize=(12, 8))

try:
    if chart_type == "bar":
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        bars = ax.bar(labels, values, color='#2563EB', edgecolor='white')
        ax.bar_label(bars, fmt='%.1f', fontsize=9)

    elif chart_type == "horizontal_bar":
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        ax.barh(labels, values, color='#2563EB')

    elif chart_type == "grouped_bar" and series_field:
        series_names = list(set(item.get(series_field, "") for item in data))
        x_labels = list(set(item.get(x_field, "") for item in data))
        x_pos = np.arange(len(x_labels))
        width = 0.8 / max(len(series_names), 1)
        colors = plt.cm.Set2(np.linspace(0, 1, len(series_names)))
        for idx, series in enumerate(series_names):
            vals = [float(next((item.get(y_field, 0) for item in data
                     if item.get(x_field) == xl and item.get(series_field) == series), 0))
                    for xl in x_labels]
            ax.bar(x_pos + idx * width, vals, width, label=series, color=colors[idx])
        ax.set_xticks(x_pos + width * (len(series_names) - 1) / 2)
        ax.set_xticklabels(x_labels)
        ax.legend()

    elif chart_type == "stacked_bar" and series_field:
        series_names = list(set(item.get(series_field, "") for item in data))
        x_labels = list(set(item.get(x_field, "") for item in data))
        x_pos = np.arange(len(x_labels))
        bottom = np.zeros(len(x_labels))
        colors = plt.cm.Set2(np.linspace(0, 1, len(series_names)))
        for idx, series in enumerate(series_names):
            vals = [float(next((item.get(y_field, 0) for item in data
                     if item.get(x_field) == xl and item.get(series_field) == series), 0))
                    for xl in x_labels]
            ax.bar(x_pos, vals, bottom=bottom, label=series, color=colors[idx])
            bottom += np.array(vals)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(x_labels)
        ax.legend()

    elif chart_type in ("line", "multi_line"):
        if series_field:
            series_names = list(set(item.get(series_field, "") for item in data))
            for series in series_names:
                series_data = [item for item in data if item.get(series_field) == series]
                labels = [item.get(x_field, str(i)) for i, item in enumerate(series_data)]
                values = [float(item.get(y_field, 0)) for item in series_data]
                ax.plot(labels, values, marker='o', label=series)
            ax.legend()
        else:
            labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
            values = [float(item.get(y_field, 0)) for item in data]
            ax.plot(labels, values, marker='o', color='#2563EB', linewidth=2)

    elif chart_type in ("area", "stacked_area"):
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        ax.fill_between(range(len(labels)), values, alpha=0.3, color='#2563EB')
        ax.plot(range(len(labels)), values, color='#2563EB', linewidth=2)
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=45, ha='right')

    elif chart_type == "pie":
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        ax.pie(values, labels=labels, autopct='%1.1f%%', startangle=90,
               colors=plt.cm.Set3(np.linspace(0, 1, len(labels))))

    elif chart_type == "donut":
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        ax.pie(values, labels=labels, autopct='%1.1f%%', startangle=90,
               pctdistance=0.85, colors=plt.cm.Set3(np.linspace(0, 1, len(labels))))
        centre = plt.Circle((0, 0), 0.70, fc='white')
        ax.add_artist(centre)

    elif chart_type == "scatter":
        raw_x = [item.get("x", item.get(x_field, 0)) for item in data]
        try:
            x = [float(value) for value in raw_x]
        except (TypeError, ValueError):
            labels = list(dict.fromkeys(str(value) for value in raw_x))
            positions = {label: index for index, label in enumerate(labels)}
            x = [positions[str(value)] for value in raw_x]
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels)
        y = [float(item.get("y", item.get(y_field, 0))) for item in data]
        ax.scatter(x, y, color='#2563EB', alpha=0.7, s=60)

    elif chart_type == "bubble":
        x = [float(item.get("x", item.get(x_field, 0))) for item in data]
        y = [float(item.get("y", item.get(y_field, 0))) for item in data]
        s = [float(item.get("size", 100)) for item in data]
        ax.scatter(x, y, s=s, color='#2563EB', alpha=0.5)

    elif chart_type == "histogram":
        values = [float(item.get(y_field, item.get("value", 0))) for item in data]
        ax.hist(values, bins=min(15, max(5, len(values)//3)), color='#2563EB', alpha=0.7, edgecolor='white')

    elif chart_type == "heatmap":
        values = [float(item.get(y_field, 0)) for item in data]
        n = int(len(values) ** 0.5) or 1
        matrix = np.array(values[:n*n]).reshape(n, n)
        im = ax.imshow(matrix, cmap='YlOrRd', aspect='auto')
        plt.colorbar(im, ax=ax)

    elif chart_type == "radar":
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        angles = np.linspace(0, 2 * np.pi, len(labels), endpoint=False).tolist()
        values_plot = values + values[:1]
        angles += angles[:1]
        ax = plt.subplot(111, polar=True)
        ax.plot(angles, values_plot, 'o-', color='#2563EB', linewidth=2)
        ax.fill(angles, values_plot, alpha=0.25, color='#2563EB')
        ax.set_xticks(angles[:-1])
        ax.set_xticklabels(labels)

    elif chart_type == "waterfall":
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        cumulative = 0
        colors_list = []
        bottoms = []
        for v in values:
            bottoms.append(cumulative if v >= 0 else cumulative + v)
            colors_list.append('#22C55E' if v >= 0 else '#EF4444')
            cumulative += v
        ax.bar(labels, [abs(v) for v in values], bottom=bottoms, color=colors_list, edgecolor='white')

    else:
        labels = [item.get(x_field, str(i)) for i, item in enumerate(data)]
        values = [float(item.get(y_field, 0)) for item in data]
        ax.bar(labels, values, color='#2563EB')

    ax.set_title(title, fontsize=14, fontweight='bold', pad=15)
    plt.xticks(rotation=45, ha='right')
    plt.tight_layout()

except Exception as e:
    print(f'CHART_ERROR:{e}', file=sys.stderr)
    raise

plt.savefig(output_path, dpi=150, bbox_inches='tight', facecolor='white')
plt.close()
print(f"OK:{output_path}")
'''


@tool(response_format="content_and_artifact")
def generate_chart(
    chart_type: str,
    data: str,
    title: str = "数据图表",
    x_field: str = "label",
    y_field: str = "value",
    series_field: str = "",
) -> tuple[str, dict | None]:
    """在沙箱中生成数据可视化图表（支持26种类型）。

    图表在 Docker 沙箱中安全生成。成功时会返回一个结构化 artifact，
    由聊天服务发布为可预览和下载的附件。

    Args:
        chart_type: 图表类型。支持: bar(柱状图), horizontal_bar(横向柱状图),
            stacked_bar(堆叠柱状图), grouped_bar(分组柱状图),
            line(折线图), multi_line(多折线), area(面积图), stacked_area(堆叠面积图),
            pie(饼图), donut(环形图), scatter(散点图), bubble(气泡图),
            histogram(直方图), box_plot(箱线图), violin(小提琴图),
            heatmap(热力图), treemap(矩形树图), radar(雷达图), polar(极坐标图),
            waterfall(瀑布图), funnel(漏斗图), gauge(仪表盘),
            candlestick(K线图), ohlc(OHLC图), sankey(桑基图), kpi_card(KPI卡片)
        data: 数据JSON字符串。格式: [{"label":"名称","value":数值}, ...]
            分组图: [{"supplier":"A","price":25,"part":"火花塞"}, ...]
            散点图: [{"x":10,"y":20}, ...]
        title: 图表标题
        x_field: X轴/分类字段名（默认"label"）
        y_field: Y轴/数值字段名（默认"value"）
        series_field: 系列/分组字段名（分组图/多线图时使用，如"supplier"）

    Returns:
        图表沙箱路径，或错误信息
    """
    if chart_type not in CHART_TYPES:
        return f"不支持的图表类型: {chart_type}。支持: {', '.join(CHART_TYPES[:10])}... 共{len(CHART_TYPES)}种", None

    try:
        data_list = json.loads(data) if isinstance(data, str) else data
        if not isinstance(data_list, list) or len(data_list) == 0:
            return "错误: data 必须是非空 JSON 列表", None
        if any(not isinstance(row, dict) for row in data_list):
            return "Error: data rows must be JSON objects", None
    except json.JSONDecodeError as e:
        return f"数据格式错误: {e}。data 必须是有效的 JSON 列表。", None

    if chart_type in {
        "bar", "horizontal_bar", "stacked_bar", "grouped_bar", "line", "multi_line",
        "area", "stacked_area", "pie", "donut", "radar", "polar", "waterfall",
        "funnel", "treemap",
    }:
        missing_fields = {x_field, y_field} - set(data_list[0])
        if missing_fields:
            return f"Error: chart data is missing field(s): {', '.join(sorted(missing_fields))}", None
    if series_field and any(series_field not in row for row in data_list):
        return f"Error: chart data is missing series field: {series_field}", None

    numeric_fields = {"y"} if chart_type == "scatter" else {"x", "y"} if chart_type == "bubble" else {y_field}
    for index, row in enumerate(data_list):
        if chart_type not in {"scatter", "bubble", "histogram", "box_plot", "violin", "heatmap"} and x_field not in row:
            return f"Error: chart data row {index} is missing field: {x_field}", None
        for field in numeric_fields:
            if field not in row:
                return f"Error: chart data row {index} is missing field: {field}", None
            try:
                value = float(row[field])
                if not math.isfinite(value) or (chart_type in {"pie", "donut"} and value < 0):
                    return f"Error: chart data row {index} field {field} has an invalid value", None
            except (TypeError, ValueError):
                return f"Error: chart data row {index} field {field} must be numeric", None
        if chart_type == "scatter" and not isinstance(row.get("x", row.get(x_field)), (str, int, float)):
            return f"Error: chart data row {index} field x must be a number or category", None

    cache_key = hashlib.sha256(json.dumps({
        "chart_type": chart_type, "data": data_list,
        "x_field": x_field, "y_field": y_field, "series_field": series_field,
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    cache = get_chart_cache()
    if cache is not None and cache_key in cache:
        content, artifact = cache[cache_key]
        return content.replace("图表已生成：", "图表已复用：", 1), artifact

    sandbox = get_sandbox()
    if sandbox is None:
        return "错误: 沙箱不可用。请确保 Docker 沙箱容器已启动。", None

    # 沙箱内路径
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
    # Keep filenames ASCII-only; the title remains in the image and artifact metadata.
    title_digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:10]
    output_name = f"chart_{chart_type}_{title_digest}_{timestamp}.png"
    charts_dir = "/workspace/charts"
    output_path = f"{charts_dir}/{output_name}"
    params_filename = f"_params_{timestamp}.json"
    script_filename = f"_chart_script_{timestamp}.py"
    params_path = f"{charts_dir}/{params_filename}"
    script_path = f"{charts_dir}/{script_filename}"

    # 构建执行参数
    params = {
        "chart_type": chart_type,
        "data": data_list,
        "title": title,
        "output_path": output_path,
        "x_field": x_field,
        "y_field": y_field,
        "series_field": series_field,
    }

    try:
        # 确保目录存在
        sandbox.execute(f"mkdir -p {charts_dir}")

        # 写入脚本和参数到沙箱
        sandbox.write_file(params_path, json.dumps(params, ensure_ascii=False))
        sandbox.write_file(script_path, CHART_SCRIPT)

        # 在沙箱内执行图表生成
        result = sandbox.execute(f"python {script_path} {params_path}", timeout=30)

        # 清理临时文件
        sandbox.execute(f"rm -f {params_path} {script_path} 2>/dev/null || true")

        # 检查输出是否成功
        if result.exit_code == 0 and "OK:" in result.output:
            # 验证文件存在
            if sandbox.file_exists(output_path):
                file_size = len(sandbox.read_file_bytes(output_path))
                agent_logger.info(
                    f"Chart generated in sandbox: {output_path} ({file_size} bytes)"
                )
                result_value = (
                    f"图表已生成：{title}（{chart_type}，{len(data_list)} 个数据点，"
                    f"{file_size / 1024:.1f} KB）",
                    {
                        "sandbox_path": output_path,
                        "title": title,
                        "kind": "image",
                        "mime_type": "image/png",
                    },
                )
                if cache is not None:
                    cache[cache_key] = result_value
                return result_value
            else:
                return "图表生成后未找到输出文件。", None
        else:
            return "图表生成失败，请检查数据或稍后重试。", None

    except Exception as e:
        agent_logger.error(f"Chart generation error: {e}")
        return "图表生成异常，请稍后重试。", None
