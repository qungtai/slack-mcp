"""Plot requests built from the Northwind Travel fixtures: one per chart type, plus a localised waterfall. Shared by the unit and live tests."""
from . import northwind

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov"]
SRC_PAID = "Source: Northwind Travel paid media, 2026-01-01 to 2026-11-22, USD (synthetic data)"
SRC_MMM = "Source: Northwind Travel marketing mix model, 99 weeks (2025-W01 to 2026-W47), synthetic data"
SRC_MMM_VI = "Nguồn: mô hình marketing mix của Northwind Travel, 99 tuần (2025-W01 đến 2026-W47), dữ liệu giả lập"


def showcases():
    """List of (label, context, spec); spec is a ready slack_post_plot request without a destination."""
    paid, mmm = northwind.paid_media(), northwind.mmm_results()
    months, channels = paid["months"], mmm["channels"]
    cost = {c: [round(paid["channels"][c][m]["cost"]) for m in months] for c in channels}
    weeks = [w.replace("|", "-W") for w in mmm["weeks"]]
    media = mmm["media_weekly"]
    mults = mmm["curve_mults"]
    stack = {"type": "stacked_bar", "title": "Paid media spend by channel, by month", "subtitle": "USD, 2026 to date", "source": SRC_PAID,
             "categories": MONTH_NAMES, "prefix": "$", "series": [{"name": c, "values": cost[c]} for c in channels]}
    steps = ([{"label": "Base", "value": round(mmm["base_total"]), "kind": "start"}]
             + [{"label": c, "value": round(mmm["contrib"][c]), "kind": "delta"} for c in channels]
             + [{"label": "Forecast total", "kind": "total"}])
    waterfall = {"type": "waterfall", "title": "What drove revenue", "subtitle": "Base plus each channel's contribution over 99 weeks (USD)",
                 "source": SRC_MMM, "prefix": "$", "steps": steps}
    return [
        ("stacked_bar", "Monthly spend by channel in USD.", stack),
        ("stacked_bar percent", "Spend mix by channel, each column is 100%.",
         {**stack, "mode": "percent", "title": "Paid media mix by channel, by month", "subtitle": "Share of each month's spend"}),
        ("stacked_area", "Weekly media contribution by channel from the model.",
         {"type": "stacked_area", "title": "Weekly media contribution", "subtitle": "Revenue the model credits to each channel (USD per week)",
          "source": SRC_MMM, "categories": weeks, "prefix": "$", "series": [{"name": c, "values": [round(v) for v in media[c]]} for c in channels]}),
        ("waterfall", "Base plus channel contributions adds up to the forecast total (default English legend).", waterfall),
        ("waterfall vi", "Same waterfall with a Vietnamese title, labels and legend.",
         {**waterfall, "title": "Đóng góp theo kênh vào doanh thu", "subtitle": "Nền cộng đóng góp của từng kênh, tổng 99 tuần (USD)", "source": SRC_MMM_VI,
          "steps": [{**s, "label": {"Base": "Nền", "Forecast total": "Tổng dự báo"}.get(s["label"], s["label"])} for s in steps],
          "legend": {"total": "Nền / Tổng", "up": "Đóng góp kênh"}}),
        ("scatter", "Spend against ROAS, bubble size is contributed revenue.",
         {"type": "scatter", "title": "Spend and ROAS by channel", "subtitle": "ROAS of 1.0 is break-even: each dollar returns a dollar", "source": SRC_MMM,
          "x_label": "Total spend (USD)", "y_label": "ROAS", "x_prefix": "$", "size_label": "Bubble size: contributed revenue",
          "y_ref": {"value": 1.0, "label": "Break-even"},
          "points": [{"label": c, "x": round(mmm["spend"][c]), "y": round(mmm["roas"][c], 2), "size": round(mmm["contrib"][c])} for c in channels]}),
        ("heatmap", "Spend by channel and month.",
         {"type": "heatmap", "title": "Spend by channel and month", "subtitle": "USD; darker means more spend", "source": SRC_PAID, "prefix": "$",
          "rows": channels, "columns": MONTH_NAMES, "values": [cost[c] for c in channels]}),
        ("small_multiples", "One small chart per channel on a shared scale.",
         {"type": "small_multiples", "title": "Weekly media contribution, one panel per channel", "subtitle": "Same y-axis in every panel (USD per week)",
          "source": SRC_MMM, "categories": weeks, "prefix": "$", "panel_columns": 3,
          "series": [{"name": c, "values": [round(v) for v in media[c]]} for c in channels]}),
        ("response_curve", "Weekly revenue at each spend level; the band is the P10 to P90 range of ROAS (approximate).",
         {"type": "response_curve", "title": "Response to spend", "source": SRC_MMM, "prefix": "$", "x": mults, "x_labels": [f"{round(m * 100)}%" for m in mults],
          "subtitle": "Weekly revenue at each spend level; band = approximate P10 to P90 of ROAS, dot = current spend",
          "x_label": "Spend relative to now", "y_label": "Revenue per week (USD)", "current_x": 1.0, "current_label": "Now",
          "lines": [{"name": c, "y": [round(v) for v in mmm["curves"][c]],
                     "lower": [round(v * mmm["roas_p10"][c] / mmm["roas"][c]) for v in mmm["curves"][c]],
                     "upper": [round(v * mmm["roas_p90"][c] / mmm["roas"][c]) for v in mmm["curves"][c]]} for c in ("Search Generic", "Meta", "TikTok")]}),
    ]
