"""A local, script-free camera check. Stills only enter the explicitly requested HTML output."""

from __future__ import annotations

import base64
from html import escape
from io import BytesIO
from pathlib import Path
from string import Template

import numpy as np
from PIL import Image

from .adaptive import Profile
from .models import Batch, digest
from .tracking import Box, Tracker
from .view_check import Shift, ViewCheck, ViewPictures

STATES = {
    "unknown": ("看不清", "Unclear"),
    "carried": ("跟着夹爪移动", "Moved with the gripper"),
    "stationary": ("位置几乎没变", "Little movement"),
    "miss": ("可能抓空", "Possible missed pick"),
    "separated": ("提前分开", "Early separation"),
    "fall": ("可能掉落", "Possible drop"),
    "retry": ("可能重新抓取", "Possible second attempt"),
}

REASONS = {
    "camera_shift": ("背景也在移动，先固定相机。", "The background moves. Secure the camera."),
    "no_complete_contraction": (
        "未找到完整的合爪再张开动作。请核对实测开度、单位和录像起止点。",
        "No complete close and open cycle. Check measured aperture, units and recording boundaries.",
    ),
    "target_not_visible_at_close": (
        "合爪时没能定位物体。请核对目标框，或换个角度拍到夹指之间。",
        "The object could not be located at closure. Check the mark or try a view between the fingers.",
    ),
    "continuity_lost": (
        "中途丢失轨迹。请看是否有遮挡或相似颜色的物体。",
        "The track breaks. Look for an occlusion or objects of similar color.",
    ),
    "insufficient_visible_motion": (
        "没有看到足够的共同移动。请确认物体和夹指都在画面里，且颜色能分开。",
        "The object and fingers did not move together clearly enough. Check that both the object and the finger are visible and distinct.",
    ),
    "no_visible_lift": (
        "看不清物体离开台面。请从侧面拍到抬起的过程。",
        "The lift is unclear. Try a side view that shows clearance above the table.",
    ),
}


def image(pixels: np.ndarray, alt: str) -> str:
    buffer = BytesIO()
    Image.fromarray(pixels).save(buffer, format="JPEG", quality=90)
    data = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f'<img src="data:image/jpeg;base64,{data}" alt="{escape(alt)}" width="{pixels.shape[1]}" height="{pixels.shape[0]}">'


def mark(box: Box, height: int, letter: str, color: str) -> str:
    x, y, w, h = box
    geometry = (
        f"left:{x / 320:.4%};top:{y / height:.4%};width:{w / 320:.4%};height:{h / height:.4%}"
    )
    return f'<i aria-hidden="true" data-key="{letter}" style="{geometry};--color:{color}"></i>'


def changes(item: Shift, zh: bool) -> str:
    if item.box == "jaw":
        part = "夹指框" if zh else "Finger mark"
    else:
        part = "物体框" if zh else "Object mark"
    directions = (("左", "left"), ("右", "right"), ("上", "up"), ("下", "down"))
    direction = directions[0 if item.dx < 0 else 1 if item.dx else 2 if item.dy < 0 else 3][
        0 if zh else 1
    ]
    distance = abs(item.dx or item.dy)
    message = (
        f"{part}向{direction}移 {distance} 像素"
        if zh
        else f"{part} shifted {distance} px {direction}"
    )
    results = []
    if item.error:
        results.append(
            "无法重新辨认，请检查边缘与颜色" if zh else "mark rejected, check the edges and colors"
        )
    if item.changed:
        ids = ", ".join(escape(s) for s in item.changed)
        results.append(f"记录 {ids} 的判断改变" if zh else f"different findings for {ids}")
    for key, delta in item.moved_frames.items():
        name = escape(key)
        results.append(
            f"记录 {name} 的判断相同，提示点相差最多 {delta} 帧"
            if zh
            else f"the finding for run {name} stayed the same and the largest timing shift was {delta} {'frame' if delta == 1 else 'frames'}"
        )
    if not results:
        return ""
    return (
        "<li>"
        + message
        + ("，" if zh else ", ")
        + (", ".join(results))
        + ("。" if zh else ".")
        + "</li>"
    )


def write_view_report(
    out: Path,
    batch: Batch,
    profile: Profile,
    tracker: Tracker,
    report: ViewCheck,
    pictures: ViewPictures,
    *,
    zh: bool,
) -> None:
    if pictures.marked is None or (report.reference_hash, report.tracker) != (
        digest(batch),
        digest(tracker),
    ):
        raise ValueError("Mismatched view report")

    def say(cn: str, en: str) -> str:
        return cn if zh else en

    title = say("机位检查", "Camera check")
    counts = {
        "change_view": say("先检查机位和开度", "Check the view and readings"),
        "inspect": say("先核对这些画面", "Inspect the frames first"),
        "compare": say("用下一批做对照", "Compare on a new batch"),
    }
    messages = {
        "change_view": say(
            "成功记录里没有一次能确认物体跟着夹爪移动。请先排查下方列出的原因，暂时沿用原来的抽查方式。",
            "No successful run showed clear movement with the gripper. Check the issues below and keep your usual review order.",
        ),
        "inspect": say(
            "请核对下方的提示和标框，尤其是物体刚离开台面的时刻。",
            "Check the marks and findings below, especially when the object first leaves the surface.",
        ),
        "compare": say(
            "保持同样的回看名额，在另一批录像上和按时长抽查作比较。",
            "On a separate batch, compare against the longest runs first with the same review budget.",
        ),
    }
    advice = [f"<p>{messages[report.recommendation]}</p>"]
    if report.duplicate_images:
        ids = ", ".join(escape(s) for s in report.duplicate_images)
        advice.append(
            "<p>"
            + say(
                f"记录 {ids} 的取样画面有重复。请核对录像来源与起始时间。",
                f"Repeated sampled images in {ids}. Verify source files and offsets.",
            )
            + "</p>"
        )
    if report.review_successes:
        ids = ", ".join(escape(s) for s in report.review_successes)
        advice.append(
            "<p>"
            + say(
                f"记录 {ids} 标为成功，过程中还有其他提示，请核对是否重新抓取。",
                f"Successful runs with additional findings include {ids}. Check for a second attempt.",
            )
            + "</p>"
        )
    for name in report.unresolved:
        advice.append("<p>" + say(*REASONS.get(name, (escape(name), escape(name)))) + "</p>")
    affected = {uid for s in report.shifts for uid in [*s.changed, *s.moved_frames]}
    if report.shifts:
        distance = abs(report.shifts[0].dx or report.shifts[0].dy)
        lines = "".join(changes(s, zh) for s in report.shifts)
        advice.append(
            "<p>"
            + say(
                f"在 320 像素宽的参考图上，把两个框分别向四个方向移动 {distance} 像素。",
                f"Each mark was shifted {distance} px in four directions on the 320 px reference.",
            )
            + "</p>"
        )
        advice.append(
            "<ul>" + lines + "</ul>"
            if lines
            else "<p>"
            + say(
                "八次检查的动作判断和提示帧都相同。",
                "All eight checks gave the same findings and frames.",
            )
            + "</p>"
        )
    else:
        advice.append(
            "<p>"
            + say("本次没有检查移动标框的影响。", "Sensitivity to mark placement was not tested.")
            + "</p>"
        )

    by_id = {r.uid: r for r in batch.trials}
    items = []
    first = next(
        (
            r.uid
            for r in report.trials
            if r.uid in affected
            or "unknown" in r.states
            or r.uid in report.review_successes
            or not r.states
        ),
        report.trials[0].uid,
    )
    for row in report.trials:
        uid = escape(row.uid)
        ref = by_id[row.uid]
        records = pictures.by_uid[row.uid]
        status = (
            say("结果未记", "No result")
            if ref.success is None
            else (say("成功", "Success") if ref.success else say("未成功", "Unsuccessful"))
        )
        label = say("记录", "Run") + " " + uid
        found = " · ".join(say(*STATES[s]) for s in row.states) or say(
            "没有完整动作", "No full cycle"
        )
        captions = []
        for index, frame in records.items():
            when = f"{index / ref.fps:.2f} s"
            captions.append(
                f"<figure>{image(frame, label + ' · ' + when)}<figcaption>{when}</figcaption></figure>"
            )
        hints = "".join(
            "<p>" + say(*REASONS[k]) + "</p>" for k in dict.fromkeys(row.reasons) if k in REASONS
        )
        opened = " open" if row.uid == first else ""
        frames = ", ".join(str(i) for i in row.inspect_frames)
        times = (say("提示帧 ", "Review frames ") + frames + " · ") if frames else ""
        items.append(
            f'<details{opened}><summary><strong>{label}</strong><span class="result">{status}</span><span class="finding">{found}</span></summary>{hints}<div class="strip">{"".join(captions)}</div><small>{times}SHA-256 {escape(row.pixels)}</small></details>'
        )
    count = report.carried
    total = report.successes
    n = len(report.trials)
    visible = report.readable
    source = (
        escape(profile.camera)
        + say(" · 记录 ", " · Run ")
        + escape(tracker.reference)
        + say(f" · 第 {tracker.frame} 帧", f" · Frame {tracker.frame}")
    )
    caption = say("A 物体　B 夹指", "A Object　 B Finger")
    notes = say(
        "这里只检查拍摄条件。看到了物体随夹爪移动，也要另查最后是否放对。报告含录像截图，请按团队要求保管。",
        "This checks visibility only. Confirm final placement separately. Keep this report with your recordings as it contains stills.",
    )
    html = Template(
        Path(__file__).with_name("view_report.html").read_text(encoding="utf8")
    ).substitute(
        title=title,
        language=say("zh-CN", "en"),
        heading=say("能看清抓取过程吗？", "Can you see the object move with the gripper?"),
        count=f"{count} / {total}",
        meaning=say(
            f"{total} 条标为成功的记录中，有 {count} 条看到了物体跟随夹爪移动。",
            f"In {count} of {total} successful runs, the object visibly moved with the gripper.",
        ),
        coverage=say(
            f"检查了 {n} 条参考录像，其中 {visible} 条看得清至少一次抓取。",
            f"At least one grasp could be assessed in {visible} of {n} reference recordings.",
        ),
        image=image(pictures.marked, caption),
        marks=mark(tracker.object_box, tracker.height, "A", "#4cdfff")
        + mark(tracker.jaw_box, tracker.height, "B", "#ffce51"),
        legend=caption + " · " + source,
        next=counts[report.recommendation],
        advice="".join(advice),
        records=say("逐条看参考录像", "Reference recordings"),
        hint=say(
            "展开查看关键画面。成败以原记录为准，动作提示来自录像跟踪。每条从零开始计时。",
            "Expand each run for key frames. The recorded outcome and the tracking finding are shown separately. Times start at the beginning of each run.",
        ),
        items="".join(items),
        foot=f"<p>{notes}</p><code>Tracker SHA-256 {report.tracker}</code><code>Check SHA-256 {digest(report)}</code>",
    )
    with out.open("x", encoding="utf8") as handle:
        handle.write(html)
