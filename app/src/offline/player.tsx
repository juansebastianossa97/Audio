import React, {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { AppState } from "react-native";
import {
  useAudioPlayer,
  useAudioPlayerStatus,
  setAudioModeAsync,
} from "expo-audio";
import { Manifest, positionAt } from "./model";
import {
  audioFile,
  getRecord,
  readManifest,
  savePosition,
  mutate,
} from "./storage";
type Playback = {
  id?: string;
  manifest?: Manifest;
  time: number;
  playing: boolean;
  error: string;
  open: (id: string) => Promise<void>;
  pause: () => Promise<void>;
  close: () => Promise<void>;
  resume: () => void;
  seek: (seconds: number) => Promise<void>;
  save: () => Promise<void>;
};
const Context = createContext<Playback | null>(null);
export const usePlayback = () => useContext(Context)!;
export function PlaybackProvider({ children }: { children: React.ReactNode }) {
  const player = useAudioPlayer(null, { updateInterval: 500 });
  const status = useAudioPlayerStatus(player);
  const [id, setId] = useState<string>();
  const [manifest, setManifest] = useState<Manifest>();
  const [error, setError] = useState("");
  const active = useRef<
    | {
        id: string;
        manifest: Manifest;
        ready: boolean;
        restoring: boolean;
        wantsPlayback: boolean;
        restore: number;
      }
    | undefined
  >(undefined);
  const lastSave = useRef(0),
    wasPlaying = useRef(false),
    opening = useRef(false);
  async function save() {
    const a = active.current;
    if (a?.ready)
      await savePosition(
        a.id,
        positionAt(
          a.manifest,
          player.currentTime,
          player.currentTime >= a.manifest.duration - 0.15
            ? "finished"
            : "in_progress",
        ),
      );
  }
  async function pause() {
    if (active.current) active.current.wantsPlayback = false;
    player.pause();
    await save();
  }
  async function close() {
    await pause();
    active.current = undefined;
    player.clearLockScreenControls();
    player.replace(null);
    setId(undefined);
    setManifest(undefined);
  }
  async function open(next: string) {
    if (opening.current) return;
    if (active.current?.id === next) {
      active.current.wantsPlayback = true;
      if (player.playing) return;
      const r = getRecord(next);
      if (r) await seek(r.position.seconds);
      player.play();
      return;
    }
    opening.current = true;
    try {
      await pause();
      const r = getRecord(next);
      if (!r || r.download !== "ready" || !audioFile(r).exists)
        throw new Error("Descarga primero este libro.");
      const m = await readManifest(r);
      const claimed = await mutate(next, (b) => ({
        ...b!,
        localVersion: b!.localVersion + 1,
        dirty: true,
      }));
      active.current = {
        id: next,
        manifest: m,
        ready: false,
        restoring: false,
        wantsPlayback: true,
        restore: claimed.position.seconds,
      };
      setId(next);
      setManifest(m);
      setError("");
      player.replace({ uri: audioFile(r).uri });
    } finally {
      opening.current = false;
    }
  }
  useEffect(() => {
    void setAudioModeAsync({
      playsInSilentMode: true,
      shouldPlayInBackground: true,
      interruptionMode: "doNotMix",
    }).catch((e) => setError(String(e)));
  }, []);
  useEffect(() => {
    const a = active.current;
    if (!a || !status.isLoaded || !player.isLoaded) return;
    if (!a.ready) {
      if (a.restoring) return;
      a.restoring = true;
      void player
        .seekTo(a.restore, 0, 0)
        .then(() => {
          if (active.current !== a) return;
          a.ready = true;
          player.setActiveForLockScreen(
            true,
            {
              title: a.manifest.title,
              artist: a.manifest.author || "AudioLibro",
            },
            { showSeekForward: true, showSeekBackward: true },
          );
          lastSave.current = Date.now();
          if (a.wantsPlayback) player.play();
        })
        .catch((e) => setError(String(e)));
      return;
    }
    if (
      (status.playing && Date.now() - lastSave.current >= 5000) ||
      (wasPlaying.current && !status.playing) ||
      status.didJustFinish
    ) {
      lastSave.current = Date.now();
      void save().catch((e) => setError(String(e)));
    }
    wasPlaying.current = status.playing;
  });
  useEffect(() => {
    const s = AppState.addEventListener("change", (state) => {
      if (state !== "active") void save().catch((e) => setError(String(e)));
    });
    return () => s.remove();
  });
  async function seek(seconds: number) {
    const a = active.current;
    if (!a?.ready) return;
    await player.seekTo(
      Math.max(0, Math.min(a.manifest.duration, seconds)),
      0,
      0,
    );
    await savePosition(a.id, positionAt(a.manifest, seconds));
  }
  return (
    <Context.Provider
      value={{
        id,
        manifest,
        time: status.currentTime || 0,
        playing: status.playing,
        error,
        open,
        pause,
        close,
        resume: () => {
          if (active.current) active.current.wantsPlayback = true;
          const r = id ? getRecord(id) : undefined;
          void (r ? seek(r.position.seconds) : Promise.resolve())
            .then(() => player.play())
            .catch((e) => setError(String(e)));
        },
        seek,
        save,
      }}
    >
      {children}
    </Context.Provider>
  );
}
