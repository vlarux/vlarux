import sample from "../data/so100.json";

interface RecordedEpisode {
  cameras: { camera_key: string; proxy_video_id: string }[];
  success: boolean;
}

interface Recording {
  report: {
    pairs: {
      pair_id: string;
      seed: number;
      fps: number;
      frame_count: number;
      first_divergence_frame: number;
      episode_a: RecordedEpisode;
      episode_b: RecordedEpisode;
    }[];
  };
  videos_b64: Record<string, string>;
}

export const reportUrl = "/demos/vlarux_so100_demo.html";
export const evidenceUrl = (frame: number, camera: string) =>
  reportUrl + "#pair=pair_0000&f=" + frame + "&cam=" + encodeURIComponent(camera);

export async function openExperiment(signal: AbortSignal) {
  const response = await fetch(reportUrl, { signal });
  if (!response.ok) throw Error("SO100 HTTP " + response.status);
  const html = await response.text();
  const tag = "window.__VLARUX_BUNDLE__=";
  const start = html.indexOf(tag);
  const end = html.indexOf(";</script>", start);
  if (start < 0 || end < 0) throw Error("Missing SO100 payload");
  const data: Recording = JSON.parse(html.slice(start + tag.length, end));
  const pair = data.report.pairs.find(p => p.seed === 1001);
  if (!pair || pair.pair_id !== "pair_0000" || pair.first_divergence_frame !== sample.pin ||
    pair.episode_a.success !== true || pair.episode_b.success !== false || pair.fps !== 25 ||
    pair.frame_count !== sample.differences.length) throw Error("SO100 example and report differ");
  const urls: string[] = [];
  signal.addEventListener("abort", () => urls.forEach(url => URL.revokeObjectURL(url)), {once:true});
  function video(ep: RecordedEpisode, name: string) {
    const id = ep.cameras.find(c => c.camera_key === name)?.proxy_video_id;
    if (!id || !data.videos_b64[id]) throw Error("Missing SO100 camera " + name);
    const bytes = Uint8Array.from(atob(data.videos_b64[id]), c => c.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], {type: "video/mp4"}));
    urls.push(url);
    return url;
  }
  const clips = (name:string) => [video(pair.episode_a, name), video(pair.episode_b, name)];
  return { front: clips("front"), wrist: clips("wrist"), fps: pair.fps };
}
