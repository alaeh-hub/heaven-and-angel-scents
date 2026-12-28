import { useEffect, useRef, useState } from 'react';

// The hero animation, pre-rendered at top quality (npm run render:hero), so no device draws it live.
export const HERO_STILL = '/static/img/scene/hero-still.webp';
const SMALL = '/static/video/hero-1080.mp4';
const LARGE = '/static/video/hero-1440.mp4';
/** Screen pixels across the scene above which the larger file is worth its size. */
const LARGE_FROM_PX = 1300; // phones (about 1200) take the smaller file
/** Fastest the film runs to catch up with the scroll. */
const MAX_RATE = 6;

/**
 * Plays once and holds its last frame. `progress` (0..1, anything with .get())
 * only hurries it on: scrolling ahead speeds it up and never rewinds it.
 * Where the video cannot play (blocked autoplay, load error) the finished still shows.
 */
export default function HeroFilm({ progress, onReady }) {
  const ref = useRef(null);
  const [failed, setFailed] = useState(false);
  const [src] = useState(() => {
    const across = Math.min(window.innerWidth, window.innerHeight) * (window.devicePixelRatio || 1);
    return across > LARGE_FROM_PX ? LARGE : SMALL;
  });

  useEffect(() => {
    const video = ref.current;
    if (!video) return undefined;
    video.muted = true; // React does not set the attribute, and autoplay needs it
    let gone = false;
    video.play().catch(() => { if (!gone) setFailed(true); });
    let frame = 0;
    const tick = () => {
      if (video.ended) return;
      frame = requestAnimationFrame(tick);
      const gap = progress.get() * (video.duration || 0) - video.currentTime;
      const rate = Math.min(MAX_RATE, 1 + Math.max(0, Math.round(gap * 4) / 2));
      if (video.playbackRate !== rate) video.playbackRate = rate;
    };
    tick();
    return () => {
      gone = true;
      cancelAnimationFrame(frame);
    };
  }, [progress, failed]);

  if (failed) return <img className="hero-film" src={HERO_STILL} alt="" onLoad={onReady} />;
  return (
    <video
      ref={ref}
      className="hero-film"
      src={src}
      muted
      playsInline
      preload="auto"
      disablePictureInPicture
      onPlaying={onReady}
      onError={() => setFailed(true)}
    />
  );
}
