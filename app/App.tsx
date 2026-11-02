import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Alert, Image, KeyboardAvoidingView, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Picker from 'expo-image-picker';
import * as DocumentPicker from 'expo-document-picker';
import { File, Paths } from 'expo-file-system';
import { randomUUID } from 'expo-crypto';
import { Book, Page, request } from './src/api';
import { Action } from './src/components/action';
import { Downloads } from './src/components/downloads';
import { Reader } from './src/components/reader';

type Capture = { id: string; uri: string; split: boolean };
const labels: Record<string, string> = { pending: 'Pendiente', processing: 'Procesando', text_ready: 'Texto listo', audio_ready: 'Audio listo', error: 'Error' };
export default function App() {
  const [offline, setOffline] = useState(false);
  const [base, setBase] = useState(''); const [url, setUrl] = useState('http://192.168.1.10:8000');
  const [settings, setSettings] = useState(false); const [books, setBooks] = useState<Book[]>([]);
  const [book, setBook] = useState<Book | null>(null); const [pages, setPages] = useState<Page[]>([]);
  const [title, setTitle] = useState(''); const [author, setAuthor] = useState('');
  const [busy, setBusy] = useState(false); const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const [preview, setPreview] = useState<Capture | null>(null); const [drafts, setDrafts] = useState<Capture[]>([]);
  const [editing, setEditing] = useState<Page | null>(null); const [text, setText] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const draftKey = `drafts:${base}:${book?.id}`;
  async function refresh() {
    if (book) setPages(await request<Page[]>(base, `/books/${book.id}/pages`));
    else setBooks(await request<Book[]>(base, '/books'));
  }
  async function run(fn: () => Promise<void>) {
    setBusy(true); setError('');
    try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }
  useEffect(() => { AsyncStorage.getItem('server').then(v => { if (v) { setBase(v); setUrl(v); } else setSettings(true); }).catch(e => setError(String(e))).finally(() => setLoading(false)); }, []);
  useEffect(() => {
    if (!base || offline) return;
    let active = true;
    setLoading(true);
    const load = async () => { try {
      if (book) { const data = await request<Page[]>(base, `/books/${book.id}/pages`); if (active) setPages(data); }
      else { const data = await request<Book[]>(base, '/books'); if (active) setBooks(data); }
    } catch(e) { if (active) setError(String(e)); } finally { if(active) setLoading(false); } };
    load(); const timer = setInterval(load, 2500);
    return () => { active = false; clearInterval(timer); };
  }, [base, book?.id, offline]);
  useEffect(() => { setDrafts([]); setSelected([]); if (book) AsyncStorage.getItem(draftKey).then(v => setDrafts(v ? JSON.parse(v) : [])).catch(e => setError(String(e))); }, [draftKey]);
  async function persist(next: Capture[]) { await AsyncStorage.setItem(draftKey, JSON.stringify(next)); setDrafts(next); }
  async function pick(camera: boolean) {
    if (camera && !(await Picker.requestCameraPermissionsAsync()).granted) throw new Error('Permite acceso a la cámara en Ajustes del iPhone.');
    const options: Picker.ImagePickerOptions = { mediaTypes: ['images'], allowsEditing: true, quality: 0.9 };
    const result = camera ? await Picker.launchCameraAsync(options) : await Picker.launchImageLibraryAsync(options);
    if (!result.canceled) setPreview({ id: randomUUID(), uri: result.assets[0].uri, split: false });
  }
  async function importPdf() {
    const result = await DocumentPicker.getDocumentAsync({ type: 'application/pdf', copyToCacheDirectory: true });
    if (result.canceled) return;
    const asset = result.assets[0];
    if (asset.size && asset.size > 50 * 1024 * 1024) throw new Error('El PDF supera 50 MB.');
    const form = new FormData();
    form.append('file', { uri: asset.uri, name: asset.name, type: 'application/pdf' } as any);
    await request(base, `/books/${book!.id}/pdf`, 'POST', form, 120000);
    await refresh();
  }
  async function reorder(id: string, direction: number) {
    const ids = pages.map(p => p.id); const from = ids.indexOf(id), to = from + direction;
    if (to < 0 || to >= ids.length) return;
    [ids[from], ids[to]] = [ids[to], ids[from]];
    await request(base, `/books/${book!.id}/order`, 'PUT', { ids }); await refresh();
  }
  const action = (name: string, fn: () => Promise<void>, disabled = false) => <Action title={name} disabled={busy || disabled} onPress={() => { void run(fn); }} />;
  return <SafeAreaProvider><SafeAreaView style={s.root}><KeyboardAvoidingView style={{ flex: 1 }} behavior="padding"><ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={s.content}>
    <Text style={s.heading}>AudioLibro</Text>
    <Action title={offline ? 'Volver a la biblioteca del Mac' : 'Descargas · escuchar sin conexión'} onPress={() => { setOffline(!offline); setError(''); setLoading(false); }} />
    {!!error && <View style={s.card}><Text selectable style={{ color: '#a22222' }}>{error}</Text>{action('Reintentar conexión', refresh)}</View>}
    {(busy || loading) && <ActivityIndicator accessibilityLabel="Procesando" />}
    {offline ? <Downloads base={base} /> : settings ? <View style={s.card}>
      <Text style={s.title}>Conexión con tu Mac</Text><Text>Misma red Wi-Fi. Incluye http:// y el puerto 8000.</Text>
      <TextInput style={s.input} value={url} onChangeText={setUrl} autoCapitalize="none" autoCorrect={false} keyboardType="url" accessibilityLabel="Dirección del backend" />
      {action('Guardar y comprobar', async () => {
        const value = url.trim().replace(/\/+$/, ''); if (!/^http:\/\/[^/]+:\d+$/.test(value)) throw new Error('Ejemplo: http://192.168.1.10:8000');
        const health = await request<{ ocr_spanish: boolean; say: boolean }>(value, '/health');
        await AsyncStorage.setItem('server', value); setBase(value); setBook(null); setSettings(false);
        if (!health.ocr_spanish || !health.say) setError('Conectado, pero falta Tesseract en español o say en el Mac. Consulta README.');
      })}
      {!!base && <Action title="Volver" onPress={() => setSettings(false)} />}
    </View> : editing ? <View style={s.card}>
      <Text style={s.title}>Revisar página {editing.position}</Text>
      {!!editing.image && <Image source={{ uri: `${base}/files/${editing.image}` }} style={s.photo} resizeMode="contain" />}
      <Text>Corrige el texto y apruébalo antes de generar voz.</Text>
      <TextInput multiline style={[s.input, { minHeight: 240, textAlignVertical: 'top' }]} value={text} onChangeText={setText} accessibilityLabel="Texto reconocido" />
      {action('Guardar borrador', async () => { await request(base, `/pages/${editing.id}/text`, 'PUT', { text, approved: false }); setEditing(null); await refresh(); })}
      {action('Guardar y aprobar texto', async () => { await request(base, `/pages/${editing.id}/text`, 'PUT', { text, approved: true }); setEditing(null); await refresh(); })}
      <Action title="Cancelar cambios" onPress={() => setEditing(null)} />
    </View> : !book ? <>
      <Action title="Ajustes" onPress={() => setSettings(true)} />
      <View style={s.card}><Text style={s.title}>Nuevo libro</Text>
        <TextInput style={s.input} placeholder="Título" value={title} onChangeText={setTitle} />
        <TextInput style={s.input} placeholder="Autor (opcional)" value={author} onChangeText={setAuthor} />
        {action('Crear libro', async () => { const b = await request<Book>(base, '/books', 'POST', { title, author }); setTitle(''); setAuthor(''); setPages([]); setBook(b); }, !title.trim() || !base)}
      </View>
      {!loading && !books.length && <Text>Aún no tienes libros. Crea el primero.</Text>}
      {books.map(b => <View style={s.card} key={b.id}><Text style={s.title}>{b.title}</Text><Text>{b.author}</Text><Action title="Abrir libro" onPress={() => { setPages([]); setBook(b); }} /></View>)}
    </> : <>
      <Action title="Volver a biblioteca" disabled={busy} onPress={() => { setBook(null); setPreview(null); }} />
      <Text style={s.title}>{book.title}</Text><Text>{book.author}</Text>
      <Downloads key={book.id} base={base} book={book} />
      <View style={s.card}><Text style={s.title}>Escuchar</Text><Reader key={`${base}:${book.id}`} base={base} bookId={book.id} pages={pages} /></View>
      <View style={s.card}><Text style={s.title}>Agregar páginas</Text>
        {action('Importar PDF desde Archivos', importPdf)}
        <Text>PDF con texto o escaneado · máximo 50 MB / 300 páginas. Después revisa y aprueba el texto.</Text>
        {action('Tomar foto', () => pick(true))}{action('Elegir foto y recortar', () => pick(false))}
        {preview && <><Image source={{ uri: preview.uri }} style={s.photo} resizeMode="contain" />
          <Text>{preview.split ? 'Dos páginas: izquierda y luego derecha. Centra el pliegue.' : 'Una página'}</Text>
          <Action title={preview.split ? 'Cambiar a una página' : 'La foto contiene dos páginas'} onPress={() => setPreview({ ...preview, split: !preview.split })} />
          {action('Agregar a la lista', async () => { const dest = new File(Paths.document, `${preview.id}.jpg`); new File(preview.uri).copy(dest); await persist([...drafts, { ...preview, uri: dest.uri }]); setPreview(null); })}
          {action('Volver a tomar', () => pick(true))}<Action title="Descartar foto" onPress={() => setPreview(null)} />
        </>}
      </View>
      {drafts.map((d, i) => <View style={s.card} key={d.id}><Text>Pendiente de envío {i + 1} · {d.split ? '2 páginas' : '1 página'}</Text><Image source={{ uri: d.uri }} style={{ height: 100 }} resizeMode="contain" />
        {action('Subir en la lista', async () => { const next = [...drafts]; [next[i - 1], next[i]] = [next[i], next[i - 1]]; await persist(next); }, i === 0)}
        {action('Eliminar captura', async () => { await persist(drafts.filter(x => x.id !== d.id)); })}
      </View>)}
      {action('Enviar fotos al Mac', async () => {
        let remaining = [...drafts];
        for (const d of drafts) { const form = new FormData(); form.append('file', { uri: d.uri, name: 'page.jpg', type: 'image/jpeg' } as any); form.append('split', String(d.split)); form.append('capture_id', d.id);
          await request(base, `/books/${book.id}/pages`, 'POST', form); remaining = remaining.filter(x => x.id !== d.id); await persist(remaining); }
        await refresh();
      }, !drafts.length)}
      {action('Reconocer páginas pendientes', async () => { for (const p of pages.filter(p => p.status === 'pending')) await request(base, `/pages/${p.id}/ocr`, 'POST'); await refresh(); }, !pages.some(p => p.status === 'pending'))}
      {action(`Generar audio de seleccionadas (${selected.length})`, async () => { for (const p of pages.filter(p => selected.includes(p.id))) await request(base, `/pages/${p.id}/audio`, 'POST'); await refresh(); }, !selected.length || pages.some(p => selected.includes(p.id) && (!p.approved || p.status === 'processing')))}
      {!loading && !pages.length && <Text>Agrega tus primeras fotos arriba.</Text>}
      {pages.map((p, i) => <View style={s.card} key={p.id}>
        <Text style={s.title}>Página {p.position} · {labels[p.status]}</Text><Text>{p.side} · {p.approved ? 'Texto aprobado' : 'Sin aprobar'}</Text>
        {!!p.image && <Image source={{ uri: `${base}/files/${p.image}` }} style={{ height: 120 }} resizeMode="contain" />}
        {!!p.error && <Text selectable style={{ color: '#a22222' }}>{p.error}</Text>}
        {p.status === 'processing' && <ActivityIndicator />}
        {action('↑ Subir página', () => reorder(p.id, -1), i === 0)}{action('↓ Bajar página', () => reorder(p.id, 1), i === pages.length - 1)}
        {action(p.text ? 'Repetir OCR (reemplaza texto)' : 'Reconocer texto / reintentar', async () => {
          if (p.text) { Alert.alert('Reemplazar texto', 'Se perderán las correcciones y la aprobación.', [{ text: 'Cancelar' }, { text: 'Reconocer', onPress: () => { void run(async () => { await request(base, `/pages/${p.id}/ocr`, 'POST'); await refresh(); }); } }]); }
          else { await request(base, `/pages/${p.id}/ocr`, 'POST'); await refresh(); }
        }, p.status === 'processing')}
        <Action title="Revisar / escribir texto" disabled={busy || p.status === 'processing'} onPress={() => { setEditing(p); setText(p.text); }} />
        {action('Generar / reintentar audio', async () => { await request(base, `/pages/${p.id}/audio`, 'POST'); await refresh(); }, !p.approved || p.status === 'processing')}
        <Action title={selected.includes(p.id) ? 'Quitar de selección' : 'Seleccionar para audio'} disabled={!p.approved || busy} onPress={() => setSelected(selected.includes(p.id) ? selected.filter(id => id !== p.id) : [...selected, p.id])} />
        <Action title="Eliminar página" disabled={busy || p.status === 'processing'} onPress={() => Alert.alert('Eliminar página', 'Se quitará del libro.', [{ text: 'Cancelar' }, { text: 'Eliminar', style: 'destructive', onPress: () => { void run(async () => { await request(base, `/pages/${p.id}`, 'DELETE'); setSelected(selected.filter(id => id !== p.id)); await refresh(); }); } }])} />
      </View>)}
    </>}
  </ScrollView></KeyboardAvoidingView></SafeAreaView></SafeAreaProvider>;
}
const s = StyleSheet.create({ root: { flex: 1, backgroundColor: '#f4f3ef' }, content: { padding: 20, gap: 16, paddingBottom: 50 }, heading: { fontSize: 32, fontWeight: '700', color: '#243d36' }, title: { fontSize: 20, fontWeight: '600' }, card: { padding: 16, gap: 12, borderRadius: 16, backgroundColor: 'white' }, input: { borderWidth: 1, borderColor: '#c4c9c6', borderRadius: 8, padding: 12, fontSize: 17 }, photo: { height: 300, width: '100%' } });
