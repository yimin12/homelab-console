// hls.js ships no types for its "light" build (no subtitles, alternate audio or DRM: the 文件 page's
// transcoded previews need none). Same API as the full build.
declare module "hls.js/light" {
  import Hls from "hls.js";
  export default Hls;
}
