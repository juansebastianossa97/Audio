import AsyncStorage from "@react-native-async-storage/async-storage";
import { Directory, File, Paths } from "expo-file-system";
import { LocalBook, Manifest, Position, validateManifest } from "./model";
const prefix = "audiolibro-offline-v2:";
export const directory = () =>
  new Directory(Paths.document, "audiolibro-offline");
export const audioFile = (record: LocalBook) =>
  new File(directory(), record.filename);
export const manifestFile = (record: LocalBook) =>
  new File(directory(), record.manifestFilename);
let queue: Promise<unknown> = Promise.resolve();
let current: LocalBook[] = [];
const listeners = new Set<() => void>();
const cache = new Map<string, Manifest>();
export function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
export const snapshot = () => current;
export const getRecord = (id: string) => current.find((b) => b.id === id);
export function mutate(
  id: string,
  fn: (book: LocalBook | undefined) => LocalBook,
): Promise<LocalBook> {
  const task = queue
    .catch(() => {})
    .then(async () => {
      const before = getRecord(id);
      const after = fn(before);
      if (before === after) return after;
      await AsyncStorage.setItem(prefix + id, JSON.stringify(after));
      current = [after, ...current.filter((b) => b.id !== id)];
      listeners.forEach((fn) => fn());
      return after;
    });
  queue = task;
  return task;
}
export async function hydrate() {
  directory().create({ idempotent: true, intermediates: true });
  const keys = (await AsyncStorage.getAllKeys()).filter((k) =>
    k.startsWith(prefix),
  );
  const values = await AsyncStorage.multiGet(keys);
  current = values.flatMap(([, value]) => {
    try {
      return value ? [JSON.parse(value) as LocalBook] : [];
    } catch {
      return [];
    }
  });
  for (const record of [...current]) {
    if (record.download === "downloading" || record.download === "verifying") {
      const partial = new File(directory(), record.id + ".part");
      if (partial.exists) partial.delete();
      await mutate(record.id, (b) => ({
        ...b!,
        download: "error",
        error: "La descarga se interrumpió. Puedes reintentar.",
      }));
    } else if (
      record.download === "ready" &&
      (!audioFile(record).exists ||
        audioFile(record).size !== record.size ||
        !manifestFile(record).exists)
    ) {
      await mutate(record.id, (b) => ({
        ...b!,
        download: "error",
        error: "Falta un archivo de la descarga. Vuelve a descargarlo.",
      }));
    }
  }
  listeners.forEach((fn) => fn());
}
export async function readManifest(record: LocalBook) {
  if (cache.has(record.id)) return cache.get(record.id)!;
  const m = validateManifest(JSON.parse(await manifestFile(record).text()));
  if (m.narration_id !== record.narrationId || m.server_id !== record.serverId)
    throw new Error("El manifiesto no pertenece a esta descarga.");
  cache.set(record.id, m);
  return m;
}
export function writeManifest(record: LocalBook, m: Manifest) {
  const destination = manifestFile(record),
    temp = new File(directory(), record.manifestFilename + ".tmp");
  temp.write(JSON.stringify(m));
  if (destination.exists) destination.delete();
  temp.move(destination);
  cache.set(record.id, m);
}
export async function savePosition(id: string, position: Position) {
  return mutate(id, (b) => {
    if (!b) throw new Error("No se encontró el libro local.");
    if (
      Math.abs(b.position.seconds - position.seconds) < 0.02 &&
      b.position.state === position.state
    )
      return b;
    return { ...b, position, dirty: true, localVersion: b.localVersion + 1 };
  });
}
export async function removeDownload(id: string) {
  const record = getRecord(id);
  if (!record) return;
  if (audioFile(record).exists) audioFile(record).delete();
  await mutate(id, (b) => ({
    ...b!,
    download: "removed",
    fraction: 0,
    error: undefined,
  }));
}
export const flushStorage = () => queue;
