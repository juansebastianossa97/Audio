import AsyncStorage from "@react-native-async-storage/async-storage";
import { randomUUID } from "expo-crypto";
import { File } from "expo-file-system";
import { request } from "../api";
import {
  acknowledge,
  checkFile,
  LocalBook,
  Manifest,
  recordId,
  Remote,
  remotePosition,
  SyncResult,
  validateManifest,
} from "./model";
import {
  audioFile,
  directory,
  getRecord,
  mutate,
  readManifest,
  snapshot,
  writeManifest,
} from "./storage";
export type RemoteBook = {
  id: string;
  title: string;
  author: string;
  page_count: number;
  narration_status: string | null;
  listening: {
    state: string;
    percent: number | null;
    page_number: number | null;
  };
};
export type Server = { base: string; id: string; books: RemoteBook[] };
export async function connect(base: string): Promise<Server> {
  const clean = base.trim().replace(/\/+$/, "");
  const parsed = new URL(clean);
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== "/"
  )
    throw new Error(
      "Escribe la dirección del Mac, por ejemplo http://192.168.1.20:8001",
    );
  const identity = await request<{ server_id: string; protocol: number }>(
    clean,
    "/offline/identity",
    "GET",
    undefined,
    5000,
  );
  if (identity.protocol !== 1)
    throw new Error("Actualiza AudioLibro en el Mac.");
  const books = await request<RemoteBook[]>(
    clean,
    "/reading/books",
    "GET",
    undefined,
    5000,
  );
  await AsyncStorage.setItem("server", clean);
  const server = { base: clean, id: identity.server_id, books };
  await AsyncStorage.setItem(
    "audiolibro-offline-server",
    JSON.stringify(server),
  );
  return server;
}
const transfers = new Map<string, AbortController>();
export const cancelDownload = (id: string) => transfers.get(id)?.abort();
export async function download(
  server: Server,
  bookId: string,
  narrationId?: string,
) {
  const operation = server.id + ":" + bookId + ":" + (narrationId || "active");
  if (transfers.has(operation)) return;
  const controller = new AbortController();
  transfers.set(operation, controller);
  let id: string | undefined, partial: File | undefined;
  try {
    let pkg: {
      status: string;
      manifest?: Manifest;
      sync?: Remote;
      error?: string;
    } = { status: "processing" };
    const deadline = Date.now() + 10 * 60 * 1000;
    while (pkg.status === "processing") {
      if (controller.signal.aborted) throw new Error("Descarga cancelada.");
      pkg = await request(
        server.base,
        `/offline/books/${bookId}/package`,
        "POST",
        { narration_id: narrationId },
        30000,
      );
      if (pkg.status === "processing") {
        if (Date.now() > deadline)
          throw new Error(
            "El Mac sigue preparando el archivo. Reintenta en unos minutos.",
          );
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    if (pkg.status !== "ready" || !pkg.manifest || !pkg.sync)
      throw new Error(
        pkg.error || "El libro todavía no está listo para descargar.",
      );
    const manifest = validateManifest(pkg.manifest);
    if (manifest.server_id !== server.id)
      throw new Error(
        "La dirección ahora corresponde a otra biblioteca. Conéctala de nuevo.",
      );
    id = recordId(manifest);
    if (transfers.has(id)) return;
    transfers.set(id, controller);
    const existing = getRecord(id);
    if (existing?.download === "ready" && audioFile(existing).exists) {
      checkFile(
        audioFile(existing).size,
        audioFile(existing).md5,
        manifest.audio,
      );
      return;
    }
    const record: LocalBook = existing ?? {
      id,
      serverId: server.id,
      bookId,
      narrationId: manifest.narration_id,
      title: manifest.title,
      author: manifest.author,
      filename: id + ".m4a",
      manifestFilename: id + ".json",
      duration: manifest.duration,
      size: manifest.audio.size,
      md5: manifest.audio.md5,
      download: "downloading",
      fraction: 0,
      position: remotePosition(manifest, pkg.sync),
      localVersion: 0,
      serverRevision: pkg.sync.revision,
      dirty: false,
    };
    writeManifest(record, manifest);
    await mutate(id, (b) => ({
      ...(b ?? record),
      download: "downloading",
      fraction: 0,
      error: undefined,
    }));
    partial = new File(directory(), id + ".part");
    if (partial.exists) partial.delete();
    let last = 0;
    await File.downloadFileAsync(server.base + manifest.audio.url, partial, {
      idempotent: true,
      signal: controller.signal,
      onProgress: (p) => {
        if (Date.now() - last < 800) return;
        last = Date.now();
        void mutate(record.id, (b) => ({
          ...b!,
          fraction: Math.min(0.99, p.bytesWritten / manifest.audio.size),
        })).catch(() => {});
      },
    });
    await mutate(id, (b) => ({ ...b!, download: "verifying", fraction: 1 }));
    checkFile(partial.size, partial.md5, manifest.audio);
    const destination = audioFile(record);
    if (destination.exists) destination.delete();
    partial.move(destination);
    partial = undefined;
    await mutate(id, (b) => ({
      ...b!,
      download: "ready",
      fraction: 1,
      error: undefined,
    }));
  } catch (error) {
    if (id && getRecord(id))
      await mutate(id, (b) => ({
        ...b!,
        download: "error",
        error: String(error),
      }));
    throw error;
  } finally {
    if (partial?.exists) partial.delete();
    transfers.delete(operation);
    if (id && transfers.get(id) === controller) transfers.delete(id);
  }
}
let syncRunning = false;
let devicePromise: Promise<string> | null = null;
function device() {
  return (devicePromise ??= (async () => {
    const saved = await AsyncStorage.getItem("audiolibro-device");
    if (saved) return saved;
    const id = randomUUID();
    await AsyncStorage.setItem("audiolibro-device", id);
    return id;
  })());
}
export async function syncAll(server: Server, activeId?: string) {
  if (syncRunning) return;
  syncRunning = true;
  try {
    const ident = await request<{ server_id: string }>(
      server.base,
      "/offline/identity",
      "GET",
      undefined,
      4000,
    );
    if (ident.server_id !== server.id)
      throw new Error("La dirección corresponde a otro Mac. No se sincronizó.");
    for (const original of snapshot().filter((b) => b.serverId === server.id)) {
      const record = getRecord(original.id)!;
      if (record.conflict) continue;
      const manifest = await readManifest(record);
      const path = `/offline/books/${record.bookId}/progress/${record.narrationId}`;
      if (!record.dirty && !record.pending) {
        if (record.id === activeId) continue;
        const remote = await request<Remote>(
          server.base,
          path,
          "GET",
          undefined,
          5000,
        );
        await mutate(record.id, (b) =>
          b!.dirty || b!.localVersion !== record.localVersion
            ? b!
            : {
                ...b!,
                position: remotePosition(manifest, remote),
                serverRevision: remote.revision,
              },
        );
        continue;
      }
      const deviceId = await device();
      const prepared = await mutate(record.id, (b) =>
        b!.pending
          ? b!
          : {
              ...b!,
              pending: {
                version: b!.localVersion,
                payload: {
                  device_id: deviceId,
                  change_id: randomUUID(),
                  base_revision: b!.serverRevision,
                  position_seconds: b!.position.seconds,
                  state:
                    b!.position.state === "finished"
                      ? "finished"
                      : "in_progress",
                  local_updated_at:
                    b!.position.updatedAt || new Date().toISOString(),
                },
              },
            },
      );
      const pending = prepared.pending!;
      const result = await request<SyncResult>(
        server.base,
        path,
        "POST",
        pending.payload,
        5000,
      );
      await mutate(record.id, (b) =>
        acknowledge(b!, result, pending.version, manifest),
      );
    }
  } finally {
    syncRunning = false;
  }
}
export async function resolveConflict(
  server: Server,
  id: string,
  choice: "local" | "remote",
) {
  const r = getRecord(id);
  if (!r?.conflict || !r.pending) return;
  const identity = await request<{ server_id: string }>(
    server.base,
    "/offline/identity",
    "GET",
    undefined,
    4000,
  );
  if (identity.server_id !== r.serverId)
    throw new Error("La dirección corresponde a otra biblioteca.");
  if (r.serverId !== server.id)
    throw new Error("Conecta el Mac al que pertenece este libro.");
  if (!r.resolution && r.localVersion !== r.pending.version) {
    await mutate(id, (b) => ({
      ...b!,
      conflictHistory: [
        ...(b!.conflictHistory || []),
        b!.conflict!.conflict_id!,
      ],
      pending: undefined,
      conflict: undefined,
    }));
    await syncAll(server);
    throw new Error(
      "La escucha del iPhone cambió. Revisa las dos posiciones actualizadas antes de elegir.",
    );
  }
  const deviceId = await device();
  const prepared = await mutate(id, (b) =>
    b!.resolution
      ? b!
      : {
          ...b!,
          resolution: {
            conflictId: r.conflict!.conflict_id!,
            version: r.localVersion,
            payload: {
              device_id: deviceId,
              change_id: randomUUID(),
              choice,
              expected_revision: r.conflict!.remote.revision,
            },
          },
        },
  );
  const resolution = prepared.resolution!;
  const result = await request<SyncResult>(
    server.base,
    `/offline/conflicts/${resolution.conflictId}/resolve`,
    "POST",
    resolution.payload,
    5000,
  );
  const manifest = await readManifest(r);
  await mutate(id, (b) => ({
    ...acknowledge(b!, result, resolution.version, manifest),
    resolution: undefined,
  }));
  if (result.status === "conflict")
    throw new Error(
      "El Mac tiene un avance más reciente. Revisa las posiciones de nuevo.",
    );
}
