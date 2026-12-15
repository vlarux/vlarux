"""Build the bilingual camera-check pages using only the published sample archive."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cube_example import embed_clips

from vlarux.acceptance.adaptive import Profile
from vlarux.acceptance.adaptive_cli import adaptive_screen
from vlarux.acceptance.commands import export_review
from vlarux.acceptance.models import Batch, Report
from vlarux.acceptance.tracking import Tracker
from vlarux.acceptance.view_check import ViewPictures, check_view
from vlarux.acceptance.view_report import write_view_report

OUT = Path(__file__).resolve().parents[1] / "public/examples"


def main() -> None:
    with TemporaryDirectory() as tmp, ZipFile(OUT / "cube-74.zip") as z:
        folder = Path(tmp)
        ref = Batch.model_validate_json(z.read("reference.json"))
        p = Profile.model_validate_json(z.read("profile.json"))
        tracker = Tracker.model_validate_json(z.read("tracker.json"))
        if {t.uid for t in ref.trials} != {"0", "60", "61", "62", "63", "64"}:
            raise ValueError("Unexpected camera references")
        batch = Batch.model_validate_json(z.read("batch.json"))
        for t in ref.trials + batch.trials:
            video = f"cube-{int(t.uid)}.mp4"
            if t.video != video:
                raise ValueError("Unexpected video path")
            (folder / video).write_bytes(z.read(video))
        pictures = ViewPictures()
        report = check_view(folder, ref, p, tracker, 2, samples=pictures)
        if (report.successes, report.carried, report.readable) != (5, 5, 6):
            raise ValueError("Recheck the camera findings")
        if [
            (s.box, s.dx, s.dy, s.moved_frames)
            for s in report.shifts
            if s.changed or s.error or s.moved_frames
        ] != [("jaw", 2, 0, {"0": 2})]:
            raise ValueError("Check the effect of moving the finger mark")
        for lang in ("zh", "en"):
            path = folder / f"cube-view-{lang}.html"
            write_view_report(path, ref, p, tracker, report, pictures, zh=lang == "zh")
            credits = "参考录像来源与许可" if lang == "zh" else "Recording credits and license"
            notice = (
                f'<p>SO-100 · sixpigs1 · RoboFAC · <a href="cube-sources.txt">{credits}</a></p>'
            )
            html = path.read_text(encoding="utf8").replace("</footer>", notice + "</footer>")
            (OUT / path.name).write_bytes(html.encode())
            print(path.name, len(html.encode()))

        result, ev = adaptive_screen(batch, p, folder, None, tracker, timing_frames=3)
        if (
            not ev.timing
            or not ev.tracks
            or result.records != Report.model_validate_json(z.read("report.json")).records
        ):
            raise ValueError("Timing checks changed the original review")
        alerts = ev.timing.alerts(ev.tracks)
        if {uid: d.delay_frames for uid, d in alerts.items()} != {
            "18": 1,
            "22": 2,
            "48": -3,
            "49": 3,
            "52": 3,
        }:
            raise ValueError("Recheck the timing example")
        dest = folder / "sync"
        export_review(result, dest, ev)
        clips = {uid: z.read(f"cube-{uid}.mp4") for uid in [*alerts, "27"]}
        page = embed_clips((dest / "review.html").read_text(encoding="utf8"), clips)
        credit = '<p>SO-100 · sixpigs1 · RoboFAC · <a href="cube-sources.txt" data-en="Recording credits and license">录像来源与许可</a></p>'
        raw = page.replace("</main>", credit + "</main>").encode()
        (OUT / "cube-timing.html").write_bytes(raw)
        print("cube-timing.html", len(raw))


if __name__ == "__main__":
    main()
