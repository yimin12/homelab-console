// Video preview of the 文件 page (user request, 2026-11-07). The browser plays the file itself when it
// can. When it cannot decode it (MPEG-4 Part 2 / Xvid, HEVC in Chrome, ...) and the file lives on
// storage nas-media, which Jellyfin indexes, Jellyfin transcodes it (NVENC on media01) and the same
// <video> plays that as HLS through the dashboard backend (/api/media/hls, see app.py): the browser
// never talks to Jellyfin and never sees its key. Safari plays HLS itself; elsewhere hls.js, loaded
// only when needed so the main bundle does not grow.
//
// "Cannot decode" is detected by playing, not by canPlayType ("video/mp4" says "maybe" for any MP4):
// an error event, metadata without a picture (videoWidth 0: audio only), or no first frame in time.
import { useEffect, useRef, useState } from "react";
import type HlsType from "hls.js";

export const JELLYFIN_STORAGE = "nas-media";
const FIRST_FRAME_MS = 12000;

type Phase = "native" | "lookup" | "hls" | "unsupported" | "error";

// fit: inside the reader panel the video fills the panel's body instead of 78% of the window.
export function VideoPreview({ s, p, src, fit = false }: { s: string; p: string; src: string; fit?: boolean }) {
  const ref = useRef<HTMLVideoElement>(null);
  // mode drives the effects (each owns its part of the <video> for as long as its mode lasts); phase is
  // only what the user is told.
  const [mode, setMode] = useState<"native" | "jellyfin">("native");
  const [phase, setPhase] = useState<Phase>("native");
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState(true);

  // Native playback; on failure hand over to the fallback (or say why there is none).
  useEffect(() => {
    const v = ref.current;
    if (!v || mode !== "native") return;
    let done = false;
    const fail = () => {
      if (done) return;
      done = true;
      v.removeAttribute("src");
      v.load();
      if (s === JELLYFIN_STORAGE) setMode("jellyfin");
      setPhase(s === JELLYFIN_STORAGE ? "lookup" : "unsupported");
    };
    const onError = () => {
      const code = v.error?.code;
      // Network errors and aborts are not about the codec; anything else is.
      if (code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED || code === MediaError.MEDIA_ERR_DECODE) fail();
      else { done = true; setError("视频读取失败"); setPhase("error"); }
    };
    const onMeta = () => { if (v.videoWidth === 0) fail(); };
    const onData = () => { done = true; clearTimeout(timer); setWaiting(false); };
    // A slow NAS is not a codec problem: only give up waiting where there is something to fall back to.
    const timer = s === JELLYFIN_STORAGE ? window.setTimeout(() => { if (v.readyState < 2) fail(); }, FIRST_FRAME_MS) : 0;
    v.addEventListener("error", onError);
    v.addEventListener("loadedmetadata", onMeta);
    v.addEventListener("loadeddata", onData);
    v.src = src;
    return () => {
      clearTimeout(timer);
      v.removeEventListener("error", onError);
      v.removeEventListener("loadedmetadata", onMeta);
      v.removeEventListener("loadeddata", onData);
    };
  }, [mode, s, src]);

  // Fallback: find the Jellyfin item, then play its transcode.
  useEffect(() => {
    const v = ref.current;
    if (!v || mode !== "jellyfin") return;
    const ctl = new AbortController();
    let hls: HlsType | null = null;
    const failed = (msg: string) => { if (!ctl.signal.aborted) { setError(msg); setPhase("error"); } };
    (async () => {
      const r = await fetch(`/api/media/item?${new URLSearchParams({ s, p })}`, { signal: ctl.signal });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.id) return failed(j.error || `Jellyfin 查询失败（${r.status}）`);
      const url = `/api/media/hls/${j.id}/master.m3u8`;
      setWaiting(true);
      const onData = () => setWaiting(false);
      v.addEventListener("loadeddata", onData, { once: true, signal: ctl.signal });
      if (v.canPlayType("application/vnd.apple.mpegurl")) {
        v.addEventListener("error", () => failed("转码播放失败"), { signal: ctl.signal });
        v.src = url; // Safari, and Chrome since it plays HLS itself
      } else {
        const Hls = (await import("hls.js/light")).default;
        if (ctl.signal.aborted) return;
        if (!Hls.isSupported()) return failed("这个浏览器不能播放转码后的视频");
        // No worker: the page's CSP only allows scripts from 'self', and hls.js builds its worker from a blob.
        hls = new Hls({ enableWorker: false });
        hls.on(Hls.Events.ERROR, (_e, d) => { if (d.fatal) failed(`转码播放失败（${d.details}）`); });
        hls.loadSource(url);
        hls.attachMedia(v);
      }
      setPhase("hls");
      v.play().catch(() => {}); // muted autoplay rules may refuse; the controls are there
    })().catch((e) => { if (e?.name !== "AbortError") failed("连不上服务器"); });
    return () => {
      ctl.abort();
      if (hls) hls.destroy();
    };
  }, [mode, s, p]);

  // Stop downloading when the preview closes.
  useEffect(() => {
    const v = ref.current;
    return () => {
      if (!v) return;
      v.pause();
      v.removeAttribute("src");
      v.load();
    };
  }, []);

  const status =
    phase === "lookup" || (phase === "hls" && waiting) ? "浏览器不支持这个编码，正在用 Jellyfin 转码…"
      : phase === "unsupported" ? "浏览器不支持这个视频编码，可以下载后用本地播放器打开"
      : phase === "error" ? error
      : phase === "native" && waiting ? "读取中…" : "";
  const showVideo = phase === "native" || phase === "hls";
  return (
    <div className={`flex w-full flex-col items-center gap-2 ${fit ? "h-full justify-center p-2" : ""}`}>
      <video ref={ref} controls playsInline aria-label={p.split("/").pop()}
        className={`${fit ? "min-h-0 flex-1" : "max-h-[78vh]"} max-w-full rounded-lg ${showVideo ? "" : "hidden"}`} />
      {status && <p role="status" className={`text-[12px] ${phase === "error" || phase === "unsupported" ? "text-amber" : "text-faint"}`}>{status}</p>}
    </div>
  );
}
