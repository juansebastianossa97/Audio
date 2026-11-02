import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { Page } from '../api';
import { Action } from './action';

type Track = { path: string; page: string; number: number; fragment: number };
type Bookmark = { path: string; seconds: number; autoplay?: boolean };
function TrackPlayer({ base, track, bookmark, storageKey, previous, next }: {
  base: string; track: Track; bookmark: Bookmark; storageKey: string; previous?: () => void; next?: () => void;
}) {
  const player = useAudioPlayer({ uri: track.path.startsWith('file:') ? track.path : `${base}/files/${track.path}` });
  const status = useAudioPlayerStatus(player);
  const [error, setError] = useState('');
  const restored = useRef(false);
  const finished = useRef(false);
  const latest = useRef({ seconds: bookmark.seconds, loaded: false });
  const save = useCallback(async (seconds: number) => {
    try { await AsyncStorage.setItem(storageKey, JSON.stringify({ path: track.path, page: track.page, seconds })); }
    catch(e) { setError(String(e)); }
  }, [storageKey, track.path, track.page]);
  useEffect(() => {
    setAudioModeAsync({ playsInSilentMode: true }).catch(e => setError(String(e)));
    const progress = latest.current;
    return () => { if (progress.loaded) void AsyncStorage.setItem(storageKey, JSON.stringify({ path: track.path, page: track.page, seconds: progress.seconds })).catch(() => {}); };
  }, [storageKey, track.path, track.page]);
  useEffect(() => {
    if (!status.isLoaded || restored.current) return;
    restored.current = true;
    player.seekTo(Math.min(bookmark.seconds, status.duration)).then(() => {
      latest.current.loaded = true;
      if (bookmark.autoplay) player.play();
    }).catch(e => setError(String(e)));
  }, [status.isLoaded, status.duration, bookmark.seconds, bookmark.autoplay, player]);
  useEffect(() => { if (latest.current.loaded) latest.current.seconds = status.currentTime; }, [status.currentTime]);
  useEffect(() => { const timer = setInterval(() => { if (latest.current.loaded) void save(latest.current.seconds); }, 3000); return () => clearInterval(timer); }, [save]);
  useEffect(() => {
    if (status.didJustFinish && !finished.current) { finished.current = true; next?.(); }
  }, [status.didJustFinish, next]);
  const seek = (offset: number) => { player.seekTo(Math.max(0, Math.min(status.duration, status.currentTime + offset))).catch(e => setError(String(e))); };
  return <View style={{ gap: 6 }}>
    <Text>{track.path.startsWith('file:') ? 'Libro descargado' : `Página ${track.number} · fragmento ${track.fragment + 1}`} · {Math.floor(status.currentTime)} / {Math.floor(status.duration)} s</Text>
    {!status.isLoaded && <Text>Cargando audio… Comprueba la conexión si tarda.</Text>}
    {!!error && <Text>{error}</Text>}
    <Action title={status.playing ? 'Pausar' : 'Reproducir'} disabled={!status.isLoaded} onPress={() => {
      if (status.playing) player.pause(); else { finished.current = false; if (status.currentTime >= status.duration) player.seekTo(0); player.play(); }
    }} />
    <View style={{ flexDirection: 'row', justifyContent: 'space-around' }}>
      <Action title="−15 s" disabled={!status.isLoaded} onPress={() => seek(-15)} />
      <Action title="+15 s" disabled={!status.isLoaded} onPress={() => seek(15)} />
    </View>
    <Action title="Fragmento anterior" disabled={!previous} onPress={() => previous?.()} />
    <Action title="Fragmento siguiente" disabled={!next} onPress={() => next?.()} />
  </View>;
}
export function Reader({ base, bookId, pages, localUri }: { base: string; bookId: string; pages: Page[]; localUri?: string }) {
  const tracks = localUri ? [{ path: localUri, page: bookId, number: 1, fragment: 0 }] : pages.flatMap(p => p.audio.map((path, fragment) => ({ path, page: p.id, number: p.position, fragment })));
  const [bookmark, setBookmark] = useState<Bookmark | null>(null);
  const [error, setError] = useState('');
  const key = `progress:${base}:${bookId}`;
  useEffect(() => {
    let active = true;
    AsyncStorage.getItem(key).then(value => { if (active) setBookmark(value ? JSON.parse(value) : { path: '', seconds: 0 }); })
      .catch(e => { if(active) { setError(String(e)); setBookmark({ path: '', seconds: 0 }); } });
    return () => { active = false; };
  }, [key]);
  if (!bookmark) return <Text>Cargando marcador…</Text>;
  if (!tracks.length) return <Text>Los audios aprobados aparecerán aquí. {error}</Text>;
  const index = Math.max(0, tracks.findIndex(t => t.path === bookmark.path));
  const current = tracks[index];
  const go = (i: number) => setBookmark({ path: tracks[i].path, seconds: 0, autoplay: true });
  return <TrackPlayer key={current.path} base={base} track={current} storageKey={key}
    bookmark={current.path === bookmark.path ? bookmark : { path: current.path, seconds: 0 }}
    previous={index > 0 ? () => go(index - 1) : undefined}
    next={index + 1 < tracks.length ? () => go(index + 1) : undefined} />;
}
