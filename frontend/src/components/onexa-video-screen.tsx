"use client";

import { useCallback, useEffect, useRef } from "react";

const VIDEO_PRESENTATION_MS = 6500;

/** Plays the source video at its native speed and framing for one short sequence. */
export function OnexaVideoScreen({ onComplete }: { onComplete: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const started = useRef(false);
  const completed = useRef(false);

  const finish = useCallback(() => {
    if (completed.current) return;
    completed.current = true;
    if (timer.current) clearTimeout(timer.current);
    video.current?.pause();
    onComplete();
  }, [onComplete]);

  const startPresentationTimer = useCallback(() => {
    if (started.current || completed.current) return;
    started.current = true;
    timer.current = setTimeout(finish, VIDEO_PRESENTATION_MS);
  }, [finish]);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    if (!completed.current) started.current = false;
  }, []);

  useEffect(() => {
    const element = video.current;
    if (!element) return;
    let mounted = true;
    void element.play().then(() => {
      if (mounted) startPresentationTimer();
    }).catch(() => {
      if (mounted) finish();
    });
    return () => { mounted = false; };
  }, [finish, startPresentationTimer]);

  return (
    <div className="onexa-video-screen" aria-hidden="true">
      <video
        ref={video}
        className="onexa-video-screen__frame"
        src="/onexa-signin-transition.mp4"
        autoPlay
        muted
        playsInline
        preload="auto"
        tabIndex={-1}
        onPlaying={startPresentationTimer}
        onLoadedMetadata={(event) => { void event.currentTarget.play().catch(finish); }}
        onEnded={finish}
        onError={finish}
      />
    </div>
  );
}
