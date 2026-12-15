"""Plain text for the decision owner. A clip duration never estimates reviewer time."""

from __future__ import annotations

from collections import Counter

from .benchmark import Result
from .models import Verdict, digest


def summary(v: Verdict, retries: list[Result], transfers: list[Result], *, zh: bool) -> str:
    def say(cn: str, en: str) -> str:
        return cn if zh else en

    def line(s: str) -> str:
        return " ".join(s.split())

    r = v.report
    counts = Counter(v.results.values())
    retake, unclear = counts["retest"], counts["unresolved"]
    done, unchecked = counts["checked"], counts["not_reviewed"]
    total = len(r.records)
    lines = [
        "VLARUX  ·  " + say("真机复核", "Robot review") + "  ·  " + line(r.batch),
        "  /  ".join(map(line, [r.protocol.station, r.protocol.task, r.version])),
        "",
        say(
            f"本批 {total} 条记录。需复测 {retake} 条，证据不足 {unclear} 条，已核对 {done} 条，未复核 {unchecked} 条。",
            f"{total} runs. {retake} to retest, {unclear} unresolved, {done} checked, {unchecked} unreviewed.",
        ),
    ]
    if retake or unclear:
        lines.append(
            say(
                "按 retest.csv 中的工况和最低次数安排复测。证据不足的记录也列在其中。",
                "Use retest.csv for the setups and minimum new runs. It includes unresolved cases.",
            )
        )
    if unchecked:
        lines.append(say("未复核的记录还不能算通过。", "Unreviewed runs remain open."))
    if not r.protocol.grip:
        lines.append(
            say(
                "没有标定，本批不比较信号和时长排序。",
                "No calibration was supplied. This batch has no ranking comparison.",
            )
        )
    elif not retries:
        lines.append(
            say(
                "本批没有标为成功的记录，无法比较两种排序。",
                "No runs were marked successful, so there is no queue comparison.",
            )
        )
    else:
        if transfers:
            lines.append(
                say(
                    "同一条录像可能既有重试又有掉落。请分开看两项，不能相加。",
                    "A run can include a retry and a drop. Read the two counts separately.",
                )
            )
        for index, t in enumerate(retries):
            lines.extend(["", line(t.condition)])
            if not t.budget:
                lines.append(
                    say(
                        "标为成功的记录全部属于必查项，无法比较排序。",
                        "Every apparent success already required inspection. Nothing remains to compare.",
                    )
                )
                continue
            if t.required_successes:
                lines.append(
                    say(
                        f"成功记录中，已列为必查的 {t.required_successes} 条不计入比较。",
                        f"Excluded {t.required_successes} apparent successes already due for mandatory review.",
                    )
                )
            lines.append(
                say(
                    f"从 {t.eligible_successes} 条成功记录中，两种方法各看 {t.budget} 条。其中 {t.shared_slots} 条相同。",
                    f"Each method selected {t.budget} of {t.eligible_successes} apparent successes, with {t.shared_slots} in common.",
                )
            )
            lines.append(
                say(
                    f"信号优先的原片共 {t.signal_seconds:.2f} 秒，最长优先共 {t.duration_seconds:.2f} 秒。实际复核用时需另记。",
                    f"Footage totals {t.signal_seconds:.2f} s by signals and {t.duration_seconds:.2f} s by duration. Measure reviewer time separately.",
                )
            )
            metrics = [(say("重试", "Retry"), t)]
            if transfers:
                metrics.append((say("抓空或掉落", "Missed pickup or drop"), transfers[index]))
            for name, x in metrics:
                lines.append("")
                lines.append(
                    name
                    + "  ·  "
                    + say(
                        f"信号优先找到 {x.signal_hits} 条，最长优先找到 {x.duration_hits} 条。",
                        f"Found {x.signal_hits} by signals and {x.duration_hits} by duration.",
                    )
                )
                if x.unjudged_or_unclear:
                    lines.append(
                        say(
                            f"入选的记录还有 {x.unjudged_or_unclear} 条没判清，暂不判断哪种方法更好。",
                            f"{x.unjudged_or_unclear} selected runs remain unresolved. No winner yet.",
                        )
                    )
                elif x.winner == "unverified":
                    lines.append(
                        say(
                            "换一下并列记录的先后顺序，优势就可能消失。",
                            "A different order for tied runs could erase the lead.",
                        )
                    )
                if x.outside_confirmed or x.outside_unclear:
                    lines.append(
                        say(
                            f"两边都没选中的记录里，另查实 {x.outside_confirmed} 条，还有 {x.outside_unclear} 条未确定。",
                            f"Outside both lists, {x.outside_confirmed} more were confirmed and {x.outside_unclear} remain unknown.",
                        )
                    )
    lines.extend(
        [
            "",
            say(
                "逐条依据见 decisions.csv。", "See decisions.csv for the evidence behind each call."
            ),
            "SHA-256  " + digest(v),
        ]
    )
    return chr(10).join(lines) + chr(10)
