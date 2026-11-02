import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, Text, View } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { Book, request } from '../api';
import { Action } from './action';
import { Reader } from './reader';

type Saved = { id: string; title: string; filename: string; date: string };
type Export = { id: string; status: string; path: string; error: string | null; size: number };
const storage = 'audiolibro-downloads-v1';
export function Downloads({ base, book }: { base: string; book?: Book | null }) {
  const [saved, setSaved] = useState<Saved[]>([]);
  const [playing, setPlaying] = useState<string | null>(null);
  const [job, setJob] = useState<Export | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const transfer = useRef<AbortController | null>(null);
  useEffect(() => {
    AsyncStorage.getItem(storage).then(value => setSaved(value ? JSON.parse(value) : []))
      .catch(e => setError(String(e))).finally(() => setLoading(false));
    return () => transfer.current?.abort();
  }, []);
  useEffect(() => {
    if (job?.status !== 'processing') return;
    let active = true;
    const timer = setInterval(() => {
      request<Export>(base, `/exports/${job.id}`).then(value => { if (active) { setJob(value); setError(''); } })
        .catch(e => { if (active) { setError(String(e)); setJob(null); } });
    }, 2000);
    return () => { active = false; clearInterval(timer); };
  }, [base, job?.id, job?.status]);
  async function run(fn: () => Promise<void>) {
    setBusy(true); setError('');
    try { await fn(); } catch(e) { setError(String(e)); } finally { setBusy(false); }
  }
  async function download() {
    if (!job || !book) return;
    const name = `${book.title.replace(/[^\p{L}\p{N} -]/gu, '').slice(0, 70) || 'AudioLibro'}-${job.id.slice(0, 12)}.m4a`;
    const file = new File(Paths.document, name);
    const partial = new File(Paths.document, `${job.id}.part`);
    const controller = new AbortController(); transfer.current = controller;
    try {
      setMessage('Descargando… Mantén la app abierta.');
      if (!file.exists || file.size !== job.size) {
        await File.downloadFileAsync(`${base}/files/${job.path}`, partial, {
          idempotent: true, signal: controller.signal,
          onProgress: p => setMessage(p.totalBytes > 0 ? `Descargando ${Math.round(p.bytesWritten / p.totalBytes * 100)} %` : 'Descargando…'),
        });
        if (partial.size !== job.size) throw new Error('Descarga incompleta. Vuelve a intentarlo.');
        if (file.exists) file.delete();
        partial.move(file);
      }
      const next = [{ id: job.id, title: book.title, filename: name, date: new Date().toISOString() }, ...saved.filter(s => s.id !== job.id)];
      await AsyncStorage.setItem(storage, JSON.stringify(next)); setSaved(next);
      setMessage('Descargado. Ya puedes apagar el Mac. Usa Guardar en Archivos para escucharlo fuera de Expo Go.');
    } finally {
      if (partial.exists) partial.delete();
      transfer.current = null;
    }
  }
  return <View style={{ padding: 16, gap: 12, backgroundColor: 'white', borderRadius: 16 }}>
    <Text style={{ fontSize: 20, fontWeight: '600' }}>{book ? 'Llevar el libro en el iPhone' : 'Descargas · sin conexión'}</Text>
    {book && <>
      <Text>Prepara un M4A con todas las páginas aprobadas y con audio listo. Después descárgalo.</Text>
      <Action title="1. Preparar archivo del libro completo" disabled={busy || job?.status === 'processing'} onPress={() => { void run(async () => {
        setMessage(''); setJob(await request<Export>(base, `/books/${book.id}/export`, 'POST'));
      }); }} />
      {job?.status === 'processing' && <Text>Preparando M4A en el Mac… Si sales, vuelve a pulsar Preparar para recuperar el estado.</Text>}
      {job?.status === 'error' && <Text>{job.error} Vuelve a pulsar Preparar para reintentar.</Text>}
      {job?.status === 'ready' && <Action title={`2. Descargar al iPhone (${(job.size / 1048576).toFixed(1)} MB)`} disabled={busy || loading} onPress={() => { void run(download); }} />}
    </>}
    {(busy || loading || job?.status === 'processing') && <ActivityIndicator />}
    {!!message && <Text>{message}</Text>}{!!error && <Text selectable style={{ color: '#a22222' }}>{error}</Text>}
    {busy && job?.status === 'ready' && <Action title="Cancelar descarga" onPress={() => transfer.current?.abort()} />}
    {!loading && !saved.length && <Text>Aún no hay audiolibros descargados.</Text>}
    {saved.map(item => {
      const file = new File(Paths.document, item.filename);
      return <View key={item.id} style={{ gap: 6, borderTopWidth: 1, borderColor: '#ddd', paddingTop: 12 }}>
        <Text style={{ fontWeight: '600' }}>{item.title}</Text><Text>Copia del {new Date(item.date).toLocaleDateString()} · {file.exists ? 'Disponible sin Wi-Fi' : 'Archivo ausente: vuelve a descargarlo'}</Text>
        <Action title={playing === item.id ? 'Cerrar reproductor' : 'Escuchar descarga'} disabled={busy || !file.exists} onPress={() => setPlaying(playing === item.id ? null : item.id)} />
        {playing === item.id && file.exists && <Reader key={item.id} base="" bookId={item.id} pages={[]} localUri={file.uri} />}
        <Action title="Guardar en Archivos / compartir M4A" disabled={busy || !file.exists} onPress={() => { void run(async () => {
          if (!await Sharing.isAvailableAsync()) throw new Error('Compartir no está disponible en este dispositivo.');
          await Sharing.shareAsync(file.uri, { mimeType: 'audio/mp4', UTI: 'public.mpeg-4-audio', dialogTitle: item.title });
        }); }} />
        <Action title="Eliminar descarga del iPhone" disabled={busy} onPress={() => Alert.alert('Eliminar descarga', 'El audio del Mac y las copias guardadas en Archivos se conservan.', [
          { text: 'Cancelar' }, { text: 'Eliminar', style: 'destructive', onPress: () => { void run(async () => {
            setPlaying(null); const next = saved.filter(s => s.id !== item.id);
            await AsyncStorage.setItem(storage, JSON.stringify(next)); setSaved(next); if (file.exists) file.delete();
          }); } },
        ])} />
      </View>;
    })}
  </View>;
}
